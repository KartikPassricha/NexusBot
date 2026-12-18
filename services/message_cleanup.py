"""Automatic 1-hour message cleanup service for designated AI and music channels."""
import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import logging
import time

import discord
from discord.ext import tasks

log = logging.getLogger('nexus.cleanup')

RETENTION_PERIOD = timedelta(hours=1)
BULK_DELETE_WINDOW = timedelta(days=14) - timedelta(minutes=5)
BULK_BATCH_SIZE = 100
REQUIRED_CLEANUP_PERMISSIONS = (
    ('view_channel', 'View Channel'),
    ('read_message_history', 'Read Message History'),
    ('manage_messages', 'Manage Messages'),
)
WARNING_COOLDOWN_SECONDS = 6 * 3600


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def missing_cleanup_permissions(guild, channel) -> list[str]:
    """Return human-readable permission names missing for cleanup in channel."""
    if guild is None or channel is None:
        return []
    me = getattr(guild, 'me', None)
    if me is None or not hasattr(channel, 'permissions_for'):
        return []
    perms = channel.permissions_for(me)
    return [
        label
        for attr, label in REQUIRED_CLEANUP_PERMISSIONS
        if not getattr(perms, attr, False)
    ]


@dataclass
class ChannelCleanupResult:
    """Outcome summary for cleaning one configured channel."""

    guild_id: int
    channel_id: int
    label: str
    status: str  # 'ok', 'missing', 'missing_permissions', 'api_error', 'error'
    deleted: int = 0
    preserved_pinned: int = 0
    missing_permissions: list[str] = field(default_factory=list)


class MessageCleanupService:
    """Periodically removes messages older than 1 hour from AI and music channels."""

    def __init__(
        self,
        bot,
        *,
        retention: timedelta = RETENTION_PERIOD,
        batch_delay: float = 1.0,
        single_delay: float = 0.5,
        max_single_deletes_per_pass: int = 200,
        clock=time.monotonic,
    ):
        self.bot = bot
        self.retention = retention
        self.batch_delay = batch_delay
        self.single_delay = single_delay
        self.max_single_deletes_per_pass = max_single_deletes_per_pass
        self.clock = clock
        self._pass_lock = asyncio.Lock()
        self._last_warned: dict[tuple[int, int], float] = {}
        self._task = tasks.loop(minutes=5)(self._loop_tick)
        self._task.before_loop(self._before_loop)
        self._task.error(self._on_loop_error)

    @property
    def is_running(self) -> bool:
        return self._task.is_running()

    def start(self) -> bool:
        """Start the periodic cleanup task once; returns True if newly started."""
        if self._task.is_running():
            return False
        self._task.start()
        log.info('Message cleanup background task started (interval=5m, retention=1h)')
        return True

    async def stop(self):
        """Cancel and await clean shutdown of the background cleanup task."""
        if not self._task.is_running():
            return
        self._task.cancel()
        task_obj = self._task.get_task()
        if task_obj is not None and not task_obj.done():
            try:
                await task_obj
            except asyncio.CancelledError:
                pass
        log.info('Message cleanup background task stopped')

    async def _before_loop(self):
        await self.bot.wait_until_ready()

    async def _on_loop_error(self, error):
        log.error('Message cleanup loop encountered an error: %s', type(error).__name__)

    async def _loop_tick(self):
        try:
            await self.run_once()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            log.error(
                'Unexpected error in message cleanup pass: %s',
                type(exc).__name__,
                exc_info=exc,
            )

    def _collect_guild_targets(self, guild, cfg: dict) -> dict[int, str]:
        targets: dict[int, str] = {}
        ai_channel = cfg.get('ai_channel')
        music_channel = cfg.get('music_channel')
        if ai_channel:
            targets[ai_channel] = 'AI'
        if music_channel:
            if music_channel in targets:
                targets[music_channel] = 'AI & Music'
            else:
                targets[music_channel] = 'Music'
        return targets

    async def _warn_admins(self, guild, cfg: dict, channel_id: int, label: str, missing: list[str]):
        now_mono = self.clock()
        key = (guild.id, channel_id)
        last = self._last_warned.get(key)
        if last is not None and (now_mono - last) < WARNING_COOLDOWN_SECONDS:
            return
        log_channel_id = cfg.get('log_channel')
        if not log_channel_id or log_channel_id == channel_id:
            return
        log_channel = guild.get_channel(log_channel_id)
        if log_channel is None:
            return
        me = getattr(guild, 'me', None)
        if me is not None and hasattr(log_channel, 'permissions_for'):
            perms = log_channel.permissions_for(me)
            if not getattr(perms, 'view_channel', False) or not getattr(perms, 'send_messages', False):
                return
        missing_text = ', '.join(missing) if missing else 'Manage Messages / Read Message History'
        try:
            await log_channel.send(
                f'Cleanup warning: missing permissions ({missing_text}) in {label} channel '
                f'<#{channel_id}>; 1-hour message cleanup is paused there.',
                allowed_mentions=discord.AllowedMentions.none(),
            )
            self._last_warned[key] = now_mono
        except discord.HTTPException:
            log.warning(
                'Could not send cleanup permission warning to log channel %s in guild %s',
                log_channel_id,
                guild.id,
            )

    async def _delete_single(self, message) -> tuple[int, str | None]:
        """Delete one message safely, handling 404/403/429 and HTTP errors."""
        for attempt in range(2):
            try:
                await message.delete()
                return 1, None
            except discord.NotFound:
                return 0, None
            except discord.Forbidden:
                return 0, 'missing_permissions'
            except discord.HTTPException as exc:
                if getattr(exc, 'status', None) == 429 and attempt == 0:
                    retry_after = min(float(getattr(exc, 'retry_after', 2.0) or 2.0), 30.0)
                    await asyncio.sleep(retry_after)
                    continue
                return 0, 'api_error'
        return 0, 'api_error'

    async def _delete_batch(self, channel, batch: list) -> tuple[int, str | None]:
        """Bulk-delete 2-100 messages (or single-delete 1), with fallback on 404/400."""
        if not batch:
            return 0, None
        if len(batch) == 1 or not hasattr(channel, 'delete_messages'):
            if len(batch) == 1:
                return await self._delete_single(batch[0])

        if hasattr(channel, 'delete_messages'):
            for attempt in range(2):
                try:
                    await channel.delete_messages(batch)
                    return len(batch), None
                except discord.NotFound:
                    break
                except discord.Forbidden:
                    return 0, 'missing_permissions'
                except discord.HTTPException as exc:
                    status = getattr(exc, 'status', None)
                    if status == 429 and attempt == 0:
                        retry_after = min(float(getattr(exc, 'retry_after', 2.0) or 2.0), 30.0)
                        await asyncio.sleep(retry_after)
                        continue
                    if status == 400:
                        break
                    return 0, 'api_error'

        deleted = 0
        for msg in batch:
            cnt, err = await self._delete_single(msg)
            deleted += cnt
            if err is not None:
                return deleted, err
            if self.single_delay > 0:
                await asyncio.sleep(self.single_delay)
        return deleted, None

    async def count_eligible_messages(
        self,
        channel,
        *,
        exclude_ids: set[int] | None = None,
    ) -> tuple[int, int, bool]:
        """Count non-pinned deletable messages currently in channel.

        Returns (eligible_count, preserved_pinned_count, scan_succeeded).
        """
        if channel is None or not hasattr(channel, 'history'):
            return 0, 0, False
        excluded = exclude_ids or set()
        eligible = 0
        pinned = 0
        try:
            async for msg in channel.history(limit=None, oldest_first=False):
                if getattr(msg, 'id', None) in excluded:
                    continue
                if getattr(msg, 'pinned', False):
                    pinned += 1
                    continue
                msg_type = getattr(msg, 'type', None)
                if msg_type is not None and hasattr(msg_type, 'is_deletable') and not msg_type.is_deletable():
                    continue
                eligible += 1
            return eligible, pinned, True
        except (discord.Forbidden, discord.NotFound, discord.HTTPException):
            return eligible, pinned, False

    async def clear_channel(
        self,
        guild,
        channel,
        label: str,
        *,
        cfg: dict | None = None,
        now: datetime | None = None,
        exclude_ids: set[int] | None = None,
    ) -> ChannelCleanupResult:
        """Delete all non-pinned eligible messages (including <1h and >14d) in channel."""
        async with self._pass_lock:
            return await self.clean_channel(
                guild,
                channel,
                label,
                cfg=cfg,
                now=now,
                delete_all=True,
                exclude_ids=exclude_ids,
            )

    async def clean_channel(
        self,
        guild,
        channel,
        label: str,
        *,
        cfg: dict | None = None,
        now: datetime | None = None,
        delete_all: bool = False,
        exclude_ids: set[int] | None = None,
    ) -> ChannelCleanupResult:
        """Delete non-pinned eligible messages in one channel."""
        channel_id = getattr(channel, 'id', 0)
        if channel is None:
            return ChannelCleanupResult(guild.id, channel_id, label, 'missing')

        missing = missing_cleanup_permissions(guild, channel)
        if missing:
            log.warning(
                'Cleanup skipped for guild=%s channel=%s (%s): missing %s',
                guild.id,
                channel_id,
                label,
                ', '.join(missing),
            )
            if cfg is not None:
                await self._warn_admins(guild, cfg, channel_id, label, missing)
            return ChannelCleanupResult(
                guild.id,
                channel_id,
                label,
                'missing_permissions',
                missing_permissions=missing,
            )

        current_utc = _ensure_utc(now if now is not None else discord.utils.utcnow())
        retention_cutoff = None if delete_all else (current_utc - self.retention)
        bulk_cutoff = current_utc - BULK_DELETE_WINDOW
        excluded = exclude_ids or set()
        single_limit = None if delete_all else self.max_single_deletes_per_pass

        deleted = 0
        preserved_pinned = 0
        bulk_batch = []
        single_deletes = 0

        try:
            history_kwargs = {'limit': None, 'oldest_first': False}
            if retention_cutoff is not None:
                history_kwargs['before'] = retention_cutoff
            async for msg in channel.history(**history_kwargs):
                if getattr(msg, 'id', None) in excluded:
                    continue
                created_at = getattr(msg, 'created_at', None)
                if created_at is None:
                    continue
                created_utc = _ensure_utc(created_at)
                if retention_cutoff is not None and created_utc > retention_cutoff:
                    continue
                if getattr(msg, 'pinned', False):
                    preserved_pinned += 1
                    continue
                msg_type = getattr(msg, 'type', None)
                if msg_type is not None and hasattr(msg_type, 'is_deletable') and not msg_type.is_deletable():
                    continue

                if created_utc > bulk_cutoff:
                    bulk_batch.append(msg)
                    if len(bulk_batch) >= BULK_BATCH_SIZE:
                        cnt, err = await self._delete_batch(channel, bulk_batch)
                        deleted += cnt
                        bulk_batch = []
                        if err == 'missing_permissions':
                            log.warning(
                                'Cleanup lost permissions in guild=%s channel=%s (%s)',
                                guild.id,
                                channel_id,
                                label,
                            )
                            if cfg is not None:
                                await self._warn_admins(guild, cfg, channel_id, label, ['Manage Messages'])
                            return ChannelCleanupResult(
                                guild.id, channel_id, label, 'missing_permissions', deleted, preserved_pinned
                            )
                        if err == 'api_error':
                            log.warning(
                                'Discord API error during bulk delete in guild=%s channel=%s (%s)',
                                guild.id,
                                channel_id,
                                label,
                            )
                            return ChannelCleanupResult(
                                guild.id, channel_id, label, 'api_error', deleted, preserved_pinned
                            )
                        if self.batch_delay > 0:
                            await asyncio.sleep(self.batch_delay)
                else:
                    if bulk_batch:
                        cnt, err = await self._delete_batch(channel, bulk_batch)
                        deleted += cnt
                        bulk_batch = []
                        if err == 'missing_permissions':
                            if cfg is not None:
                                await self._warn_admins(guild, cfg, channel_id, label, ['Manage Messages'])
                            return ChannelCleanupResult(
                                guild.id, channel_id, label, 'missing_permissions', deleted, preserved_pinned
                            )
                        if err == 'api_error':
                            return ChannelCleanupResult(
                                guild.id, channel_id, label, 'api_error', deleted, preserved_pinned
                            )
                    if single_limit is not None and single_deletes >= single_limit:
                        log.info(
                            'Cleanup deferred remaining >14d messages in guild=%s channel=%s (%s) to next pass',
                            guild.id,
                            channel_id,
                            label,
                        )
                        break
                    cnt, err = await self._delete_single(msg)
                    deleted += cnt
                    single_deletes += 1
                    if err == 'missing_permissions':
                        if cfg is not None:
                            await self._warn_admins(guild, cfg, channel_id, label, ['Manage Messages'])
                        return ChannelCleanupResult(
                            guild.id, channel_id, label, 'missing_permissions', deleted, preserved_pinned
                        )
                    if err == 'api_error':
                        log.warning(
                            'Discord API error during message delete in guild=%s channel=%s (%s)',
                            guild.id,
                            channel_id,
                            label,
                        )
                        return ChannelCleanupResult(
                            guild.id, channel_id, label, 'api_error', deleted, preserved_pinned
                        )
                    if self.single_delay > 0:
                        await asyncio.sleep(self.single_delay)

            if bulk_batch:
                cnt, err = await self._delete_batch(channel, bulk_batch)
                deleted += cnt
                if err == 'missing_permissions':
                    if cfg is not None:
                        await self._warn_admins(guild, cfg, channel_id, label, ['Manage Messages'])
                    return ChannelCleanupResult(
                        guild.id, channel_id, label, 'missing_permissions', deleted, preserved_pinned
                    )
                if err == 'api_error':
                    return ChannelCleanupResult(
                        guild.id, channel_id, label, 'api_error', deleted, preserved_pinned
                    )

        except discord.Forbidden:
            log.warning(
                'Cleanup permission denied in guild=%s channel=%s (%s)',
                guild.id,
                channel_id,
                label,
            )
            if cfg is not None:
                await self._warn_admins(guild, cfg, channel_id, label, ['Read Message History', 'Manage Messages'])
            return ChannelCleanupResult(
                guild.id, channel_id, label, 'missing_permissions', deleted, preserved_pinned
            )
        except discord.NotFound:
            log.info(
                'Cleanup channel unavailable/deleted in guild=%s channel=%s (%s)',
                guild.id,
                channel_id,
                label,
            )
            return ChannelCleanupResult(guild.id, channel_id, label, 'missing', deleted, preserved_pinned)
        except discord.HTTPException as exc:
            log.warning(
                'Discord API error during cleanup in guild=%s channel=%s (%s): status=%s',
                guild.id,
                channel_id,
                label,
                getattr(exc, 'status', None),
            )
            return ChannelCleanupResult(guild.id, channel_id, label, 'api_error', deleted, preserved_pinned)
        except Exception as exc:
            log.error(
                'Unexpected cleanup error in guild=%s channel=%s (%s): %s',
                guild.id,
                channel_id,
                label,
                type(exc).__name__,
                exc_info=exc,
            )
            return ChannelCleanupResult(guild.id, channel_id, label, 'error', deleted, preserved_pinned)

        self._last_warned.pop((guild.id, channel_id), None)
        if deleted > 0 or preserved_pinned > 0:
            log.info(
                'Cleanup completed for guild=%s channel=%s (%s): deleted=%d preserved_pinned=%d',
                guild.id,
                channel_id,
                label,
                deleted,
                preserved_pinned,
            )
        return ChannelCleanupResult(guild.id, channel_id, label, 'ok', deleted, preserved_pinned)

    async def run_once(self, *, now: datetime | None = None) -> list[ChannelCleanupResult]:
        """Run one cleanup sweep across all guilds' configured AI and music channels."""
        if self._pass_lock.locked():
            log.debug('Skipping overlapping message cleanup pass')
            return []

        async with self._pass_lock:
            store = getattr(self.bot, 'store', None)
            if store is None:
                return []
            guilds = list(getattr(self.bot, 'guilds', []))
            log.info('Message cleanup pass started (guilds=%d)', len(guilds))
            results: list[ChannelCleanupResult] = []
            current_utc = _ensure_utc(now if now is not None else discord.utils.utcnow())

            for guild in guilds:
                try:
                    cfg = store.settings(guild.id)
                except Exception as exc:
                    log.error(
                        'Failed reading settings for guild=%s during cleanup: %s',
                        guild.id,
                        type(exc).__name__,
                    )
                    continue
                targets = self._collect_guild_targets(guild, cfg)
                for channel_id, label in targets.items():
                    channel = guild.get_channel(channel_id)
                    if channel is None:
                        log.info(
                            'Configured %s channel=%s in guild=%s is deleted or unavailable',
                            label,
                            channel_id,
                            guild.id,
                        )
                        results.append(ChannelCleanupResult(guild.id, channel_id, label, 'missing'))
                        continue
                    result = await self.clean_channel(guild, channel, label, cfg=cfg, now=current_utc)
                    results.append(result)

            total_deleted = sum(r.deleted for r in results)
            errors = sum(1 for r in results if r.status in {'api_error', 'error'})
            log.info(
                'Message cleanup pass completed (channels=%d, deleted=%d, errors=%d)',
                len(results),
                total_deleted,
                errors,
            )
            return results
