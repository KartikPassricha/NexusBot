import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import discord
from discord.ext import commands

from cogs.moderation import AutoModeration
from main import NexusBot
from services.embeds import build_help_page
from services.store import Store


def make_perms(
    *,
    administrator=False,
    manage_guild=False,
    manage_messages=True,
    view_channel=True,
    read_message_history=True,
    send_messages=True,
    embed_links=True,
):
    return NS(
        administrator=administrator,
        manage_guild=manage_guild,
        manage_messages=manage_messages,
        view_channel=view_channel,
        read_message_history=read_message_history,
        send_messages=send_messages,
        embed_links=embed_links,
    )


def make_msg(msg_id: int, created_at: datetime, *, pinned: bool = False, author_bot: bool = False, embeds=None):
    m = MagicMock()
    m.id = msg_id
    m.created_at = created_at
    m.pinned = pinned
    m.author = NS(bot=author_bot)
    m.embeds = embeds or []
    m.type = NS(is_deletable=lambda: True)
    m.delete = AsyncMock()
    return m


class FakePurgeChannel:
    def __init__(self, channel_id: int, messages: list, *, perms=None, guild=None, name: str = 'ai-chat'):
        self.id = channel_id
        self.name = name
        self.mention = f'<#{channel_id}>'
        self.guild = guild
        self.messages = list(messages)
        self._perms = perms or make_perms(administrator=True)
        self.deleted_batches: list[list[int]] = []
        self.deleted_single: list[int] = []
        self.sent_calls: list[dict] = []
        for msg in self.messages:
            self._bind_delete(msg)

    def _bind_delete(self, msg):
        orig = msg.delete

        async def _delete_and_remove(*args, **kwargs):
            res = await orig(*args, **kwargs)
            self.deleted_single.append(msg.id)
            self.messages = [m for m in self.messages if m.id != msg.id]
            return res

        msg.delete = AsyncMock(side_effect=_delete_and_remove)

    def permissions_for(self, _member):
        return self._perms

    async def delete_messages(self, batch):
        batch_ids = [m.id for m in batch]
        self.deleted_batches.append(batch_ids)
        id_set = set(batch_ids)
        self.messages = [m for m in self.messages if m.id not in id_set]

    async def history(self, *, limit=None, before=None, oldest_first=False):
        for m in list(self.messages):
            if before is not None and m.created_at >= before:
                continue
            yield m

    async def send(self, *args, **kwargs):
        sent_msg = NS(
            id=9000 + len(self.sent_calls),
            embeds=[kwargs['embed']] if kwargs.get('embed') else [],
            delete_after=kwargs.get('delete_after'),
            kwargs=kwargs,
            delete=AsyncMock(),
            edit=AsyncMock(),
        )
        self.sent_calls.append(kwargs)
        return sent_msg


def make_interaction(user):
    return NS(
        user=user,
        response=NS(
            send_message=AsyncMock(),
            edit_message=AsyncMock(),
        ),
    )


class ClearChatTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.store = Store(':memory:', None)
        self.bot = NexusBot(self.store)
        await self.bot._async_setup_hook()
        with patch.object(self.bot.message_cleanup, 'start', return_value=False):
            await self.bot.setup_hook()
        self.bot._connection.user = NS(id=999, display_name='Nexus', display_avatar=None)
        self.bot.message_cleanup.batch_delay = 0.0
        self.bot.message_cleanup.single_delay = 0.0
        self.mod_cog: AutoModeration = self.bot.get_cog('AutoModeration')

    async def asyncTearDown(self):
        await self.bot.close()

    def _make_ctx(self, guild, channel, author, *, msg_id=888):
        msg = NS(
            id=msg_id,
            content='&clear_chat',
            author=author,
            channel=channel,
            guild=guild,
            webhook_id=None,
            attachments=[],
            _state=self.bot._connection,
        )
        return NS(
            bot=self.bot,
            guild=guild,
            channel=channel,
            author=author,
            message=msg,
            command=self.bot.get_command('clear_chat'),
            send=AsyncMock(side_effect=channel.send),
        )

    async def test_admin_only_permission_and_command_registration(self):
        self.assertIsNotNone(self.bot.get_command('clear_chat'))
        self.assertIn('&clear_chat', build_help_page(4, bot=self.bot).fields[1].value)

        now = datetime.now(timezone.utc)
        ch_ai = FakePurgeChannel(100, [make_msg(1, now - timedelta(minutes=5))])
        guild = NS(
            id=1,
            name='Guild1',
            owner_id=9999,
            me=NS(id=999),
            get_channel=lambda cid: ch_ai if cid == 100 else None,
        )
        cfg = self.store.settings(1)
        cfg['ai_channel'] = 100
        self.store.save(1, cfg)

        # Ordinary user & non-admin moderator -> rejected by @has_guild_permissions(administrator=True)
        ordinary = NS(
            id=10,
            bot=False,
            guild=guild,
            roles=[],
            guild_permissions=make_perms(administrator=False, manage_guild=False),
        )
        mod_non_admin = NS(
            id=11,
            bot=False,
            guild=guild,
            roles=[],
            guild_permissions=make_perms(administrator=False, manage_guild=True, manage_messages=True),
        )
        ch_ai.parent_id = None

        msg_ordinary = NS(
            id=501, content='&clear_chat', author=ordinary, channel=ch_ai,
            guild=guild, webhook_id=None, attachments=[], mentions=[], role_mentions=[],
            mention_everyone=False, _state=self.bot._connection,
        )
        msg_mod = NS(
            id=502, content='&clear_chat', author=mod_non_admin, channel=ch_ai,
            guild=guild, webhook_id=None, attachments=[], mentions=[], role_mentions=[],
            mention_everyone=False, _state=self.bot._connection,
        )

        async def fake_ctx_send(ctx_self, *args, **kwargs):
            return await ctx_self.channel.send(*args, **kwargs)

        with patch.object(commands.Context, 'send', new=fake_ctx_send):
            await self.bot.on_message(msg_ordinary)
            await asyncio.sleep(0)
            self.assertEqual(ch_ai.sent_calls[-1]['embed'].title, 'Permission Denied')

            await self.bot.on_message(msg_mod)
            await asyncio.sleep(0)
            self.assertEqual(ch_ai.sent_calls[-1]['embed'].title, 'Permission Denied')

        # Unchanged channel contents
        self.assertEqual(len(ch_ai.messages), 1)

    async def test_channel_restrictions_and_server_isolation(self):
        now = datetime.now(timezone.utc)
        ch_general = FakePurgeChannel(200, [make_msg(1, now - timedelta(minutes=2))], name='general')
        ch_music = FakePurgeChannel(300, [make_msg(2, now - timedelta(minutes=2))], name='music')
        ch_other_guild = FakePurgeChannel(400, [make_msg(3, now - timedelta(minutes=2))], name='ai-g2')

        admin = NS(id=1, bot=False, display_name='Admin', guild_permissions=make_perms(administrator=True))
        guild1 = NS(
            id=1,
            name='G1',
            me=NS(id=999),
            get_channel=lambda cid: {200: ch_general, 300: ch_music}.get(cid),
        )

        # 1. Neither AI nor Music channel configured
        ctx_no_cfg = self._make_ctx(guild1, ch_general, admin)
        await self.mod_cog.clear_chat.callback(self.mod_cog, ctx_no_cfg)
        self.assertIn('No Cleanup Channel Configured', ch_general.sent_calls[-1]['embed'].title)

        # 2. Music channel configured; invoking in #general must reject and preserve #general & #music
        cfg = self.store.settings(1)
        cfg['music_channel'] = 300
        self.store.save(1, cfg)
        await self.mod_cog.clear_chat.callback(self.mod_cog, ctx_no_cfg)
        self.assertIn('Restricted Channel', ch_general.sent_calls[-1]['embed'].title)
        self.assertIn('<#300>', ch_general.sent_calls[-1]['embed'].description)
        self.assertEqual(len(ch_general.messages), 1)
        self.assertEqual(len(ch_music.messages), 1)
        self.assertEqual(len(ch_other_guild.messages), 1)

        # 3. Missing bot permissions check
        ch_no_perm = FakePurgeChannel(
            301,
            [make_msg(5, now)],
            perms=make_perms(administrator=False, manage_messages=False, read_message_history=True),
        )
        cfg['ai_channel'] = 301
        self.store.save(1, cfg)
        guild1.get_channel = lambda cid: {200: ch_general, 300: ch_music, 301: ch_no_perm}.get(cid)
        await self.mod_cog.clear_chat.callback(self.mod_cog, self._make_ctx(guild1, ch_no_perm, admin))
        self.assertIn('Missing Bot Permissions', ch_no_perm.sent_calls[-1]['embed'].title)
        self.assertEqual(len(ch_no_perm.messages), 1)

        # Direct callback invocation by non-admin moderator must also deny
        non_admin_mod = NS(id=77, bot=False, guild_permissions=make_perms(administrator=False, manage_guild=True))
        await self.mod_cog.clear_chat.callback(self.mod_cog, self._make_ctx(guild1, ch_music, non_admin_mod))
        self.assertEqual(ch_music.sent_calls[-1]['embed'].title, 'Permission Denied')

    async def test_confirm_clears_all_types_preserves_pins_and_handles_14_day_and_rate_limit(self):
        now = datetime.now(timezone.utc)
        user_recent = make_msg(10, now - timedelta(minutes=5))
        bot_embed_recent = make_msg(11, now - timedelta(minutes=3), author_bot=True, embeds=[discord.Embed(title='NP')])
        pin_recent = make_msg(12, now - timedelta(minutes=10), pinned=True)
        day_5_msg = make_msg(13, now - timedelta(days=5))
        old_msg_1 = make_msg(14, now - timedelta(days=20))
        old_msg_2 = make_msg(15, now - timedelta(days=25))
        old_pin = make_msg(16, now - timedelta(days=30), pinned=True)
        cmd_msg = make_msg(888, now)

        ch_ai = FakePurgeChannel(
            100,
            [cmd_msg, user_recent, bot_embed_recent, pin_recent, day_5_msg, old_msg_1, old_msg_2, old_pin],
        )
        orig_old2_delete = old_msg_2.delete
        attempts = {'n': 0}

        async def _flaky_delete(*args, **kwargs):
            attempts['n'] += 1
            if attempts['n'] == 1:
                exc = discord.HTTPException(NS(status=429, reason='Too Many Requests'), 'rate limited')
                exc.status = 429
                exc.retry_after = 0.01
                raise exc
            return await orig_old2_delete(*args, **kwargs)

        old_msg_2.delete = AsyncMock(side_effect=_flaky_delete)

        admin = NS(id=1, bot=False, display_name='Admin', guild_permissions=make_perms(administrator=True))
        other_admin = NS(id=2, bot=False, display_name='OtherAdmin', guild_permissions=make_perms(administrator=True))
        guild = NS(id=1, name='G1', me=NS(id=999), get_channel=lambda cid: ch_ai if cid == 100 else None)

        cfg = self.store.settings(1)
        cfg['ai_channel'] = 100
        self.store.save(1, cfg)

        ctx = self._make_ctx(guild, ch_ai, admin, msg_id=888)

        orig_send = ch_ai.send
        captured = {}

        async def _intercept_send(*args, **kwargs):
            sent = await orig_send(*args, **kwargs)
            view = kwargs.get('view')
            if view is not None:
                captured['view'] = view
                captured['prompt_embed'] = kwargs['embed']

                async def _drive_buttons():
                    await asyncio.sleep(0)
                    # Other user (even another admin) is rejected by interaction_check
                    bad_inter = make_interaction(other_admin)
                    self.assertFalse(await view.interaction_check(bad_inter))
                    bad_inter.response.send_message.assert_awaited_once()
                    self.assertTrue(bad_inter.response.send_message.call_args.kwargs.get('ephemeral'))

                    # Initiating admin clicks Confirm
                    ok_inter = make_interaction(admin)
                    self.assertTrue(await view.interaction_check(ok_inter))
                    await view.confirm_button.callback(ok_inter)

                asyncio.create_task(_drive_buttons())
            return sent

        ctx.send = AsyncMock(side_effect=_intercept_send)

        await self.mod_cog.clear_chat.callback(self.mod_cog, ctx)

        # Prompt displayed exact expected counts (5 existing non-pinned + 2 pinned, excluding cmd_msg during preview)
        self.assertIn('5', captured['prompt_embed'].description)
        self.assertIn('2', captured['prompt_embed'].description)
        self.assertEqual(captured['view'].timeout, 30.0)
        self.assertEqual([c.label for c in captured['view'].children], ['Confirm', 'Cancel'])

        # Only pinned messages remain in the channel
        remaining_ids = {m.id for m in ch_ai.messages}
        self.assertEqual(remaining_ids, {pin_recent.id, old_pin.id})

        # <14d deleted in bulk batch, >14d deleted individually with 429 retry
        self.assertTrue(any(10 in b and 11 in b and 13 in b for b in ch_ai.deleted_batches))
        self.assertIn(14, ch_ai.deleted_single)
        self.assertIn(15, ch_ai.deleted_single)
        self.assertEqual(attempts['n'], 2)

        # Summary confirmation sent with delete_after=10.0 and preserving 1-hour config
        last_call = ch_ai.sent_calls[-1]
        self.assertEqual(last_call['embed'].title, '🧹 Channel Cleared')
        self.assertEqual(last_call['delete_after'], 10.0)
        self.assertEqual(self.store.settings(1)['ai_channel'], 100)

    async def test_cancel_and_timeout_preserve_all_messages(self):
        now = datetime.now(timezone.utc)
        m1 = make_msg(1, now - timedelta(minutes=2))
        m2 = make_msg(2, now - timedelta(minutes=20))
        ch_music = FakePurgeChannel(300, [m1, m2], name='music')
        admin = NS(id=1, bot=False, display_name='Admin', guild_permissions=make_perms(administrator=True))
        guild = NS(id=1, name='G1', me=NS(id=999), get_channel=lambda cid: ch_music if cid == 300 else None)

        cfg = self.store.settings(1)
        cfg['music_channel'] = 300
        self.store.save(1, cfg)

        # Cancel flow
        ctx_cancel = self._make_ctx(guild, ch_music, admin)
        orig_send = ch_music.send

        async def _send_cancel(*args, **kwargs):
            sent = await orig_send(*args, **kwargs)
            view = kwargs.get('view')
            if view is not None:
                async def _click_cancel():
                    await asyncio.sleep(0)
                    await view.cancel_button.callback(make_interaction(admin))
                asyncio.create_task(_click_cancel())
            return sent

        ctx_cancel.send = AsyncMock(side_effect=_send_cancel)
        await self.mod_cog.clear_chat.callback(self.mod_cog, ctx_cancel)
        self.assertEqual(len(ch_music.messages), 2)

        # Timeout flow (30s inactivity auto-cancel)
        ctx_timeout = self._make_ctx(guild, ch_music, admin)
        timeout_state = {}

        async def _send_timeout(*args, **kwargs):
            sent = await orig_send(*args, **kwargs)
            view = kwargs.get('view')
            if view is not None:
                timeout_state['prompt'] = sent
                timeout_state['view'] = view

                async def _expire():
                    await asyncio.sleep(0)
                    await view.on_timeout()
                    view.stop()

                asyncio.create_task(_expire())
            return sent

        ctx_timeout.send = AsyncMock(side_effect=_send_timeout)
        await self.mod_cog.clear_chat.callback(self.mod_cog, ctx_timeout)
        self.assertEqual(len(ch_music.messages), 2)
        edit_embed = timeout_state['prompt'].edit.call_args.kwargs['embed']
        self.assertIn('Clear Chat Cancelled', edit_embed.title)
        self.assertTrue(all(c.disabled for c in timeout_state['view'].children))

    async def test_partial_failure_handled_gracefully(self):
        now = datetime.now(timezone.utc)
        ok_old = make_msg(1, now - timedelta(days=18))
        bad_old = make_msg(2, now - timedelta(days=19))
        pin_msg = make_msg(3, now - timedelta(days=25), pinned=True)
        ch_ai = FakePurgeChannel(100, [ok_old, bad_old, pin_msg])

        err = discord.HTTPException(NS(status=500, reason='Server Error'), 'boom')
        err.status = 500
        bad_old.delete = AsyncMock(side_effect=err)

        admin = NS(id=1, bot=False, display_name='Admin', guild_permissions=make_perms(administrator=True))
        guild = NS(id=1, name='G1', owner_id=9999, me=NS(id=999), get_channel=lambda cid: ch_ai if cid == 100 else None)
        cfg = self.store.settings(1)
        cfg['ai_channel'] = 100
        self.store.save(1, cfg)

        ctx = self._make_ctx(guild, ch_ai, admin)
        orig_send = ch_ai.send

        async def _confirm_immediately(*args, **kwargs):
            sent = await orig_send(*args, **kwargs)
            view = kwargs.get('view')
            if view is not None:
                asyncio.create_task(view.confirm_button.callback(make_interaction(admin)))
            return sent

        ctx.send = AsyncMock(side_effect=_confirm_immediately)
        await self.mod_cog.clear_chat.callback(self.mod_cog, ctx)
        last_embed = ch_ai.sent_calls[-1]['embed']
        self.assertIn('Partial Cleanup Completed', last_embed.title)
        self.assertIn('1', last_embed.description)
        self.assertIn(pin_msg.id, {m.id for m in ch_ai.messages})

    async def test_existing_one_hour_cleanup_unaffected_after_clear_chat(self):
        now = datetime.now(timezone.utc)
        fresh = make_msg(1, now - timedelta(minutes=15))
        stale = make_msg(2, now - timedelta(minutes=75))
        ch_ai = FakePurgeChannel(100, [fresh, stale])
        guild = NS(id=1, name='G1', me=NS(id=999), get_channel=lambda cid: ch_ai if cid == 100 else None)
        cfg = self.store.settings(1)
        cfg['ai_channel'] = 100
        self.store.save(1, cfg)

        # 1-hour retention sweep via clean_channel still leaves fresh (<1h) and deletes stale (>1h)
        res = await self.bot.message_cleanup.clean_channel(guild, ch_ai, 'AI', cfg=cfg, now=now)
        self.assertEqual(res.deleted, 1)
        self.assertEqual([m.id for m in ch_ai.messages], [1])


if __name__ == '__main__':
    unittest.main()
