from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, MagicMock

import discord

from main import NexusBot
from services.message_cleanup import MessageCleanupService, missing_cleanup_permissions
from services.store import Store


def make_perms(
    *,
    view_channel=True,
    read_message_history=True,
    manage_messages=True,
    send_messages=True,
    embed_links=True,
    manage_guild=False,
    administrator=False,
):
    return NS(
        view_channel=view_channel,
        read_message_history=read_message_history,
        manage_messages=manage_messages,
        send_messages=send_messages,
        embed_links=embed_links,
        manage_guild=manage_guild,
        administrator=administrator,
    )


def make_message(msg_id: int, created_at: datetime, *, pinned: bool = False, deletable: bool = True):
    msg = MagicMock()
    msg.id = msg_id
    msg.created_at = created_at
    msg.pinned = pinned
    msg.type = NS(is_deletable=lambda: deletable)
    msg.delete = AsyncMock()
    return msg


class FakeChannel:
    def __init__(self, channel_id: int, messages: list, *, perms=None, name: str = 'chan'):
        self.id = channel_id
        self.name = name
        self.mention = f'<#{channel_id}>'
        self.messages = list(messages)
        self._perms = perms or make_perms()
        self.deleted_batches: list[list] = []
        self.send = AsyncMock()
        self.history_calls = 0
        for msg in self.messages:
            self._bind_delete(msg)

    def _bind_delete(self, msg):
        orig = msg.delete

        async def _delete_and_remove(*args, **kwargs):
            res = await orig(*args, **kwargs)
            self.messages = [m for m in self.messages if m.id != msg.id]
            return res

        msg.delete = AsyncMock(side_effect=_delete_and_remove)

    def permissions_for(self, _member):
        return self._perms

    async def delete_messages(self, batch):
        batch_list = list(batch)
        self.deleted_batches.append(batch_list)
        ids = {m.id for m in batch_list}
        self.messages = [m for m in self.messages if m.id not in ids]

    async def history(self, *, limit=None, before=None, oldest_first=False):
        self.history_calls += 1
        items = list(self.messages)
        # Note: deliberately yield all messages regardless of `before` in some tests
        # so the service's own timestamp filter is also strictly exercised.
        for item in items:
            yield item


def make_guild(guild_id: int, channels: dict[int, FakeChannel], *, me=None):
    return NS(
        id=guild_id,
        me=me or NS(id=42),
        get_channel=lambda cid: channels.get(cid),
    )


class MessageCleanupTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 17, 15, 0, 0, tzinfo=timezone.utc)
        self.store = Store(':memory:', None)

    def tearDown(self):
        self.store.close()

    def _service(self, guilds, *, now_mono=0.0):
        bot = NS(
            store=self.store,
            guilds=guilds,
            wait_until_ready=AsyncMock(),
        )
        return MessageCleanupService(
            bot,
            batch_delay=0,
            single_delay=0,
            clock=lambda: now_mono,
        )

    async def test_retention_boundary_younger_preserved_older_deleted(self):
        # 59m old (keep), exact 60m old (delete), 90m old (delete)
        m_young = make_message(1, self.now - timedelta(minutes=59))
        m_edge = make_message(2, self.now - timedelta(hours=1))
        m_old = make_message(3, self.now - timedelta(minutes=90))
        ch_ai = FakeChannel(101, [m_young, m_edge, m_old], name='ai-chat')

        cfg = self.store.settings(1)
        cfg['ai_channel'] = 101
        self.store.save(1, cfg)

        guild = make_guild(1, {101: ch_ai})
        svc = self._service([guild])
        results = await svc.run_once(now=self.now)

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].deleted, 2)
        self.assertEqual([m.id for m in ch_ai.messages], [1])
        m_young.delete.assert_not_awaited()

    async def test_ai_music_and_unrelated_channels_isolation(self):
        old_ts = self.now - timedelta(hours=2)
        young_ts = self.now - timedelta(minutes=15)

        ai_old = make_message(10, old_ts)
        ai_young = make_message(11, young_ts)
        music_old_1 = make_message(20, old_ts)
        music_old_2 = make_message(21, old_ts)
        general_old = make_message(30, old_ts)
        general_old.content = 'play music ai chat'

        ch_ai = FakeChannel(101, [ai_old, ai_young], name='ai')
        ch_music = FakeChannel(102, [music_old_1, music_old_2], name='music')
        ch_general = FakeChannel(103, [general_old], name='general')

        cfg = self.store.settings(1)
        cfg['ai_channel'] = 101
        cfg['music_channel'] = 102
        self.store.save(1, cfg)

        guild = make_guild(1, {101: ch_ai, 102: ch_music, 103: ch_general})
        svc = self._service([guild])
        results = await svc.run_once(now=self.now)

        self.assertEqual(len(results), 2)
        self.assertEqual([m.id for m in ch_ai.messages], [11])
        ai_old.delete.assert_awaited_once()
        self.assertEqual(ch_music.messages, [])
        self.assertEqual(len(ch_music.deleted_batches), 1)
        # Unrelated channel untouched even with AI/music words
        self.assertEqual([m.id for m in ch_general.messages], [30])
        self.assertEqual(ch_general.history_calls, 0)

    async def test_unconfigured_channels_never_cleaned(self):
        ch_general = FakeChannel(103, [make_message(1, self.now - timedelta(hours=3))])
        guild = make_guild(1, {103: ch_general})
        svc = self._service([guild])
        results = await svc.run_once(now=self.now)
        self.assertEqual(results, [])
        self.assertEqual(ch_general.history_calls, 0)

    async def test_pinned_messages_preserved(self):
        old_ts = self.now - timedelta(hours=4)
        pinned_msg = make_message(1, old_ts, pinned=True)
        normal_old_1 = make_message(2, old_ts)
        normal_old_2 = make_message(3, old_ts)
        ch_music = FakeChannel(102, [pinned_msg, normal_old_1, normal_old_2])

        cfg = self.store.settings(1)
        cfg['music_channel'] = 102
        self.store.save(1, cfg)

        svc = self._service([make_guild(1, {102: ch_music})])
        results = await svc.run_once(now=self.now)

        self.assertEqual(results[0].deleted, 2)
        self.assertEqual(results[0].preserved_pinned, 1)
        self.assertEqual([m.id for m in ch_music.messages], [1])
        pinned_msg.delete.assert_not_awaited()

    async def test_cleanup_persists_across_bot_restarts(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / 'state.sqlite3'
            store1 = Store(db_path, None)
            cfg = store1.settings(1)
            cfg['ai_channel'] = 201
            cfg['music_channel'] = 202
            store1.save(1, cfg)
            store1.close()

            # Simulate bot restart with a fresh Store + NexusBot
            store2 = Store(db_path, None)
            bot2 = NexusBot(store2)
            try:
                old_ts = self.now - timedelta(hours=2)
                ch_ai = FakeChannel(201, [make_message(1, old_ts), make_message(2, old_ts)])
                ch_music = FakeChannel(202, [make_message(3, old_ts)])
                guild = make_guild(1, {201: ch_ai, 202: ch_music})
                bot2._connection._guilds = {1: guild}
                bot2.message_cleanup.batch_delay = 0
                bot2.message_cleanup.single_delay = 0

                results = await bot2.message_cleanup.run_once(now=self.now)
                self.assertEqual(sum(r.deleted for r in results), 3)
                self.assertEqual(ch_ai.messages, [])
                self.assertEqual(ch_music.messages, [])
            finally:
                await bot2.close()

    async def test_missing_permissions_logged_warns_admin_and_continues(self):
        old_ts = self.now - timedelta(hours=2)
        ch_ai = FakeChannel(
            101,
            [make_message(1, old_ts)],
            perms=make_perms(view_channel=True, read_message_history=False, manage_messages=False),
            name='ai',
        )
        ch_music = FakeChannel(
            102,
            [make_message(2, old_ts), make_message(3, old_ts)],
            perms=make_perms(),
            name='music',
        )
        ch_logs = FakeChannel(199, [], perms=make_perms(), name='mod-logs')

        cfg = self.store.settings(1)
        cfg['ai_channel'] = 101
        cfg['music_channel'] = 102
        cfg['log_channel'] = 199
        self.store.save(1, cfg)

        guild = make_guild(1, {101: ch_ai, 102: ch_music, 199: ch_logs})
        svc = self._service([guild], now_mono=100.0)

        with self.assertLogs('nexus.cleanup', level='WARNING') as logs:
            results = await svc.run_once(now=self.now)

        statuses = {r.channel_id: r for r in results}
        self.assertEqual(statuses[101].status, 'missing_permissions')
        self.assertEqual(statuses[101].missing_permissions, ['Read Message History', 'Manage Messages'])
        self.assertEqual(statuses[102].status, 'ok')
        self.assertEqual(statuses[102].deleted, 2)
        self.assertEqual(len(ch_ai.messages), 1)
        self.assertEqual(ch_music.messages, [])
        ch_logs.send.assert_awaited_once()
        self.assertIn('missing permissions', ch_logs.send.call_args.args[0].lower())
        self.assertTrue(any('101' in entry for entry in logs.output))

    async def test_deleted_or_unavailable_channels_handled_gracefully(self):
        old_ts = self.now - timedelta(hours=2)
        ch_music = FakeChannel(102, [make_message(1, old_ts)])

        cfg = self.store.settings(1)
        cfg['ai_channel'] = 999  # deleted channel
        cfg['music_channel'] = 102
        self.store.save(1, cfg)

        guild = make_guild(1, {102: ch_music})
        svc = self._service([guild])
        results = await svc.run_once(now=self.now)

        statuses = {r.channel_id: r.status for r in results}
        self.assertEqual(statuses[999], 'missing')
        self.assertEqual(statuses[102], 'ok')
        self.assertEqual(self.store.settings(1)['ai_channel'], 999)

    async def test_pagination_and_14_day_fallback(self):
        # 250 bulk-eligible messages (2h old) + 2 old messages (>14d old)
        bulk_ts = self.now - timedelta(hours=2)
        ancient_ts = self.now - timedelta(days=20)
        msgs = [make_message(i, bulk_ts) for i in range(1, 251)]
        ancient = [make_message(301, ancient_ts), make_message(302, ancient_ts)]
        ch_ai = FakeChannel(101, msgs + ancient)

        cfg = self.store.settings(1)
        cfg['ai_channel'] = 101
        self.store.save(1, cfg)

        svc = self._service([make_guild(1, {101: ch_ai})])
        results = await svc.run_once(now=self.now)

        self.assertEqual(results[0].deleted, 252)
        self.assertEqual([len(b) for b in ch_ai.deleted_batches], [100, 100, 50])
        ancient[0].delete.assert_awaited_once()
        ancient[1].delete.assert_awaited_once()

    async def test_shared_ai_and_music_channel_cleaned_once(self):
        old_ts = self.now - timedelta(hours=2)
        ch_shared = FakeChannel(101, [make_message(1, old_ts), make_message(2, old_ts)])

        cfg = self.store.settings(1)
        cfg['ai_channel'] = 101
        cfg['music_channel'] = 101
        self.store.save(1, cfg)

        svc = self._service([make_guild(1, {101: ch_shared})])
        results = await svc.run_once(now=self.now)

        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].label, 'AI & Music')
        self.assertEqual(ch_shared.history_calls, 1)
        self.assertEqual(results[0].deleted, 2)

    async def test_task_starts_once_and_shuts_down_cleanly(self):
        async with NexusBot(Store(':memory:', None)) as bot:
            await bot.setup_hook()
            self.assertTrue(bot.message_cleanup.is_running)
            # Subsequent start() / on_ready() calls must not start a duplicate task
            task_before = bot.message_cleanup._task.get_task()
            self.assertFalse(bot.message_cleanup.start())
            bot.ws = NS(open=False, change_presence=AsyncMock())
            await bot.on_ready()
            self.assertIs(bot.message_cleanup._task.get_task(), task_before)
        self.assertFalse(bot.message_cleanup.is_running)

    async def test_admin_setup_commands_warn_on_missing_cleanup_permissions(self):
        async with NexusBot(Store(':memory:', None)) as bot:
            await bot.setup_hook()
            ch = FakeChannel(
                101,
                [],
                perms=make_perms(view_channel=True, send_messages=True, embed_links=True,
                                 read_message_history=False, manage_messages=False),
                name='music-or-ai',
            )
            guild = make_guild(1, {101: ch}, me=NS(id=42))
            ctx = NS(
                bot=bot,
                guild=guild,
                channel=ch,
                author=NS(id=10, guild_permissions=make_perms(manage_guild=True, administrator=True)),
                send=ch.send,
            )
            music_cog = bot.get_cog('Music')
            ai_cog = bot.get_cog('AIChat')
            await music_cog.music_channel(ctx, channel=ch)
            music_embed = ch.send.call_args.kwargs['embed']
            self.assertIn('Read Message History', music_embed.description)
            self.assertIn('Manage Messages', music_embed.description)

            await ai_cog.channel(ctx, channel=ch)
            ai_msg = ch.send.call_args.args[0]
            self.assertIn('Read Message History', ai_msg)
            self.assertIn('Manage Messages', ai_msg)

    async def test_api_failure_and_rate_limit_do_not_terminate_loop(self):
        old_ts = self.now - timedelta(hours=2)
        ch_fail = FakeChannel(101, [make_message(1, old_ts), make_message(2, old_ts)])
        ch_fail.delete_messages = AsyncMock(
            side_effect=discord.HTTPException(NS(status=500, reason='Server Error'), 'boom')
        )
        ch_ok = FakeChannel(102, [make_message(3, old_ts), make_message(4, old_ts)])

        cfg = self.store.settings(1)
        cfg['ai_channel'] = 101
        cfg['music_channel'] = 102
        self.store.save(1, cfg)

        guild = make_guild(1, {101: ch_fail, 102: ch_ok})
        svc = self._service([guild])
        svc.bot.wait_until_ready = AsyncMock()
        svc._task.change_interval(seconds=60)
        svc.start()
        try:
            await svc._loop_tick()
            self.assertTrue(svc.is_running)
            self.assertEqual(ch_ok.messages, [])

            # Rate-limit retry test on subsequent pass
            ch_rl = FakeChannel(101, [make_message(5, old_ts), make_message(6, old_ts)])
            attempts = {'n': 0}
            orig_delete_messages = FakeChannel.delete_messages

            async def rate_limited_delete(batch):
                attempts['n'] += 1
                if attempts['n'] == 1:
                    exc = discord.HTTPException(NS(status=429, reason='Too Many Requests'), 'slow down')
                    exc.retry_after = 0.01
                    raise exc
                await orig_delete_messages(ch_rl, batch)

            ch_rl.delete_messages = rate_limited_delete
            guild.get_channel = lambda cid: ch_rl if cid == 101 else ch_ok
            results = await svc.run_once(now=self.now)
            self.assertEqual(results[0].deleted, 2)
            self.assertTrue(svc.is_running)
        finally:
            await svc.stop()

    async def test_missing_cleanup_permissions_helper(self):
        ch = FakeChannel(
            101,
            [],
            perms=make_perms(view_channel=True, read_message_history=False, manage_messages=False),
        )
        guild = make_guild(1, {101: ch})
        self.assertEqual(
            missing_cleanup_permissions(guild, ch),
            ['Read Message History', 'Manage Messages'],
        )


if __name__ == '__main__':
    unittest.main()
