import asyncio
import json
import logging
import os
import random
import shutil
import time

import discord
from discord.ext import commands
import yt_dlp

from services.embeds import (
    COLOR_MUSIC,
    NOW_PLAYING_EMOJIS,
    PAGINATION_EMOJIS,
    QUEUE_EMOJIS,
    ReactionMenuManager,
    build_music_request_placard,
    build_now_playing_placard,
    build_playlist_list_placard,
    build_playlist_show_placard,
    build_queue_placard,
    error_placard,
    music_placard,
    success_placard,
    warning_placard,
)
from services.message_cleanup import missing_cleanup_permissions
from services.music_parser import parse_auto_song_query, parse_prefix_free_command
from services.playlists import (
    PlaylistError,
    PlaylistStore,
    Track,
    format_duration,
    strip_wrapping_quotes,
)

log = logging.getLogger('nexus.music')

PLAYLIST_FILE = "data/playlists.json"
MAX_QUEUE_SIZE = 200
STREAM_CACHE_TTL = 300
IDLE_DISCONNECT_SECONDS = 180

YDL_OPTS = {
    'format': 'bestaudio/best',
    'quiet': True,
    'noplaylist': True,
    'default_search': 'ytsearch1',
}

FFMPEG_OPTIONS = {
    'before_options': '-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5',
    'options': '-vn',
}


class MusicCheckFailure(commands.CheckFailure):
    """CheckFailure carrying a specific user-facing message for music channel rules."""

    def __init__(self, user_message: str):
        self.user_message = user_message
        super().__init__(user_message)


def load_playlists():
    if os.path.exists(PLAYLIST_FILE):
        with open(PLAYLIST_FILE, "r") as f:
            return json.load(f)
    return {}


def save_playlists(data):
    os.makedirs("data", exist_ok=True)
    with open(PLAYLIST_FILE, "w") as f:
        json.dump(data, f, indent=4)


playlists = load_playlists()


def _build_ydl_opts() -> dict:
    opts = dict(YDL_OPTS)
    if shutil.which('deno'):
        opts['js_runtimes'] = {'deno': {}}
        opts['remote_components'] = ['ejs:github']
    elif shutil.which('node'):
        opts['js_runtimes'] = {'node': {}}
        opts['remote_components'] = ['ejs:github']
    return opts


def _probe_stream_url(ydl, url: str) -> bool:
    """Verify a stream URL is readable (avoids handing HTTP 403 URLs to FFmpeg)."""
    try:
        resp = ydl.urlopen(url)
    except Exception:
        return False
    try:
        chunk = resp.read(1)
        return bool(chunk)
    except Exception:
        return False
    finally:
        try:
            resp.close()
        except Exception:
            pass


def _candidate_stream_urls(info: dict) -> list[str]:
    """Return primary URL followed by alternative audio-only formats ordered by bitrate."""
    urls: list[str] = []
    primary = info.get('url')
    if primary:
        urls.append(primary)
    audio_formats = [
        fmt for fmt in (info.get('formats') or [])
        if fmt.get('url')
        and fmt.get('acodec') not in (None, 'none')
        and fmt.get('vcodec') in (None, 'none')
    ]
    audio_formats.sort(key=lambda fmt: (fmt.get('abr') or fmt.get('tbr') or 0), reverse=True)
    for fmt in audio_formats:
        url = fmt['url']
        if url not in urls:
            urls.append(url)
    return urls


def extract_track_info(query: str) -> dict:
    """Resolve track metadata and a verified playable stream URL via yt_dlp (blocking)."""
    opts = _build_ydl_opts()
    last_info = None
    for attempt in range(3):
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(query, download=False)
            if info and 'entries' in info:
                entries = [entry for entry in info['entries'] if entry]
                if not entries:
                    raise ValueError('No matching tracks found.')
                info = entries[0]
            if not info:
                raise ValueError('Could not extract track information.')
            last_info = info
            for candidate_url in _candidate_stream_urls(info):
                if _probe_stream_url(ydl, candidate_url):
                    info['url'] = candidate_url
                    return info
        log.warning('Stream URL probe failed (attempt %d/3) for query=%r', attempt + 1, query)

    if last_info is not None and not _candidate_stream_urls(last_info):
        raise ValueError('Could not extract a playable audio stream.')
    raise ValueError('Audio stream rejected (HTTP 403 or unreachable). Please try again.')


def build_track_from_info(
    query: str,
    info: dict,
    *,
    requester: str = 'Unknown',
    requester_id: int | None = None,
) -> Track:
    """Convert raw yt_dlp metadata into a Track object."""
    title = info.get('title') or query
    artist = info.get('artist') or info.get('uploader') or info.get('channel')
    source_url = info.get('webpage_url') or info.get('original_url') or query
    duration = info.get('duration')
    if duration is not None:
        try:
            duration = int(duration)
        except (TypeError, ValueError):
            duration = None
    return Track(
        title=title,
        query=query,
        source_url=source_url,
        requester=requester,
        requester_id=requester_id,
        artist=artist,
        duration=duration,
        thumbnail=info.get('thumbnail'),
        stream_url=info.get('url'),
        extracted_at=time.monotonic(),
    )


class _StderrCapture:
    """Bounded stderr sink for FFmpegPCMAudio to diagnose stream failures."""

    def __init__(self, limit: int = 4096):
        self.limit = limit
        self._chunks = bytearray()

    def write(self, data: bytes) -> int:
        if data:
            self._chunks.extend(data)
            if len(self._chunks) > self.limit:
                del self._chunks[:-self.limit]
        return len(data)

    def flush(self) -> None:
        pass

    def text(self) -> str:
        return bytes(self._chunks).decode(errors='ignore').strip()


class VolumeAudioSource(discord.PCMVolumeTransformer):
    """PCMVolumeTransformer that forwards underlying FFmpeg errors to AudioPlayer."""

    @property
    def _current_error(self):
        return getattr(self.original, '_current_error', None)


class MusicPlayer:
    def __init__(self, ctx):
        self.ctx = ctx
        self.guild_id = ctx.guild.id
        self.channel = ctx.channel
        self.voice = None
        self.queue = []
        self.is_playing = False
        self.current: Track | None = None
        self.loop_mode = 'off'  # 'off', 'song', 'queue'
        self.volume = 1.0
        self.queue_lock = asyncio.Lock()
        self.play_lock = asyncio.Lock()
        self.is_starting = False
        self._stopping = False
        self._skipping = False
        self._idle_task = None
        self.now_playing_message = None
        self._active_stderr: _StderrCapture | None = None
        self._track_started_at: float = 0.0
        self._cog = None

    def _music_cog(self):
        if self._cog is not None:
            return self._cog
        bot = getattr(self.ctx, 'bot', None)
        if bot is not None and hasattr(bot, 'get_cog'):
            return bot.get_cog('Music')
        return None

    def _cancel_idle_disconnect(self):
        if self._idle_task is not None:
            if not self._idle_task.done():
                self._idle_task.cancel()
            self._idle_task = None

    def _schedule_idle_disconnect(self, delay: float = IDLE_DISCONNECT_SECONDS):
        self._cancel_idle_disconnect()
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._idle_task = loop.create_task(self._idle_disconnect_after(delay))

    async def _idle_disconnect_after(self, delay: float):
        try:
            await asyncio.sleep(delay)
            if self.is_playing or self.current is not None or self.queue:
                return
            if self.voice and (self.voice.is_playing() or self.voice.is_paused()):
                return
            bot = getattr(self.ctx, 'bot', None)
            voice_players = getattr(bot, 'voice_players', None) if bot is not None else None
            if isinstance(voice_players, dict) and voice_players.get(self.guild_id) is self:
                voice_players.pop(self.guild_id, None)
            if self.voice and self.voice.is_connected():
                await self.voice.disconnect()
            cog = self._music_cog()
            if cog is not None and self.now_playing_message is not None:
                await cog.music_menus.close(self.now_playing_message.id)
        except asyncio.CancelledError:
            return
        except Exception as exc:
            log.debug('Idle disconnect cleanup error in guild %s: %s', self.guild_id, exc)
        finally:
            if self._idle_task is asyncio.current_task():
                self._idle_task = None

    def _build_now_playing_embed(
        self,
        track: Track,
        *,
        paused: bool | None = None,
        status_note: str | None = None,
    ) -> discord.Embed:
        if paused is None:
            paused = bool(self.voice and self.voice.is_paused())
        return build_now_playing_placard(
            track,
            volume=self.volume,
            loop_mode=self.loop_mode,
            format_duration_fn=format_duration,
            paused=paused,
            queue_length=len(self.queue),
            status_note=status_note,
            bot=getattr(self.ctx, 'bot', None),
        )

    async def _publish_now_playing(
        self,
        track: Track,
        *,
        target_channel=None,
        force_new: bool = False,
        status_note: str | None = None,
    ):
        channel = target_channel or self.channel
        embed = self._build_now_playing_embed(track, status_note=status_note)
        cog = self._music_cog()
        menus = getattr(cog, 'music_menus', None) if cog is not None else None
        try:
            last_id = getattr(channel, 'last_message_id', None)
            if (
                not force_new
                and self.now_playing_message is not None
                and last_id is not None
                and last_id == self.now_playing_message.id
            ):
                await self.now_playing_message.edit(embed=embed)
                if menus is not None and self.now_playing_message.id in menus.sessions:
                    menus._schedule_timer(menus.sessions[self.now_playing_message.id])
                return self.now_playing_message
            if self.now_playing_message is not None and menus is not None:
                await menus.close(self.now_playing_message.id)
            msg = await channel.send(embed=embed)
            self.now_playing_message = msg
            if menus is not None and cog is not None:
                menus.register(
                    msg,
                    guild_id=self.guild_id,
                    channel_id=channel.id,
                    emojis=NOW_PLAYING_EMOJIS,
                    handler=cog._handle_now_playing_reaction,
                    public=True,
                    validator=cog._validate_music_reaction,
                    on_timeout=cog._handle_now_playing_timeout,
                    timeout=600.0,
                    kind='now_playing',
                    state={'guild_id': self.guild_id},
                )
                await menus.attach_reactions(msg, NOW_PLAYING_EMOJIS)
            return msg
        except discord.HTTPException:
            try:
                msg = await channel.send(embed=embed)
                self.now_playing_message = msg
                return msg
            except discord.HTTPException:
                log.warning('Could not send Now Playing embed in channel %s', channel.id)
                return None

    async def _send_error(self, message: str):
        embed = warning_placard('⚠️ Playback Error', message, bot=getattr(self.ctx, 'bot', None))
        try:
            await self.channel.send(embed=embed)
        except discord.HTTPException:
            log.warning('Could not send playback error in channel %s', self.channel.id)

    async def _start_single_track(self, track: Track) -> bool:
        if self.voice is None or not self.voice.is_connected():
            return False

        self._cancel_idle_disconnect()
        try:
            fresh_stream = (
                track.stream_url
                and (time.monotonic() - track.extracted_at) <= STREAM_CACHE_TTL
            )
            if not fresh_stream:
                info = await asyncio.to_thread(
                    extract_track_info, track.source_url or track.query
                )
                resolved = build_track_from_info(
                    track.query,
                    info,
                    requester=track.requester,
                    requester_id=track.requester_id,
                )
                track.title = resolved.title
                track.artist = track.artist or resolved.artist
                track.source_url = resolved.source_url
                track.duration = track.duration if track.duration is not None else resolved.duration
                track.thumbnail = track.thumbnail or resolved.thumbnail
                track.stream_url = resolved.stream_url
                track.extracted_at = resolved.extracted_at

            if self._stopping or self.voice is None or not self.voice.is_connected():
                return False

            ffmpeg_opts = dict(FFMPEG_OPTIONS)
            if '.m3u8' in (track.stream_url or ''):
                ffmpeg_opts.pop('before_options', None)
            stderr_buf = _StderrCapture()
            raw_source = discord.FFmpegPCMAudio(track.stream_url, stderr=stderr_buf, **ffmpeg_opts)
            source = VolumeAudioSource(raw_source, volume=self.volume)
            self._active_stderr = stderr_buf
            self._track_started_at = time.monotonic()
            self.current = track
            self.is_playing = True
            self._stopping = False
            self._skipping = False

            self.voice.play(
                source,
                after=lambda e: asyncio.run_coroutine_threadsafe(
                    self.play_next(e), self.ctx.bot.loop
                ),
            )
            await self._publish_now_playing(track)
            return True
        except Exception as exc:
            log.warning('Failed to play track %r in guild %s: %s', track.title, self.guild_id, exc)
            await self._send_error(f'Could not play **{track.title}**: {exc}')
            self.current = None
            self.is_playing = False
            return False

    async def _play_track_with_fallback(self, first_track: Track):
        candidate = first_track
        while candidate is not None:
            if self._stopping or self.voice is None or not self.voice.is_connected():
                self.current = None
                self.is_playing = False
                return
            started = await self._start_single_track(candidate)
            if started:
                return
            async with self.queue_lock:
                candidate = Track.from_queue_item(self.queue.pop(0)) if self.queue else None
        self.current = None
        self.is_playing = False
        self._schedule_idle_disconnect()

    # ------------------------ PLAY NEXT --------------------------
    async def play_next(self, error=None):
        stderr_buf = self._active_stderr
        self._active_stderr = None
        stderr_text = stderr_buf.text() if stderr_buf is not None else ''
        elapsed = time.monotonic() - self._track_started_at if self._track_started_at else 0.0

        if error:
            log.warning('Music playback error in guild %s: %s', self.guild_id, error)
        elif stderr_text and not self._stopping and not self._skipping and elapsed < 2.0:
            log.warning(
                'FFmpeg exited early in guild %s (elapsed=%.2fs): %s',
                self.guild_id,
                elapsed,
                stderr_text[:300],
            )

        async with self.play_lock:
            if self._stopping:
                self._stopping = False
                self.current = None
                self.is_playing = False
                return

            skipped = self._skipping
            self._skipping = False
            previous = self.current
            if error or (
                previous is not None
                and not skipped
                and elapsed < 2.0
                and (previous.duration or 0) > 5
                and stderr_text
            ):
                detail = str(error) if error else stderr_text.splitlines()[-1][:200]
                await self._send_error(f'Playback failed for **{previous.title if previous else "track"}**: {detail}')
                # Avoid infinite replay loops when a stream itself is rejected.
                if self.loop_mode == 'song':
                    previous = None

            next_track = None

            async with self.queue_lock:
                if previous is not None and not skipped and self.loop_mode == 'song':
                    next_track = previous
                elif previous is not None and self.loop_mode == 'queue':
                    if not skipped or self.queue:
                        previous.stream_url = None
                        self.queue.append(previous)
                    if self.queue:
                        next_track = Track.from_queue_item(self.queue.pop(0))
                elif self.queue:
                    next_track = Track.from_queue_item(self.queue.pop(0))

            if next_track is not None:
                await self._play_track_with_fallback(next_track)
            else:
                self.current = None
                self.is_playing = False
                self._schedule_idle_disconnect()

    # PLAY SONG
    async def play_song(self, query):
        track = Track.from_queue_item((query, 'Unknown')) if isinstance(query, str) else Track.from_queue_item(query)
        async with self.play_lock:
            await self._play_track_with_fallback(track)

    async def start_from_queue(self):
        try:
            async with self.play_lock:
                if self.is_playing or (self.voice and (self.voice.is_playing() or self.voice.is_paused())):
                    return
                async with self.queue_lock:
                    if not self.queue:
                        return
                    next_track = Track.from_queue_item(self.queue.pop(0))
                await self._play_track_with_fallback(next_track)
        finally:
            self.is_starting = False


class Music(commands.Cog):
    def __init__(self, client):
        self.client = client
        self.client.voice_players = {}  # guild_id -> MusicPlayer
        self._connect_locks = {}
        self.music_menus = ReactionMenuManager(client)
        store = getattr(client, 'store', None)
        self.playlist_store = PlaylistStore(store.db) if store is not None else None

    def _get_playlist_store(self) -> PlaylistStore:
        if self.playlist_store is None:
            store = getattr(self.client, 'store', None)
            if store is None:
                raise RuntimeError('Bot store is unavailable for playlists.')
            self.playlist_store = PlaylistStore(store.db)
        return self.playlist_store

    def _is_admin(self, member) -> bool:
        perms = getattr(member, 'guild_permissions', None)
        return bool(perms and (perms.administrator or perms.manage_guild))

    def _make_embed(self, title: str, description: str = '', *, color=None) -> discord.Embed:
        return music_placard(
            title,
            description,
            color=color or COLOR_MUSIC,
            bot=self.client,
        )

    async def cog_unload(self):
        self.music_menus.close_all()
        for player in list(self.client.voice_players.values()):
            player._cancel_idle_disconnect()

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload):
        await self.music_menus.handle_raw_reaction_add(payload)

    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload):
        self.music_menus.discard(payload.message_id)

    async def cog_check(self, ctx):
        if ctx.guild is None:
            raise commands.NoPrivateMessage()
        root = ctx.command.root_parent or ctx.command
        if root.name == 'music':
            return True
        store = getattr(self.client, 'store', None)
        if store is None:
            return True
        cfg = store.settings(ctx.guild.id)
        channel_id = cfg.get('music_channel')
        if not channel_id:
            raise MusicCheckFailure(
                'No dedicated music channel is configured for this server. '
                'An administrator with Manage Server can set one with `&music channel #channel`.'
            )
        channel = ctx.guild.get_channel(channel_id)
        if channel is None:
            raise MusicCheckFailure(
                'The configured music channel no longer exists. '
                'An administrator with Manage Server can set a replacement with `&music channel #channel`.'
            )
        if ctx.channel.id != channel_id:
            raise MusicCheckFailure(f'Music commands can only be used in {channel.mention}.')
        return True

    async def handle_music_message(self, message: discord.Message) -> bool:
        """Dispatch prefix-free commands and direct song requests in the music channel."""
        if message.guild is None or message.author.bot or message.webhook_id:
            return False
        store = getattr(self.client, 'store', None)
        if store is None:
            return False
        cfg = store.settings(message.guild.id)
        music_channel_id = cfg.get('music_channel')
        if not music_channel_id or message.channel.id != music_channel_id:
            return False
        if message.guild.get_channel(music_channel_id) is None:
            return False

        normalized = parse_prefix_free_command(message.content)
        if normalized is not None:
            view = commands.view.StringView(normalized)
            invoker = view.get_word()
            ctx = commands.Context(prefix='', view=view, bot=self.client, message=message)
            ctx.invoked_with = invoker
            ctx.command = self.client.all_commands.get(invoker)
            if ctx.command is None:
                return False

            await self.client.invoke(ctx)
            return True

        if getattr(message, 'attachments', None):
            return False

        auto_query = parse_auto_song_query(message.content)
        if auto_query is None:
            return False

        view = commands.view.StringView(auto_query)
        ctx = commands.Context(prefix='', view=view, bot=self.client, message=message)
        ctx.invoked_with = 'play'
        ctx.command = self.client.all_commands.get('play') or self.play
        await self._enqueue_and_start_query(ctx, auto_query, show_request_placard=True)
        return True

    @commands.Cog.listener()
    async def on_voice_state_update(self, member, before, after):
        if self.client.user is None or member.id != self.client.user.id:
            return
        if before.channel is not None and after.channel is None:
            guild = getattr(member, 'guild', None) or getattr(before.channel, 'guild', None)
            if guild is None:
                return
            player = self.client.voice_players.pop(guild.id, None)
            if player is not None:
                player._stopping = True
                player._cancel_idle_disconnect()
                player.queue.clear()
                player.current = None
                player.is_playing = False
                player.voice = None
                if player.now_playing_message is not None:
                    await self.music_menus.close(player.now_playing_message.id)

    def _get_or_create_player(self, ctx) -> MusicPlayer:
        guild_id = ctx.guild.id
        player = self.client.voice_players.get(guild_id)
        if player is None:
            player = MusicPlayer(ctx)
            player._cog = self
            self.client.voice_players[guild_id] = player
        else:
            player.ctx = ctx
            player.channel = ctx.channel
            player._cog = self
        return player

    async def _validate_music_reaction(self, session, payload, member) -> bool:
        """Validate server, channel, active player, and voice-channel permissions for reactions."""
        if member is None or getattr(member, 'bot', False):
            return False
        guild = self.client.get_guild(payload.guild_id) if hasattr(self.client, 'get_guild') else None
        if guild is None:
            guild = session.state.get('guild')
        if guild is None:
            return False

        store = getattr(self.client, 'store', None)
        if store is not None:
            cfg = store.settings(guild.id)
            if cfg.get('music_channel') and payload.channel_id != cfg['music_channel']:
                return False

        emoji = str(payload.emoji)
        # Viewing queue/playlist pages does not require being in VC; mutating playback does.
        if session.kind in {'playlist_show', 'playlist_list'}:
            return session.owner_id is None or payload.user_id == session.owner_id or self._is_admin(member)
        if session.kind == 'queue' and emoji in {'⬅️', '➡️', '❌'}:
            return True
        if session.kind == 'now_playing' and emoji == '📜':
            return True

        player = self.client.voice_players.get(guild.id)
        if player is None:
            return False
        if session.kind == 'now_playing':
            if player.now_playing_message is None or player.now_playing_message.id != session.message_id:
                await self.music_menus.close(session.message_id)
                return False

        bot_vc = getattr(guild, 'voice_client', None) or player.voice
        if bot_vc is None or not bot_vc.is_connected():
            return False
        if self._is_admin(member):
            return True
        user_vc = getattr(getattr(member, 'voice', None), 'channel', None)
        return user_vc is not None and user_vc.id == bot_vc.channel.id

    async def _handle_now_playing_timeout(self, session):
        player = self.client.voice_players.get(session.guild_id)
        if player is not None and player.current is not None and session.message is not None:
            embed = player._build_now_playing_embed(
                player.current,
                status_note='Controls timed out (use nowplaying to reopen)',
            )
            try:
                await session.message.edit(embed=embed)
            except discord.HTTPException:
                pass

    async def _handle_now_playing_reaction(self, session, emoji, payload, member):
        guild = self.client.get_guild(payload.guild_id) if hasattr(self.client, 'get_guild') else None
        if guild is None:
            guild = session.state.get('guild')
        player = self.client.voice_players.get(session.guild_id)
        if guild is None or player is None:
            await self.music_menus.close(session.message_id)
            return

        bot_vc = getattr(guild, 'voice_client', None) or player.voice
        if emoji == '❌':
            closed_embed = None
            if player.current is not None:
                closed_embed = player._build_now_playing_embed(
                    player.current,
                    status_note='Controls closed',
                )
            await self.music_menus.close(session.message_id, closed_embed=closed_embed)
            return

        if emoji == '📜':
            channel = session.message.channel if session.message else player.channel
            await self._send_queue_placard(channel, guild, player, page=1)
            return

        if emoji == '⏯️':
            if bot_vc.is_playing():
                bot_vc.pause()
                if player.current is not None:
                    await session.message.edit(embed=player._build_now_playing_embed(
                        player.current, paused=True, status_note=f'Paused by {member.display_name}',
                    ))
            elif bot_vc.is_paused():
                bot_vc.resume()
                if player.current is not None:
                    await session.message.edit(embed=player._build_now_playing_embed(
                        player.current, paused=False, status_note=f'Resumed by {member.display_name}',
                    ))
            return

        if emoji == '⏭️':
            if bot_vc.is_playing() or bot_vc.is_paused():
                player._skipping = True
                bot_vc.stop()
            return

        if emoji == '⏹️':
            stopped_title = player.current.title if player.current else 'Playback'
            await self._stop_guild_playback(guild.id, bot_vc)
            await self.music_menus.close(
                session.message_id,
                closed_embed=warning_placard(
                    '⏹️ Playback Stopped',
                    f'Stopped **{stopped_title}** and cleared the queue.',
                    bot=self.client,
                    requester=member,
                ),
            )
            return

        if emoji == '🔁':
            cycle = {'off': 'song', 'song': 'queue', 'queue': 'off'}
            player.loop_mode = cycle.get(player.loop_mode, 'off')
            if player.current is not None:
                await session.message.edit(embed=player._build_now_playing_embed(
                    player.current,
                    status_note=f'Loop mode set to {player.loop_mode}',
                ))
            return

        if emoji == '🔀':
            async with player.queue_lock:
                if len(player.queue) < 2:
                    note = 'Need at least 2 upcoming tracks to shuffle'
                else:
                    random.shuffle(player.queue)
                    note = f'Shuffled {len(player.queue)} upcoming track(s)'
            if player.current is not None:
                await session.message.edit(embed=player._build_now_playing_embed(
                    player.current,
                    status_note=note,
                ))
            return

        if emoji in {'🔉', '🔊'}:
            delta = -0.10 if emoji == '🔉' else 0.10
            new_vol = max(0.01, min(1.0, round(player.volume + delta, 2)))
            player.volume = new_vol
            if isinstance(getattr(bot_vc, 'source', None), discord.PCMVolumeTransformer):
                bot_vc.source.volume = new_vol
            if player.current is not None:
                await session.message.edit(embed=player._build_now_playing_embed(
                    player.current,
                    status_note=f'Volume set to {int(round(new_vol * 100))}%',
                ))

    async def _send_queue_placard(self, channel, guild, player, *, page: int = 1):
        if player is None or (player.current is None and len(player.queue) == 0):
            return await channel.send(embed=self._make_embed('🎵 Music Queue', 'Queue is empty.'))
        async with player.queue_lock:
            upcoming = [Track.from_queue_item(item) for item in player.queue]
        embed, total_pages = build_queue_placard(
            player.current,
            upcoming,
            page=page,
            per_page=10,
            loop_mode=player.loop_mode,
            volume=player.volume,
            format_duration_fn=format_duration,
            bot=self.client,
        )
        msg = await channel.send(embed=embed)
        self.music_menus.register(
            msg,
            guild_id=guild.id,
            channel_id=channel.id,
            emojis=QUEUE_EMOJIS,
            handler=self._handle_queue_reaction,
            public=True,
            validator=self._validate_music_reaction,
            timeout=180.0,
            kind='queue',
            state={'page': 1, 'guild': guild},
        )
        await self.music_menus.attach_reactions(msg, QUEUE_EMOJIS)
        return msg

    async def _handle_queue_reaction(self, session, emoji, payload, member):
        if emoji == '❌':
            await self.music_menus.close(session.message_id, delete_message=True)
            return
        player = self.client.voice_players.get(session.guild_id)
        if player is None:
            await self.music_menus.close(
                session.message_id,
                closed_embed=self._make_embed('🎵 Music Queue', 'Queue is empty.'),
            )
            return
        if emoji == '🔀':
            async with player.queue_lock:
                if len(player.queue) >= 2:
                    random.shuffle(player.queue)
        async with player.queue_lock:
            upcoming = [Track.from_queue_item(item) for item in player.queue]
        total_pages = max(1, (len(upcoming) + 9) // 10)
        page = session.state.get('page', 1)
        if emoji == '⬅️':
            page = max(1, page - 1)
        elif emoji == '➡️':
            page = min(total_pages, page + 1)
        else:
            page = min(page, total_pages)
        session.state['page'] = page
        embed, _ = build_queue_placard(
            player.current,
            upcoming,
            page=page,
            per_page=10,
            loop_mode=player.loop_mode,
            volume=player.volume,
            format_duration_fn=format_duration,
            bot=self.client,
        )
        await session.message.edit(embed=embed)

    async def _handle_playlist_pagination(self, session, emoji, payload, member):
        if emoji == '❌':
            await self.music_menus.close(session.message_id, delete_message=True)
            return
        page = session.state.get('page', 1)
        store = self._get_playlist_store()
        if session.kind == 'playlist_show':
            try:
                meta = store.get(session.guild_id, session.state['name'])
            except PlaylistError:
                await self.music_menus.close(session.message_id)
                return
            total_pages = max(1, (len(meta['tracks']) + 9) // 10)
            new_page = max(1, page - 1) if emoji == '⬅️' else min(total_pages, page + 1)
            if new_page == page:
                return
            session.state['page'] = new_page
            embed, _ = build_playlist_show_placard(
                meta, page=new_page, per_page=10, format_duration_fn=format_duration, bot=self.client
            )
            await session.message.edit(embed=embed)
        elif session.kind == 'playlist_list':
            items = store.list_guild(session.guild_id)
            total_pages = max(1, (len(items) + 9) // 10)
            new_page = max(1, page - 1) if emoji == '⬅️' else min(total_pages, page + 1)
            if new_page == page:
                return
            session.state['page'] = new_page
            embed, _ = build_playlist_list_placard(
                items, page=new_page, per_page=10, format_duration_fn=format_duration, bot=self.client
            )
            await session.message.edit(embed=embed)

    async def _stop_guild_playback(self, guild_id: int, voice):
        player = self.client.voice_players.pop(guild_id, None)
        if player is not None:
            player._stopping = True
            player._cancel_idle_disconnect()
            async with player.queue_lock:
                player.queue.clear()
            player.loop_mode = 'off'
            player.current = None
            player.is_playing = False
        if voice.is_playing() or voice.is_paused():
            voice.stop()
        if voice.is_connected():
            await voice.disconnect()

    async def _ensure_voice_access(
        self,
        ctx,
        *,
        connect: bool = False,
        require_bot_connected: bool = False,
        allow_admin_override: bool = True,
    ):
        author_voice = getattr(ctx.author, 'voice', None)
        user_channel = getattr(author_voice, 'channel', None)
        is_admin = allow_admin_override and self._is_admin(ctx.author)
        connect_lock = self._connect_locks.setdefault(ctx.guild.id, asyncio.Lock())

        async with connect_lock:
            bot_vc = getattr(ctx.guild, 'voice_client', None) or ctx.voice_client

            if bot_vc is not None and bot_vc.is_connected():
                if user_channel is None:
                    if not (is_admin and not connect):
                        await ctx.send(embed=self._make_embed(
                            '🔊 Voice Channel Required',
                            f'Join **{bot_vc.channel.name}** to use music controls.',
                            color=discord.Color.orange(),
                        ))
                        return None
                elif user_channel.id != bot_vc.channel.id and not is_admin:
                    await ctx.send(embed=self._make_embed(
                        '🔊 Wrong Voice Channel',
                        f'You must be in **{bot_vc.channel.name}** to control playback.',
                        color=discord.Color.orange(),
                    ))
                    return None
                return bot_vc

            if require_bot_connected:
                await ctx.send(embed=self._make_embed(
                    '🔊 Not Connected',
                    'I am not currently connected to a voice channel.',
                    color=discord.Color.orange(),
                ))
                return None

            if user_channel is None:
                await ctx.send(embed=self._make_embed(
                    '🔊 Voice Channel Required',
                    '❌ Join a voice channel first!',
                    color=discord.Color.orange(),
                ))
                return None

            if not connect:
                return None

            me = ctx.guild.me
            if me is not None:
                perms = user_channel.permissions_for(me)
                if not perms.view_channel or not perms.connect or not perms.speak:
                    await ctx.send(embed=self._make_embed(
                        '🚫 Missing Voice Permissions',
                        f'I need **View Channel**, **Connect**, and **Speak** permissions in **{user_channel.name}**.',
                        color=discord.Color.red(),
                    ))
                    return None
                limit = getattr(user_channel, 'user_limit', 0) or 0
                if (
                    limit > 0
                    and len(getattr(user_channel, 'members', [])) >= limit
                    and not perms.move_members
                    and not perms.administrator
                ):
                    await ctx.send(embed=self._make_embed(
                        '🚫 Voice Channel Full',
                        f'**{user_channel.name}** is full.',
                        color=discord.Color.red(),
                    ))
                    return None

            try:
                return await user_channel.connect()
            except (discord.ClientException, discord.HTTPException, asyncio.TimeoutError) as exc:
                await ctx.send(embed=self._make_embed(
                    '⚠️ Voice Connection Failed',
                    f'Could not connect to **{user_channel.name}**: {exc}',
                    color=discord.Color.red(),
                ))
                return None

    # DEDICATED MUSIC CHANNEL CONFIGURATION
    @commands.group(name='music', invoke_without_command=True)
    @commands.guild_only()
    async def music(self, ctx):
        """Show the dedicated music channel configuration and usage."""
        store = getattr(self.client, 'store', None)
        cfg = store.settings(ctx.guild.id) if store else {}
        channel_id = cfg.get('music_channel')
        channel = ctx.guild.get_channel(channel_id) if channel_id else None
        if channel is not None:
            status = f'Dedicated music channel: {channel.mention}'
            missing = missing_cleanup_permissions(ctx.guild, channel)
            if missing:
                status += '\n⚠️ Missing permissions for 1-hour auto-cleanup: ' + ', '.join(missing) + '.'
        elif channel_id:
            status = (
                'The previously configured music channel was deleted. '
                'An administrator can set a replacement with `&music channel #channel`.'
            )
        else:
            status = (
                'No dedicated music channel is configured yet. '
                'An administrator with **Manage Server** can set one with `&music channel #channel`.'
            )
        embed = self._make_embed(
            '🎵 Music Configuration',
            (
                f'{status}\n\n'
                'Inside the dedicated music channel, supported commands also work without `&` '
                '(`play`, `skip`, `pause`, `resume`, `stop`, `queue`, `nowplaying`, `remove`, '
                '`clear`, `shuffle`, `loop`, `volume`, `playlist`).\n'
                'Administrators: `&music channel #channel` or `&music off`.'
            ),
        )
        await ctx.send(embed=embed)

    @music.command(name='channel')
    @commands.has_guild_permissions(manage_guild=True)
    async def music_channel(self, ctx, channel: discord.TextChannel = None):
        """Set or clear the dedicated music text channel for this server."""
        store = getattr(self.client, 'store', None)
        if store is None:
            return await ctx.send('Settings storage is unavailable.')
        cfg = store.settings(ctx.guild.id)
        cfg['music_channel'] = channel.id if channel else None
        store.save(ctx.guild.id, cfg)
        if channel is None:
            return await ctx.send(embed=self._make_embed(
                '🎵 Music Channel Cleared',
                'Dedicated music channel cleared. Music commands are paused until `&music channel #channel` is set.',
                color=discord.Color.orange(),
            ))
        warning = ''
        me = ctx.guild.me
        if me is not None:
            perms = channel.permissions_for(me)
            needed = []
            if not perms.view_channel:
                needed.append('View Channel')
            if not perms.send_messages:
                needed.append('Send Messages')
            if not perms.embed_links:
                needed.append('Embed Links')
            for perm_name in missing_cleanup_permissions(ctx.guild, channel):
                if perm_name not in needed:
                    needed.append(perm_name)
            if needed:
                warning = (
                    '\n⚠️ Make sure I have **' + '**, **'.join(needed)
                    + '** there (required for music responses and 1-hour cleanup).'
                )
        await ctx.send(embed=self._make_embed(
            '🎵 Music Channel Set',
            f'Music commands are now dedicated to {channel.mention}. '
            f'Users can use prefix-free music commands directly in {channel.mention}.{warning}',
        ))

    @music.command(name='off')
    @commands.has_guild_permissions(manage_guild=True)
    async def music_off(self, ctx):
        """Clear the dedicated music channel configuration."""
        await self.music_channel(ctx, channel=None)

    # PLAYLIST UTILITIES (LEGACY HELPER FUNCTIONS PRESERVED)
    def get_user_playlist(self, guild_id, user_id):
        gid, uid = str(guild_id), str(user_id)

        if gid not in playlists:
            playlists[gid] = {}

        if uid not in playlists[gid]:
            playlists[gid][uid] = {"songs": []}

        return playlists[gid][uid]

    # LEGACY PLAYLIST COMMANDS (PRESERVED)
    @commands.command()
    async def create_playlist(self, ctx):
        gid = str(ctx.guild.id)
        uid = str(ctx.author.id)

        if gid in playlists and uid in playlists[gid]:
            return await ctx.send("❌ You already have a playlist!")

        playlists.setdefault(gid, {})[uid] = {"songs": []}
        save_playlists(playlists)

        await ctx.send("🎵 Your playlist has been created!")

    @commands.command()
    async def delete_playlist(self, ctx):
        gid = str(ctx.guild.id)
        uid = str(ctx.author.id)

        if gid in playlists and uid in playlists[gid]:
            del playlists[gid][uid]
            save_playlists(playlists)
            return await ctx.send("🗑️ Your playlist has been deleted.")

        await ctx.send("❌ You don't have a playlist to delete.")

    @commands.command()
    async def add_to_playlist(self, ctx, *, song):
        data = self.get_user_playlist(ctx.guild.id, ctx.author.id)
        data["songs"].append(song)

        save_playlists(playlists)

        await ctx.send(f"➕ Added **{song}** to your playlist.")

    @commands.command()
    async def show_playlist(self, ctx):
        data = self.get_user_playlist(ctx.guild.id, ctx.author.id)

        if not data["songs"]:
            return await ctx.send("📭 Your playlist is empty.")

        msg = "🎶 **Your Playlist:**\n"
        for i, song in enumerate(data["songs"], start=1):
            msg += f"{i}. {song}\n"

        await ctx.send(msg)

    # PLAY PLAYLIST (WITH POSITION)
    @commands.command()
    async def play_playlist(self, ctx, start_pos: int = 1):
        data = self.get_user_playlist(ctx.guild.id, ctx.author.id)

        if not data["songs"]:
            return await ctx.send("❌ Your playlist is empty.")

        songs = data["songs"]

        if start_pos < 1 or start_pos > len(songs):
            return await ctx.send("❌ Invalid starting position.")

        voice = await self._ensure_voice_access(ctx, connect=True)
        if voice is None:
            return

        # Play from start_pos -> end
        for i in range(start_pos - 1, len(songs)):
            await ctx.invoke(self.client.get_command("play"), query=songs[i])

        await ctx.send(f"🎧 Playing your playlist from position **{start_pos}**…")

    # NAMED PLAYLIST MANAGEMENT SYSTEM
    def _split_playlist_and_query(self, guild_id: int, raw_args: str) -> tuple[str, str] | None:
        raw = raw_args.strip()
        if not raw:
            return None
        if raw[0] in {'"', "'"}:
            quote = raw[0]
            end_idx = raw.find(quote, 1)
            if end_idx > 1:
                first = raw[1:end_idx].strip()
                rest = raw[end_idx + 1:].strip()
                if first and rest:
                    return first, rest
        store = self._get_playlist_store()
        matched = store.match_name_and_rest(guild_id, raw)
        if matched is not None and matched[1]:
            return matched
        parts = raw.split(None, 1)
        if len(parts) == 2 and parts[0] and parts[1].strip():
            return parts[0], parts[1].strip()
        return None

    def _split_playlist_and_position(self, raw_args: str) -> tuple[str, int] | None:
        parts = raw_args.strip().rsplit(None, 1)
        if len(parts) != 2:
            return None
        raw_name, raw_pos = parts
        name = strip_wrapping_quotes(raw_name)
        try:
            position = int(raw_pos)
        except ValueError:
            return None
        if not name:
            return None
        return name, position

    def _parse_name_and_replace_flag(self, raw_args: str) -> tuple[str, bool]:
        tokens = raw_args.strip().split()
        replace = '--replace' in tokens
        filtered = [t for t in tokens if t != '--replace']
        return strip_wrapping_quotes(' '.join(filtered)), replace

    @commands.group(name='playlist', invoke_without_command=True)
    async def playlist(self, ctx):
        """Show named playlist commands and usage."""
        embed = self._make_embed(
            '🎶 Playlist Commands',
            (
                '`playlist create <name>` — Create a named playlist\n'
                '`playlist save <name> [--replace]` — Save current queue to a playlist\n'
                '`playlist load <name> [--replace]` — Load playlist into queue\n'
                '`playlist add <name> <song/query>` — Add a song to a playlist\n'
                '`playlist remove <name> <position>` — Remove a track by position\n'
                '`playlist show <name>` — View tracks and details\n'
                '`playlist list` — List all server playlists\n'
                '`playlist delete <name>` — Delete an owned playlist'
            ),
        )
        await ctx.send(embed=embed)

    @playlist.command(name='create')
    async def playlist_create(self, ctx, *, name: str):
        """Create an empty named playlist."""
        try:
            meta = self._get_playlist_store().create(ctx.guild.id, name, ctx.author.id)
        except PlaylistError as exc:
            return await ctx.send(embed=self._make_embed('⚠️ Playlist Error', str(exc), color=discord.Color.orange()))
        await ctx.send(embed=self._make_embed(
            '🎶 Playlist Created',
            f'Created playlist **{meta["name"]}** (Owner: {ctx.author.mention}).\n'
            f'Add tracks with `playlist add {meta["name"]} <song>` or `playlist save {meta["name"]}`.',
        ))

    @playlist.command(name='save')
    async def playlist_save(self, ctx, *, args: str):
        """Save the active server queue (and current track) into a named playlist."""
        name, replace = self._parse_name_and_replace_flag(args)
        if not name:
            return await ctx.send(embed=self._make_embed(
                '⚠️ Usage',
                'Provide a playlist name: `playlist save <name> [--replace]`',
                color=discord.Color.orange(),
            ))
        player = self.client.voice_players.get(ctx.guild.id)
        if player is None:
            return await ctx.send(embed=self._make_embed(
                '⚠️ Queue Empty',
                'There is no active music queue to save.',
                color=discord.Color.orange(),
            ))
        async with player.queue_lock:
            raw_items = []
            if player.current is not None:
                raw_items.append(player.current)
            raw_items.extend(player.queue)
            tracks = [Track.from_queue_item(item) for item in raw_items]
        try:
            meta, status = self._get_playlist_store().save_queue(
                ctx.guild.id,
                name,
                ctx.author.id,
                tracks,
                is_admin=self._is_admin(ctx.author),
                replace=replace,
            )
        except PlaylistError as exc:
            return await ctx.send(embed=self._make_embed('⚠️ Playlist Error', str(exc), color=discord.Color.orange()))
        action_word = {'created': 'Saved', 'replaced': 'Updated', 'filled': 'Saved'}.get(status, 'Saved')
        await ctx.send(embed=self._make_embed(
            '💾 Playlist Saved',
            f'{action_word} **{len(tracks)}** track(s) into playlist **{meta["name"]}**.',
        ))

    @playlist.command(name='load')
    async def playlist_load(self, ctx, *, args: str):
        """Load a saved playlist into the server music queue."""
        name, replace = self._parse_name_and_replace_flag(args)
        if not name:
            return await ctx.send(embed=self._make_embed(
                '⚠️ Usage',
                'Provide a playlist name: `playlist load <name> [--replace]`',
                color=discord.Color.orange(),
            ))
        try:
            meta = self._get_playlist_store().get(ctx.guild.id, name)
        except PlaylistError as exc:
            return await ctx.send(embed=self._make_embed('⚠️ Playlist Error', str(exc), color=discord.Color.orange()))

        tracks = meta['tracks']
        if not tracks:
            return await ctx.send(embed=self._make_embed(
                '📭 Empty Playlist',
                f'Playlist **{meta["name"]}** has no tracks yet.',
                color=discord.Color.orange(),
            ))

        voice = await self._ensure_voice_access(ctx, connect=True)
        if voice is None:
            return

        player = self._get_or_create_player(ctx)
        player.voice = voice

        added = 0
        skipped_dupes = 0
        skipped_limit = 0
        should_start = False
        async with player.queue_lock:
            if replace:
                player.queue.clear()
            existing_keys = set()
            if player.current is not None:
                existing_keys.add(player.current.dedup_key())
            for item in player.queue:
                existing_keys.add(Track.from_queue_item(item).dedup_key())

            for saved in tracks:
                if len(player.queue) >= MAX_QUEUE_SIZE:
                    skipped_limit += 1
                    continue
                key = saved.dedup_key()
                if key in existing_keys:
                    skipped_dupes += 1
                    continue
                existing_keys.add(key)
                queued = Track(
                    title=saved.title,
                    query=saved.query,
                    source_url=saved.source_url,
                    requester=ctx.author.display_name,
                    requester_id=ctx.author.id,
                    artist=saved.artist,
                    duration=saved.duration,
                    thumbnail=saved.thumbnail,
                )
                player.queue.append(queued)
                added += 1

            already_busy = (
                player.is_playing
                or player.is_starting
                or voice.is_playing()
                or voice.is_paused()
            )
            if added > 0 and not already_busy:
                player.is_starting = True
                should_start = True

        details = [f'Added **{added}** track(s) from **{meta["name"]}** to the queue.']
        if replace:
            details.append('Previous upcoming queue was replaced.')
        if skipped_dupes:
            details.append(f'Skipped **{skipped_dupes}** duplicate track(s) already in queue.')
        if skipped_limit:
            details.append(f'Skipped **{skipped_limit}** track(s) due to queue limit ({MAX_QUEUE_SIZE}).')

        await ctx.send(embed=self._make_embed('🎧 Playlist Loaded', '\n'.join(details)))
        if should_start:
            await player.start_from_queue()

    @playlist.command(name='add')
    async def playlist_add(self, ctx, *, args: str):
        """Resolve a track and append it to an existing playlist."""
        parsed = self._split_playlist_and_query(ctx.guild.id, args)
        if parsed is None:
            return await ctx.send(embed=self._make_embed(
                '⚠️ Usage',
                'Usage: `playlist add <name> <song/query>` (quote multi-word playlist names if needed).',
                color=discord.Color.orange(),
            ))
        name, query = parsed
        store = self._get_playlist_store()
        try:
            meta = store.get(ctx.guild.id, name)
            store._ensure_owner_or_admin(meta, ctx.author.id, self._is_admin(ctx.author))
        except PlaylistError as exc:
            return await ctx.send(embed=self._make_embed('⚠️ Playlist Error', str(exc), color=discord.Color.orange()))

        try:
            info = await asyncio.to_thread(extract_track_info, query)
        except Exception as exc:
            return await ctx.send(embed=self._make_embed(
                '⚠️ Track Lookup Failed',
                f'Could not find `{query}`: {exc}',
                color=discord.Color.orange(),
            ))

        track = build_track_from_info(
            query,
            info,
            requester=ctx.author.display_name,
            requester_id=ctx.author.id,
        )
        track.stream_url = None  # Never persist temporary stream URLs.
        try:
            meta, pos = store.add_track(
                ctx.guild.id,
                name,
                ctx.author.id,
                track,
                is_admin=self._is_admin(ctx.author),
            )
        except PlaylistError as exc:
            return await ctx.send(embed=self._make_embed('⚠️ Playlist Error', str(exc), color=discord.Color.orange()))

        embed = self._make_embed(
            '➕ Track Added to Playlist',
            f'Added **{track.title}** (`{format_duration(track.duration)}`) to **{meta["name"]}** at position **#{pos}**.',
        )
        if track.thumbnail:
            embed.set_thumbnail(url=track.thumbnail)
        await ctx.send(embed=embed)

    @playlist.command(name='remove')
    async def playlist_remove(self, ctx, *, args: str):
        """Remove a track by 1-based position from a playlist."""
        parsed = self._split_playlist_and_position(args)
        if parsed is None:
            return await ctx.send(embed=self._make_embed(
                '⚠️ Usage',
                'Usage: `playlist remove <name> <position>`',
                color=discord.Color.orange(),
            ))
        name, position = parsed
        try:
            meta, removed = self._get_playlist_store().remove_track(
                ctx.guild.id,
                name,
                ctx.author.id,
                position,
                is_admin=self._is_admin(ctx.author),
            )
        except PlaylistError as exc:
            return await ctx.send(embed=self._make_embed('⚠️ Playlist Error', str(exc), color=discord.Color.orange()))
        await ctx.send(embed=self._make_embed(
            '🗑️ Track Removed from Playlist',
            f'Removed **{removed.title}** from **{meta["name"]}**.',
        ))

    @playlist.command(name='show')
    async def playlist_show(self, ctx, *, name: str):
        """Display details and tracks for a named playlist."""
        try:
            meta = self._get_playlist_store().get(ctx.guild.id, name)
        except PlaylistError as exc:
            return await ctx.send(embed=warning_placard('⚠️ Playlist Error', str(exc), bot=self.client))

        embed, total_pages = build_playlist_show_placard(
            meta, page=1, per_page=10, format_duration_fn=format_duration, bot=self.client
        )
        msg = await ctx.send(embed=embed)
        if total_pages > 1:
            self.music_menus.register(
                msg,
                guild_id=ctx.guild.id,
                channel_id=ctx.channel.id,
                emojis=PAGINATION_EMOJIS,
                handler=self._handle_playlist_pagination,
                owner_id=ctx.author.id,
                validator=self._validate_music_reaction,
                timeout=180.0,
                kind='playlist_show',
                state={'page': 1, 'name': meta['name']},
            )
            await self.music_menus.attach_reactions(msg, PAGINATION_EMOJIS)

    @playlist.command(name='list')
    async def playlist_list(self, ctx):
        """List all saved playlists in this server."""
        items = self._get_playlist_store().list_guild(ctx.guild.id)
        embed, total_pages = build_playlist_list_placard(
            items, page=1, per_page=10, format_duration_fn=format_duration, bot=self.client
        )
        msg = await ctx.send(embed=embed)
        if total_pages > 1:
            self.music_menus.register(
                msg,
                guild_id=ctx.guild.id,
                channel_id=ctx.channel.id,
                emojis=PAGINATION_EMOJIS,
                handler=self._handle_playlist_pagination,
                owner_id=ctx.author.id,
                validator=self._validate_music_reaction,
                timeout=180.0,
                kind='playlist_list',
                state={'page': 1},
            )
            await self.music_menus.attach_reactions(msg, PAGINATION_EMOJIS)

    @playlist.command(name='delete')
    async def playlist_delete(self, ctx, *, name: str):
        """Delete a named playlist (owner or administrator only)."""
        try:
            meta = self._get_playlist_store().delete(
                ctx.guild.id,
                name,
                ctx.author.id,
                is_admin=self._is_admin(ctx.author),
            )
        except PlaylistError as exc:
            return await ctx.send(embed=self._make_embed('⚠️ Playlist Error', str(exc), color=discord.Color.orange()))
        await ctx.send(embed=self._make_embed(
            '🗑️ Playlist Deleted',
            f'Deleted playlist **{meta["name"]}**.',
        ))

    # MUSIC COMMANDS
    @commands.command()
    async def join(self, ctx):
        if ctx.author.voice:
            channel = ctx.author.voice.channel
            me = ctx.guild.me
            if me is not None:
                perms = channel.permissions_for(me)
                if not perms.view_channel or not perms.connect or not perms.speak:
                    return await ctx.send(embed=error_placard(
                        '🚫 Missing Voice Permissions',
                        f'I need **View Channel**, **Connect**, and **Speak** permissions in **{channel.name}**.',
                        bot=self.client,
                    ))
            voice_client = getattr(ctx.guild, 'voice_client', None) or discord.utils.get(ctx.bot.voice_clients, guild=ctx.guild)
            if voice_client and voice_client.is_connected():
                if voice_client.channel.id != channel.id and not self._is_admin(ctx.author):
                    return await ctx.send(embed=warning_placard(
                        '🔊 Wrong Voice Channel',
                        f'You must be in **{voice_client.channel.name}** to move the bot.',
                        bot=self.client,
                    ))
                await voice_client.move_to(channel)
            else:
                await channel.connect()

            await ctx.send(embed=success_placard(
                '🟢 Voice Connected',
                f'Joined **{channel.name}**.',
                bot=self.client,
                requester=ctx.author,
            ))
        else:
            await ctx.send(embed=warning_placard(
                '🔊 Voice Channel Required',
                'Join a voice channel first!',
                bot=self.client,
            ))

    @commands.command()
    async def leave(self, ctx):
        bot_vc = getattr(ctx.guild, 'voice_client', None) or ctx.voice_client
        if bot_vc:
            voice = await self._ensure_voice_access(ctx, require_bot_connected=True)
            if voice is None:
                return
            player = self.client.voice_players.get(ctx.guild.id)
            if player is not None and player.now_playing_message is not None:
                await self.music_menus.close(player.now_playing_message.id)
            await self._stop_guild_playback(ctx.guild.id, voice)
            await ctx.send(embed=self._make_embed(
                '👋 Disconnected',
                'Left the voice channel and cleared the queue.',
            ))
        else:
            await ctx.send(embed=warning_placard(
                '🔊 Not Connected',
                "I'm not in a voice channel.",
                bot=self.client,
            ))

    async def _send_or_edit_placard(self, ctx, message_obj, embed: discord.Embed):
        if message_obj is not None and hasattr(message_obj, 'edit'):
            try:
                await message_obj.edit(embed=embed)
                return message_obj
            except discord.HTTPException:
                pass
        return await ctx.send(embed=embed)

    async def _enqueue_and_start_query(
        self,
        ctx,
        query: str,
        *,
        show_request_placard: bool = False,
    ):
        query = query.strip()
        if not query:
            return await ctx.send(embed=self._make_embed(
                '⚠️ Usage',
                'Provide a song name or URL: `play <song/query>`',
                color=discord.Color.orange(),
            ))

        voice = await self._ensure_voice_access(ctx, connect=True)
        if voice is None:
            return

        player = self._get_or_create_player(ctx)
        player.voice = voice

        request_msg = None
        if show_request_placard:
            is_busy = (
                player.is_playing
                or player.is_starting
                or voice.is_playing()
                or voice.is_paused()
            )
            request_msg = await ctx.send(embed=build_music_request_placard(
                query,
                requester=ctx.author,
                search_status='Searching...',
                queue_position='Pending',
                playback_status='Playing another track' if is_busy else 'Idle — preparing playback',
                bot=self.client,
            ))

        try:
            info = await asyncio.to_thread(extract_track_info, query)
            track = build_track_from_info(
                query,
                info,
                requester=ctx.author.display_name,
                requester_id=ctx.author.id,
            )
        except Exception as exc:
            if not player.is_playing and not player.queue:
                player._schedule_idle_disconnect()
            if show_request_placard:
                active = player.is_playing or voice.is_playing() or voice.is_paused()
                return await self._send_or_edit_placard(
                    ctx,
                    request_msg,
                    build_music_request_placard(
                        query,
                        requester=ctx.author,
                        search_status='No Result Found',
                        queue_position='Not Queued',
                        playback_status='Playing' if active else 'Idle',
                        error_message=str(exc),
                        bot=self.client,
                    ),
                )
            return await ctx.send(embed=self._make_embed(
                '⚠️ Search Failed',
                f'Could not load **{query}**: {exc}',
                color=discord.Color.orange(),
            ))

        async with player.queue_lock:
            if len(player.queue) >= MAX_QUEUE_SIZE:
                if show_request_placard:
                    return await self._send_or_edit_placard(
                        ctx,
                        request_msg,
                        build_music_request_placard(
                            query,
                            requester=ctx.author,
                            search_status='Resolved',
                            queue_position=f'Full (Max {MAX_QUEUE_SIZE})',
                            playback_status='Queue Full',
                            error_message=f'The queue has reached the maximum of {MAX_QUEUE_SIZE} tracks.',
                            bot=self.client,
                        ),
                    )
                return await ctx.send(embed=self._make_embed(
                    '⚠️ Queue Full',
                    f'The queue has reached the maximum of {MAX_QUEUE_SIZE} tracks.',
                    color=discord.Color.orange(),
                ))
            player.queue.append(track)
            position = len(player.queue)
            already_busy = (
                player.is_playing
                or player.is_starting
                or voice.is_playing()
                or voice.is_paused()
            )
            if not already_busy:
                player.is_starting = True

        if already_busy:
            if show_request_placard:
                await self._send_or_edit_placard(
                    ctx,
                    request_msg,
                    build_music_request_placard(
                        query,
                        requester=ctx.author,
                        search_status='Resolved',
                        queue_position=f'#{position}',
                        playback_status='Queued',
                        track=track,
                        format_duration_fn=format_duration,
                        bot=self.client,
                    ),
                )
            else:
                embed = self._make_embed(
                    '➕ Added to Queue',
                    f'**{track.title}** (`{format_duration(track.duration)}`) — Position **#{position}**',
                )
                if track.thumbnail:
                    embed.set_thumbnail(url=track.thumbnail)
                await ctx.send(embed=embed)
        else:
            if show_request_placard:
                await self._send_or_edit_placard(
                    ctx,
                    request_msg,
                    build_music_request_placard(
                        query,
                        requester=ctx.author,
                        search_status='Resolved',
                        queue_position='Now Playing (#1)',
                        playback_status='Starting playback',
                        track=track,
                        format_duration_fn=format_duration,
                        bot=self.client,
                    ),
                )
            await player.start_from_queue()

    @commands.command()
    async def play(self, ctx, *, query: str):
        await self._enqueue_and_start_query(ctx, query, show_request_placard=False)

    @commands.command()
    async def skip(self, ctx):
        voice = await self._ensure_voice_access(ctx, require_bot_connected=True)
        if voice is None:
            return
        if voice.is_playing() or voice.is_paused():
            player = self.client.voice_players.get(ctx.guild.id)
            title = player.current.title if player and player.current else 'Current track'
            if player is not None:
                player._skipping = True
            voice.stop()
            await ctx.send(embed=self._make_embed('⏭️ Track Skipped', f'Skipped **{title}**.'))
        else:
            await ctx.send(embed=warning_placard('⏭️ Skip', 'Nothing is currently playing to skip.', bot=self.client))

    @commands.command()
    async def pause(self, ctx):
        voice = await self._ensure_voice_access(ctx, require_bot_connected=True)
        if voice is None:
            return
        if voice.is_playing():
            voice.pause()
            player = self.client.voice_players.get(ctx.guild.id)
            if player and player.now_playing_message and player.current:
                try:
                    await player.now_playing_message.edit(embed=player._build_now_playing_embed(
                        player.current, paused=True, status_note=f'Paused by {ctx.author.display_name}',
                    ))
                except discord.HTTPException:
                    pass
            await ctx.send(embed=self._make_embed('⏸️ Paused', 'Playback paused.'))
        else:
            await ctx.send(embed=warning_placard('⏸️ Pause', 'Nothing is currently playing.', bot=self.client))

    @commands.command()
    async def resume(self, ctx):
        voice = await self._ensure_voice_access(ctx, require_bot_connected=True)
        if voice is None:
            return
        if voice.is_paused():
            voice.resume()
            player = self.client.voice_players.get(ctx.guild.id)
            if player and player.now_playing_message and player.current:
                try:
                    await player.now_playing_message.edit(embed=player._build_now_playing_embed(
                        player.current, paused=False, status_note=f'Resumed by {ctx.author.display_name}',
                    ))
                except discord.HTTPException:
                    pass
            await ctx.send(embed=success_placard('▶️ Resumed', 'Playback resumed.', bot=self.client))
        else:
            await ctx.send(embed=warning_placard('▶️ Resume', 'Playback is not paused.', bot=self.client))

    @commands.command()
    async def stop(self, ctx):
        bot_vc = getattr(ctx.guild, 'voice_client', None) or ctx.voice_client
        if not bot_vc:
            return await ctx.send(embed=warning_placard('⏹️ Stop', 'Not playing anything.', bot=self.client))
        voice = await self._ensure_voice_access(ctx, require_bot_connected=True)
        if voice is None:
            return
        player = self.client.voice_players.get(ctx.guild.id)
        if player is not None and player.now_playing_message is not None:
            await self.music_menus.close(player.now_playing_message.id)
        await self._stop_guild_playback(ctx.guild.id, voice)
        await ctx.send(embed=warning_placard('⏹️ Stopped', 'Playback stopped and queue cleared.', bot=self.client))

    @commands.command(aliases=['np'])
    async def nowplaying(self, ctx):
        """Show details and interactive controls for the currently playing track."""
        player = self.client.voice_players.get(ctx.guild.id)
        if player is None or player.current is None:
            return await ctx.send(embed=self._make_embed(
                '🎵 Now Playing',
                'Nothing is currently playing.',
            ))
        bot_vc = getattr(ctx.guild, 'voice_client', None) or ctx.voice_client
        if bot_vc and bot_vc.is_connected():
            player.voice = bot_vc
            await player._publish_now_playing(player.current, target_channel=ctx.channel, force_new=True)
        else:
            await ctx.send(embed=player._build_now_playing_embed(player.current))

    @commands.command()
    async def queue(self, ctx):
        player = self.client.voice_players.get(ctx.guild.id)
        await self._send_queue_placard(ctx.channel, ctx.guild, player, page=1)

    @commands.command()
    async def remove(self, ctx, position: int):
        """Remove an upcoming track by 1-based queue position."""
        voice = await self._ensure_voice_access(ctx, require_bot_connected=True)
        if voice is None:
            return
        player = self.client.voice_players.get(ctx.guild.id)
        if player is None:
            return await ctx.send(embed=self._make_embed('🎵 Music Queue', 'Queue is empty.', color=discord.Color.orange()))

        async with player.queue_lock:
            if not player.queue:
                return await ctx.send(embed=self._make_embed('🎵 Music Queue', 'Queue is empty.', color=discord.Color.orange()))
            if position < 1 or position > len(player.queue):
                return await ctx.send(embed=self._make_embed(
                    '⚠️ Invalid Position',
                    f'Choose a position between 1 and {len(player.queue)}.',
                    color=discord.Color.orange(),
                ))
            removed = Track.from_queue_item(player.queue.pop(position - 1))

        await ctx.send(embed=self._make_embed(
            '🗑️ Removed Track',
            f'Removed **{removed.title}** (position #{position}) from the queue.',
        ))

    @commands.command()
    async def clear(self, ctx):
        """Clear all upcoming songs from the queue."""
        voice = await self._ensure_voice_access(ctx, require_bot_connected=True)
        if voice is None:
            return
        player = self.client.voice_players.get(ctx.guild.id)
        if player is None:
            return await ctx.send(embed=self._make_embed('🎵 Music Queue', 'Queue is already empty.'))
        async with player.queue_lock:
            count = len(player.queue)
            player.queue.clear()
        await ctx.send(embed=self._make_embed(
            '🧹 Queue Cleared',
            f'Cleared **{count}** upcoming track(s) from the queue.',
        ))

    @commands.command()
    async def shuffle(self, ctx):
        """Shuffle all upcoming tracks in the queue."""
        voice = await self._ensure_voice_access(ctx, require_bot_connected=True)
        if voice is None:
            return
        player = self.client.voice_players.get(ctx.guild.id)
        if player is None:
            return await ctx.send(embed=self._make_embed('🎵 Music Queue', 'Queue is empty.', color=discord.Color.orange()))
        async with player.queue_lock:
            if len(player.queue) < 2:
                return await ctx.send(embed=self._make_embed(
                    '🔀 Shuffle',
                    'Need at least 2 upcoming tracks in the queue to shuffle.',
                    color=discord.Color.orange(),
                ))
            random.shuffle(player.queue)
            count = len(player.queue)
        await ctx.send(embed=self._make_embed(
            '🔀 Queue Shuffled',
            f'Shuffled **{count}** upcoming track(s).',
        ))

    @commands.command()
    async def loop(self, ctx, mode: str = None):
        """Set or view loop mode: song, queue, or off."""
        player = self.client.voice_players.get(ctx.guild.id)
        if mode is None:
            current_mode = player.loop_mode if player else 'off'
            return await ctx.send(embed=self._make_embed(
                '🔁 Loop Mode',
                f'Current loop mode: **`{current_mode}`**\nUsage: `loop song`, `loop queue`, or `loop off`.',
            ))

        voice = await self._ensure_voice_access(ctx, require_bot_connected=True)
        if voice is None:
            return
        player = self._get_or_create_player(ctx)
        normalized = mode.strip().lower()
        aliases = {'track': 'song', 'single': 'song', 'all': 'queue', 'none': 'off'}
        normalized = aliases.get(normalized, normalized)
        if normalized not in {'song', 'queue', 'off'}:
            return await ctx.send(embed=self._make_embed(
                '⚠️ Invalid Loop Mode',
                'Choose one of: `loop song`, `loop queue`, or `loop off`.',
                color=discord.Color.orange(),
            ))
        player.loop_mode = normalized
        if player.now_playing_message and player.current:
            try:
                await player.now_playing_message.edit(embed=player._build_now_playing_embed(
                    player.current, status_note=f'Loop mode set to {normalized}',
                ))
            except discord.HTTPException:
                pass
        await ctx.send(embed=self._make_embed(
            '🔁 Loop Updated',
            f'Loop mode set to **`{normalized}`**.',
        ))

    @commands.command()
    async def volume(self, ctx, level: int = None):
        """View or set playback volume from 1 to 100."""
        player = self.client.voice_players.get(ctx.guild.id)
        if level is None:
            pct = int(round((player.volume if player else 1.0) * 100))
            return await ctx.send(embed=self._make_embed(
                '🔊 Volume',
                f'Current volume: **`{pct}%`**\nChange with `volume <1-100>`.',
            ))

        voice = await self._ensure_voice_access(ctx, require_bot_connected=True)
        if voice is None:
            return
        if not 1 <= level <= 100:
            return await ctx.send(embed=self._make_embed(
                '⚠️ Invalid Volume',
                'Provide a volume percentage between **1** and **100**.',
                color=discord.Color.orange(),
            ))
        player = self._get_or_create_player(ctx)
        player.volume = level / 100.0
        if isinstance(getattr(voice, 'source', None), discord.PCMVolumeTransformer):
            voice.source.volume = player.volume
        if player.now_playing_message and player.current:
            try:
                await player.now_playing_message.edit(embed=player._build_now_playing_embed(
                    player.current, status_note=f'Volume set to {level}%',
                ))
            except discord.HTTPException:
                pass
        await ctx.send(embed=self._make_embed(
            '🔊 Volume Updated',
            f'Playback volume set to **`{level}%`**.',
        ))


async def setup(client):
    await client.add_cog(Music(client))
