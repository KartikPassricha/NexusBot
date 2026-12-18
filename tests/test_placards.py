import asyncio
import datetime
import functools
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

import discord
from discord.ext import commands

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from cogs.ai_chat import AIChat
from cogs.games import Games
from cogs.general import General
from cogs.moderation import AutoModeration
from cogs.music import Music, VolumeAudioSource
import main as main_module
from services.ai import AIError
from services.embeds import (
    HELP_EMOJIS,
    NOW_PLAYING_EMOJIS,
    PAGINATION_EMOJIS,
    QUEUE_EMOJIS,
    ReactionMenuManager,
    build_help_page,
    split_text_for_embeds,
)
from services.playlists import Track
from services.store import Store


class NS(types.SimpleNamespace):
    pass


@functools.total_ordering
class Role:
    def __init__(self, role_id: int, position: int):
        self.id = role_id
        self.position = position

    def is_default(self):
        return self.position == 0

    def __eq__(self, other):
        return getattr(other, 'position', None) == self.position

    def __lt__(self, other):
        return self.position < getattr(other, 'position', 0)


class _DummyTyping:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class _DummyAudioSource(discord.AudioSource):
    def read(self):
        return b''

    def cleanup(self):
        pass


def make_guild(guild_id: int = 1, name: str = 'TestGuild', *, owner_id: int = 9000):
    members = {}
    guild = NS(
        id=guild_id,
        name=name,
        owner_id=owner_id,
        me=NS(
            id=999,
            guild_permissions=discord.Permissions(administrator=True),
            top_role=Role(999, 999),
        ),
        _members=members,
    )
    guild.get_member = lambda uid: members.get(uid)
    guild.get_channel = lambda _cid: None
    return guild


def make_member(
    member_id: int,
    guild,
    *,
    name: str = 'User',
    bot: bool = False,
    admin: bool = False,
    manage_guild: bool = False,
    manage_messages: bool = False,
    kick_members: bool = False,
    ban_members: bool = False,
    moderate_members: bool = False,
    top_pos: int = 1,
    vc=None,
):
    perms = discord.Permissions(
        administrator=admin,
        manage_guild=manage_guild,
        manage_messages=manage_messages,
        kick_members=kick_members,
        ban_members=ban_members,
        moderate_members=moderate_members,
    )
    role = Role(10 + top_pos, top_pos)
    member = NS(
        id=member_id,
        name=name,
        display_name=name,
        mention=f'<@{member_id}>',
        bot=bot,
        guild=guild,
        guild_permissions=perms,
        voice=NS(channel=vc) if vc is not None else None,
        roles=[Role(10, 0), role],
        top_role=role,
        send=mock.AsyncMock(),
        kick=mock.AsyncMock(),
        ban=mock.AsyncMock(),
        timeout=mock.AsyncMock(),
        timed_out_until=None,
    )
    guild._members[member_id] = member
    return member


def make_message(msg_id: int, channel, author, content: str = ''):
    msg = NS(
        id=msg_id,
        channel=channel,
        guild=channel.guild,
        author=author,
        content=content,
        embeds=[],
        reactions=[],
    )
    msg.edit = mock.AsyncMock()
    msg.delete = mock.AsyncMock()
    msg.add_reaction = mock.AsyncMock(side_effect=lambda emoji: msg.reactions.append(str(emoji)))
    msg.remove_reaction = mock.AsyncMock()
    msg.clear_reactions = mock.AsyncMock(side_effect=lambda: msg.reactions.clear())

    async def _edit(**kwargs):
        if 'embed' in kwargs and kwargs['embed'] is not None:
            msg.embeds = [kwargs['embed']]

    msg.edit.side_effect = _edit
    msg.reply = channel.send
    return msg


def make_text_channel(channel_id: int, guild, *, nsfw: bool = False):
    counter = {'id': 1000 + channel_id * 100}
    channel = NS(
        id=channel_id,
        guild=guild,
        name=f'ch-{channel_id}',
        mention=f'<#{channel_id}>',
        last_message_id=None,
        is_nsfw=lambda: nsfw,
        typing=lambda: _DummyTyping(),
    )
    sent_messages = []

    async def _send(*args, **kwargs):
        counter['id'] += 1
        m = make_message(counter['id'], channel, NS(id=999, bot=True, display_name='Nexus'))
        if kwargs.get('embed') is not None:
            m.embeds = [kwargs['embed']]
        m.positional_args = args
        channel.last_message_id = m.id
        sent_messages.append(m)
        return m

    channel.send = mock.AsyncMock(side_effect=_send)
    channel.sent_messages = sent_messages
    channel.permissions_for = lambda _member: discord.Permissions(
        view_channel=True,
        read_message_history=True,
        manage_messages=True,
        send_messages=True,
        embed_links=True,
        add_reactions=True,
    )
    return channel


def make_ctx(bot, guild, channel, author, *, prefix='&'):
    async def _ctx_send(*args, **kwargs):
        return await channel.send(*args, **kwargs)

    return NS(
        bot=bot,
        guild=guild,
        channel=channel,
        author=author,
        prefix=prefix,
        message=NS(id=8888),
        me=NS(
            id=bot.user.id,
            guild_permissions=discord.Permissions(administrator=True),
            top_role=Role(999, 999),
        ),
        send=mock.AsyncMock(side_effect=_ctx_send),
    )


def make_reaction_payload(message, member, emoji: str):
    return NS(
        message_id=message.id,
        guild_id=message.guild.id,
        channel_id=message.channel.id,
        user_id=member.id,
        emoji=emoji,
        member=member,
    )


class HelpMenuTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(os.path.join(self.tmp.name, 'nexus.db'))
        self.addCleanup(self.store.close)
        self.bot = NS(
            user=NS(id=999, display_name='Nexus', display_avatar=NS(url='https://example.com/bot.png')),
            store=self.store,
            latency=0.042,
            ai_enabled=True,
            get_guild=lambda gid: getattr(self, '_guilds', {}).get(gid),
            get_channel=lambda cid: getattr(self, '_channels', {}).get(cid),
        )
        self._guilds = {}
        self._channels = {}
        self.cog = General(self.bot)

    async def asyncTearDown(self):
        self.cog.help_menus.close_all()

    async def test_help_four_pages_navigation_and_controls(self):
        guild = make_guild(1)
        self._guilds[1] = guild
        owner = make_member(101, guild, name='Alice')
        other = make_member(102, guild, name='Bob')
        channel = make_text_channel(10, guild)
        ctx = make_ctx(self.bot, guild, channel, owner)

        await self.cog.help.callback(self.cog, ctx)
        self.assertEqual(len(channel.sent_messages), 1)
        msg = channel.sent_messages[0]
        self.assertEqual(msg.reactions, list(HELP_EMOJIS))
        self.assertIn('Page 1', msg.embeds[0].title)
        self.assertIn('Page 1/4', msg.embeds[0].footer.text)

        session = self.cog.help_menus.sessions[msg.id]
        self.assertEqual(session.timeout, 180.0)
        self.assertEqual(session.owner_id, owner.id)
        self.assertFalse(session.public)

        # Unauthorized user cannot control private help menu
        handled_other = await self.cog.help_menus.handle_raw_reaction_add(make_reaction_payload(msg, other, '➡️'))
        self.assertFalse(handled_other)
        self.assertIn('Page 1', msg.embeds[0].title)
        msg.remove_reaction.assert_awaited()

        # Navigate forward via Cog listener: 1 -> 2 -> 3 -> 4 -> stays on 4 without extra messages
        await self.cog.on_raw_reaction_add(make_reaction_payload(msg, owner, '➡️'))
        self.assertIn('Page 2', msg.embeds[0].title)
        await self.cog.on_raw_reaction_add(make_reaction_payload(msg, owner, '➡️'))
        self.assertIn('Page 3', msg.embeds[0].title)
        await self.cog.on_raw_reaction_add(make_reaction_payload(msg, owner, '➡️'))
        self.assertIn('Page 4', msg.embeds[0].title)
        await self.cog.on_raw_reaction_add(make_reaction_payload(msg, owner, '➡️'))
        self.assertIn('Page 4', msg.embeds[0].title)
        self.assertEqual(len(channel.sent_messages), 1)

        # Navigate backward and Home
        await self.cog.on_raw_reaction_add(make_reaction_payload(msg, owner, '⬅️'))
        self.assertIn('Page 3', msg.embeds[0].title)
        await self.cog.on_raw_reaction_add(make_reaction_payload(msg, owner, '🏠'))
        self.assertIn('Page 1', msg.embeds[0].title)

        # Close deletes or closes cleanly and stops future reactions
        await self.cog.on_raw_reaction_add(make_reaction_payload(msg, owner, '❌'))
        msg.delete.assert_awaited_once()
        self.assertNotIn(msg.id, self.cog.help_menus.sessions)
        handled_after_close = await self.cog.help_menus.handle_raw_reaction_add(make_reaction_payload(msg, owner, '➡️'))
        self.assertFalse(handled_after_close)

    async def test_public_help_timeout_and_deleted_message_cleanup(self):
        guild = make_guild(2)
        self._guilds[2] = guild
        owner = make_member(201, guild, name='Owner')
        other = make_member(202, guild, name='Visitor')
        channel = make_text_channel(20, guild)
        ctx = make_ctx(self.bot, guild, channel, owner)

        await self.cog.help.callback(self.cog, ctx, options='--public')
        msg = channel.sent_messages[0]
        self.assertTrue(self.cog.help_menus.sessions[msg.id].public)

        # Another user can navigate public help menu
        handled = await self.cog.help_menus.handle_raw_reaction_add(make_reaction_payload(msg, other, '➡️'))
        self.assertTrue(handled)
        self.assertIn('Page 2', msg.embeds[0].title)

        # Expire handles Forbidden clear_reactions gracefully and closes session
        msg.clear_reactions.side_effect = discord.Forbidden(NS(status=403, reason='Forbidden'), 'forbidden')
        await self.cog.help_menus.expire(msg.id)
        self.assertNotIn(msg.id, self.cog.help_menus.sessions)
        self.assertIn('expired', msg.embeds[0].footer.text.lower())

        # Raw message delete discards session immediately
        await self.cog.help.callback(self.cog, ctx)
        msg2 = channel.sent_messages[1]
        self.assertIn(msg2.id, self.cog.help_menus.sessions)
        await self.cog.on_raw_message_delete(NS(message_id=msg2.id))
        self.assertNotIn(msg2.id, self.cog.help_menus.sessions)

    async def test_help_commands_match_real_registered_commands(self):
        db_path = os.path.join(self.tmp.name, 'bot.db')
        temp_store = Store(db_path)
        self.addCleanup(temp_store.close)
        bot = main_module.NexusBot(store=temp_store)
        bot.message_cleanup.start = lambda: None
        await bot.setup_hook()
        try:
            all_pages_text = '\n'.join(
                (build_help_page(p, bot=bot).description or '')
                + '\n'
                + '\n'.join(f'{fld.name}\n{fld.value}' for fld in build_help_page(p, bot=bot).fields)
                for p in (1, 2, 3, 4)
            )
            registered_names = {cmd.name for cmd in bot.commands}
            for cmd_name in registered_names:
                self.assertIn(
                    cmd_name,
                    all_pages_text,
                    f'Registered command {cmd_name!r} missing from help pages',
                )
            for expected_sub in (
                'playlist create',
                'playlist save',
                'playlist load',
                'playlist add',
                'playlist remove',
                'playlist show',
                'playlist list',
                'playlist delete',
                'ai on',
                'ai off',
                'ai channel',
                'music channel',
                'music off',
                'automod on/off',
                'automod set',
                'automod log',
            ):
                self.assertIn(expected_sub, all_pages_text)
            self.assertIn('&ask', all_pages_text)
            self.assertIn('nowplaying', all_pages_text)
        finally:
            await bot.message_cleanup.stop()
            for cog in list(bot.cogs.values()):
                await cog.cog_unload()
            await bot.close()


class MusicPlacardTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(os.path.join(self.tmp.name, 'music.db'))
        self.addCleanup(self.store.close)
        self._guilds = {}
        self.bot = NS(
            user=NS(id=999, display_name='Nexus', display_avatar=NS(url='https://example.com/bot.png')),
            store=self.store,
            loop=asyncio.get_running_loop(),
            all_commands={},
            get_guild=lambda gid: self._guilds.get(gid),
        )
        self.cog = Music(self.bot)
        self.guild = make_guild(1, 'MusicGuild')
        self._guilds[1] = self.guild
        self.vc_channel = NS(id=501, name='Music VC', guild=self.guild)
        self.other_vc = NS(id=502, name='Other VC', guild=self.guild)
        self.text_channel = make_text_channel(700, self.guild)
        cfg = self.store.settings(1)
        cfg['music_channel'] = self.text_channel.id
        self.store.save(1, cfg)

        self.dj = make_member(11, self.guild, name='DJ', vc=self.vc_channel)
        self.outsider = make_member(12, self.guild, name='Outsider', vc=self.other_vc)
        self.no_vc_user = make_member(13, self.guild, name='IdleUser', vc=None)
        self.admin = make_member(14, self.guild, name='Admin', admin=True, vc=self.other_vc)

        self.voice = self._make_mock_voice(self.vc_channel)

    def _make_mock_voice(self, channel):
        state = {'connected': True, 'playing': True, 'paused': False}
        raw = _DummyAudioSource()
        src = VolumeAudioSource(raw, volume=0.5)
        voice = NS(channel=channel, source=src)
        voice.is_connected = lambda: state['connected']
        voice.is_playing = lambda: state['playing'] and not state['paused']
        voice.is_paused = lambda: state['paused']
        voice.play = mock.MagicMock()

        def _pause():
            state['paused'] = True

        def _resume():
            state['paused'] = False

        def _stop():
            state['playing'] = False
            state['paused'] = False

        async def _disconnect():
            state['connected'] = False
            state['playing'] = False
            state['paused'] = False

        voice.pause = mock.MagicMock(side_effect=_pause)
        voice.resume = mock.MagicMock(side_effect=_resume)
        voice.stop = mock.MagicMock(side_effect=_stop)
        voice.disconnect = mock.AsyncMock(side_effect=_disconnect)
        return voice

    async def asyncTearDown(self):
        await self.cog.cog_unload()

    async def test_now_playing_placard_all_reactions_and_security(self):
        ctx = make_ctx(self.bot, self.guild, self.text_channel, self.dj)
        player = self.cog._get_or_create_player(ctx)
        player.voice = self.voice
        player.volume = 0.5
        player.is_playing = True
        player.current = Track(
            title='Track One',
            query='track one',
            artist='Artist A',
            duration=185,
            source_url='https://example.com/1',
            thumbnail='https://example.com/thumb.png',
            requester='DJ',
            requester_id=self.dj.id,
        )
        player.queue = [
            Track(title=f'Upcoming {i}', query=f'u{i}', duration=60 + i, requester='DJ')
            for i in range(1, 5)
        ]

        msg = await player._publish_now_playing(player.current, force_new=True)
        self.assertIsNotNone(msg)
        self.assertEqual(msg.reactions, list(NOW_PLAYING_EMOJIS))
        self.assertIn('Track One', msg.embeds[0].description)
        self.assertIn('50%', str([f.value for f in msg.embeds[0].fields]))

        # Bot reaction ignored
        bot_member = make_member(999, self.guild, name='Nexus', bot=True, vc=self.vc_channel)
        self.assertFalse(await self.cog.music_menus.handle_raw_reaction_add(make_reaction_payload(msg, bot_member, '⏭️')))

        # User not in voice or in different voice channel rejected
        self.assertFalse(await self.cog.music_menus.handle_raw_reaction_add(make_reaction_payload(msg, self.no_vc_user, '⏯️')))
        self.assertFalse(await self.cog.music_menus.handle_raw_reaction_add(make_reaction_payload(msg, self.outsider, '⏯️')))

        # Wrong guild rejected
        foreign_guild = make_guild(99)
        foreign_member = make_member(11, foreign_guild, name='Foreign')
        bad_payload = NS(
            message_id=msg.id,
            guild_id=99,
            channel_id=self.text_channel.id,
            user_id=11,
            emoji='⏯️',
            member=foreign_member,
        )
        self.assertFalse(await self.cog.music_menus.handle_raw_reaction_add(bad_payload))

        # Pause & Resume via ⏯️
        self.assertTrue(await self.cog.music_menus.handle_raw_reaction_add(make_reaction_payload(msg, self.dj, '⏯️')))
        self.voice.pause.assert_called_once()
        self.assertIn('Paused', msg.embeds[0].title)
        self.assertTrue(await self.cog.music_menus.handle_raw_reaction_add(make_reaction_payload(msg, self.dj, '⏯️')))
        self.voice.resume.assert_called_once()
        self.assertIn('Now Playing', msg.embeds[0].title)
        self.assertNotIn('Paused', msg.embeds[0].title)

        # Loop cycle: off -> song -> queue -> off
        for expected in ('song', 'queue', 'off'):
            await self.cog.on_raw_reaction_add(make_reaction_payload(msg, self.dj, '🔁'))
            self.assertEqual(player.loop_mode, expected)
            self.assertTrue(any(f.name == 'Loop' and expected in f.value for f in msg.embeds[0].fields))

        # Volume down/up & clamped within 1..100
        await self.cog.on_raw_reaction_add(make_reaction_payload(msg, self.dj, '🔉'))
        self.assertAlmostEqual(player.volume, 0.4)
        self.assertAlmostEqual(self.voice.source.volume, 0.4)
        await self.cog.on_raw_reaction_add(make_reaction_payload(msg, self.dj, '🔊'))
        self.assertAlmostEqual(player.volume, 0.5)
        player.volume = 0.95
        await self.cog.on_raw_reaction_add(make_reaction_payload(msg, self.dj, '🔊'))
        self.assertEqual(player.volume, 1.0)
        player.volume = 0.05
        await self.cog.on_raw_reaction_add(make_reaction_payload(msg, self.dj, '🔉'))
        self.assertEqual(player.volume, 0.01)

        # Shuffle queue 🔀
        before_titles = [t.title for t in player.queue]
        await self.cog.on_raw_reaction_add(make_reaction_payload(msg, self.dj, '🔀'))
        self.assertCountEqual([t.title for t in player.queue], before_titles)
        self.assertIn('shuffled', msg.embeds[0].footer.text.lower())

        # Show queue 📜 opens paginated queue placard
        await self.cog.on_raw_reaction_add(make_reaction_payload(msg, self.dj, '📜'))
        q_msg = self.text_channel.sent_messages[-1]
        self.assertIn('Music Queue', q_msg.embeds[0].title)
        self.assertEqual(q_msg.reactions, list(QUEUE_EMOJIS))

        # Admin override allows skipping from another VC via ⏭️
        await self.cog.on_raw_reaction_add(make_reaction_payload(msg, self.admin, '⏭️'))
        self.assertTrue(player._skipping)
        self.voice.stop.assert_called()

        # ❌ closes controls without stopping playback
        await self.cog.on_raw_reaction_add(make_reaction_payload(msg, self.dj, '❌'))
        self.assertNotIn(msg.id, self.cog.music_menus.sessions)

        # Republish NP and test ⏹️ stops playback & closes NP
        player.is_playing = True
        msg2 = await player._publish_now_playing(player.current, force_new=True)
        await self.cog.on_raw_reaction_add(make_reaction_payload(msg2, self.dj, '⏹️'))
        self.assertNotIn(self.guild.id, self.cog.client.voice_players)
        self.voice.disconnect.assert_awaited()
        self.assertNotIn(msg2.id, self.cog.music_menus.sessions)

    async def test_queue_and_playlist_pagination(self):
        ctx = make_ctx(self.bot, self.guild, self.text_channel, self.dj)
        player = self.cog._get_or_create_player(ctx)
        player.voice = self.voice
        player.is_playing = True
        player.current = Track(title='Current', query='cur', duration=100, requester='DJ')
        player.queue = [
            Track(title=f'Track {i:02d}', query=f't{i}', duration=60 + i, requester='DJ')
            for i in range(1, 16)
        ]

        await self.cog.queue.callback(self.cog, ctx)
        q_msg = self.text_channel.sent_messages[-1]
        self.assertIn('Page 1/2', q_msg.embeds[0].footer.text)
        self.assertIn('Track 01', q_msg.embeds[0].description)
        self.assertNotIn('Track 15', q_msg.embeds[0].description)

        await self.cog.on_raw_reaction_add(make_reaction_payload(q_msg, self.dj, '➡️'))
        self.assertIn('Page 2/2', q_msg.embeds[0].footer.text)
        self.assertIn('Track 15', q_msg.embeds[0].description)

        await self.cog.on_raw_reaction_add(make_reaction_payload(q_msg, self.dj, '⬅️'))
        self.assertIn('Page 1/2', q_msg.embeds[0].footer.text)

        await self.cog.on_raw_reaction_add(make_reaction_payload(q_msg, self.dj, '❌'))
        self.assertNotIn(q_msg.id, self.cog.music_menus.sessions)

        # Playlist pagination (show with 12 tracks, list with 12 playlists)
        pstore = self.cog._get_playlist_store()
        pstore.create(self.guild.id, 'BigMix', self.dj.id)
        for i in range(1, 13):
            pstore.add_track(
                self.guild.id,
                'BigMix',
                self.dj.id,
                Track(title=f'PL Track {i:02d}', query=f'plt{i}', duration=90),
            )
            pstore.create(self.guild.id, f'Mix{i:02d}', self.dj.id)

        # Separate server must not see guild 1 playlists
        other_guild = make_guild(2, 'OtherGuild')
        self.assertEqual(pstore.list_guild(other_guild.id), [])

        await self.cog.playlist_show.callback(self.cog, ctx, name='BigMix')
        ps_msg = self.text_channel.sent_messages[-1]
        self.assertEqual(ps_msg.reactions, list(PAGINATION_EMOJIS))
        self.assertIn('Page 1/2', ps_msg.embeds[0].footer.text)
        await self.cog.on_raw_reaction_add(make_reaction_payload(ps_msg, self.dj, '➡️'))
        self.assertIn('Page 2/2', ps_msg.embeds[0].footer.text)
        self.assertIn('PL Track 12', ps_msg.embeds[0].description)
        await self.cog.on_raw_reaction_add(make_reaction_payload(ps_msg, self.dj, '❌'))

        await self.cog.playlist_list.callback(self.cog, ctx)
        pl_msg = self.text_channel.sent_messages[-1]
        self.assertEqual(pl_msg.reactions, list(PAGINATION_EMOJIS))
        self.assertIn('Page 1/2', pl_msg.embeds[0].footer.text)
        await self.cog.on_raw_reaction_add(make_reaction_payload(pl_msg, self.dj, '➡️'))
        self.assertIn('Page 2/2', pl_msg.embeds[0].footer.text)


class AIModerationGameErrorPlacardTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(os.path.join(self.tmp.name, 'other.db'))
        self.addCleanup(self.store.close)
        self.bot = NS(
            user=NS(id=999, display_name='Nexus', display_avatar=NS(url='https://example.com/bot.png')),
            store=self.store,
            latency=0.025,
            ai_enabled=True,
        )

    async def test_ai_long_response_split_across_placards_without_truncation(self):
        ai_cog = AIChat(self.bot)
        try:
            guild = make_guild(1)
            user = make_member(51, guild, name='Sam', manage_messages=True)
            channel = make_text_channel(77, guild)
            ctx = make_ctx(self.bot, guild, channel, user)
            cfg = self.store.settings(1)
            cfg['ai_enabled'] = True
            self.store.save(1, cfg)

            long_text = ('Alpha paragraph sentence. ' * 220).strip()  # > 5000 chars
            self.assertGreater(len(long_text), 4096)

            await ai_cog.send_ai_response(channel, user, long_text)
            self.assertGreaterEqual(len(channel.sent_messages), 2)
            combined = ' '.join(m.embeds[0].description for m in channel.sent_messages)
            for m in channel.sent_messages:
                self.assertLessEqual(len(m.embeds[0].description), 4096)
                self.assertIn('Nexus', m.embeds[0].footer.text)
                self.assertIsNotNone(m.embeds[0].timestamp)
            self.assertEqual(
                ' '.join(combined.split()),
                ' '.join(long_text.split()),
            )
            self.assertGreaterEqual(len(split_text_for_embeds(long_text)), 2)

            # Config / status / clear placards + Provider error uses warning placard
            with mock.patch.object(type(ai_cog.provider), 'configured', new_callable=mock.PropertyMock, return_value=True), \
                 mock.patch.object(ai_cog.provider, 'complete', new=mock.AsyncMock(side_effect=AIError('Try again later'))):
                await ai_cog.chatclear.callback(ai_cog, ctx)
                await ai_cog.ai.callback(ai_cog, ctx)
                await ai_cog.ai.get_command('off').callback(ai_cog, ctx)
                await ai_cog.ai.get_command('on').callback(ai_cog, ctx)
                self.assertTrue(all(m.embeds for m in channel.sent_messages[-4:]))

                err_msg = make_message(701, ctx.channel, ctx.author, content='&chat hi')
                await ai_cog.respond(err_msg, 'hi')
            self.assertIn('AI Chat Error', channel.sent_messages[-1].embeds[0].title)
        finally:
            await ai_cog.cog_unload()

    async def test_moderation_placards_no_content_leak_and_actions(self):
        mod_cog = AutoModeration(self.bot)
        try:
            guild = make_guild(1, 'ModGuild')
            actor = make_member(
                1,
                guild,
                name='Moderator',
                kick_members=True,
                ban_members=True,
                moderate_members=True,
                manage_guild=True,
                top_pos=10,
            )
            target = make_member(2, guild, name='Troublemaker', top_pos=1)
            log_ch = make_text_channel(88, guild)
            work_ch = make_text_channel(89, guild)
            ctx = make_ctx(self.bot, guild, work_ch, actor)

            cfg = self.store.settings(guild.id)
            cfg['log_channel'] = log_ch.id
            self.store.save(guild.id, cfg)
            guild.get_channel = lambda cid: log_ch if cid == log_ch.id else None

            # AutoMod DM notice & audit log use placards and omit raw offending message body
            secret_bad_text = 'secret badword phrase 12345'
            delivered = await mod_cog.send_notice(target, guild, 'Warned', 'Banned word detected')
            self.assertTrue(delivered)
            self.assertTrue(target.send.call_args.kwargs['embed'].title)
            await mod_cog.notice_log(guild, target.id, 'Warned', delivered, success=True)
            self.assertTrue(log_ch.sent_messages[-1].embeds)
            log_embed = log_ch.sent_messages[-1].embeds[0]
            serialized = (log_embed.description or '') + ''.join(f'{f.name}{f.value}' for f in log_embed.fields)
            self.assertNotIn(secret_bad_text, serialized)

            # Kick, warnings, clearwarnings, unmute placards
            await mod_cog.kick.callback(mod_cog, ctx, member=target, reason='spamming')
            self.assertIn('Kicked', work_ch.sent_messages[-1].embeds[0].title)
            target.kick.assert_awaited_once()

            self.store.strike(guild.id, target.id, 1, 100.0, 24)
            await mod_cog.warnings.callback(mod_cog, ctx, member=target)
            self.assertIn('User Moderation History', work_ch.sent_messages[-1].embeds[0].title)
            await mod_cog.clearwarnings.callback(mod_cog, ctx, member=target)
            self.assertIn('Cleared', work_ch.sent_messages[-1].embeds[0].title)

            target.timed_out_until = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=5)
            await mod_cog.unmute.callback(mod_cog, ctx, member=target)
            self.assertIn('Timeout Removed', work_ch.sent_messages[-1].embeds[0].title)
        finally:
            cog_unload = getattr(mod_cog, 'cog_unload', None)
            if cog_unload:
                await cog_unload()

    async def test_games_general_and_command_error_placards(self):
        guild = make_guild(1, 'FunGuild')
        user = make_member(31, guild, name='Player')
        channel = make_text_channel(55, guild, nsfw=False)
        ctx = make_ctx(self.bot, guild, channel, user)

        games_cog = Games(self.bot)
        general_cog = General(self.bot)
        try:
            await games_cog.truth.callback(games_cog, ctx, difficulty='funny')
            self.assertIn('TRUTH (FUNNY)', channel.sent_messages[-1].embeds[0].title)
            await games_cog.dare.callback(games_cog, ctx, difficulty='easy')
            self.assertIn('DARE (EASY)', channel.sent_messages[-1].embeds[0].title)

            # NSFW blocked in non-NSFW channel
            await games_cog.truth.callback(games_cog, ctx, difficulty='nsfw')
            self.assertIn('NSFW Channel Required', channel.sent_messages[-1].embeds[0].title)

            # General placards
            await general_cog.ping.callback(general_cog, ctx)
            self.assertIn('Pong', channel.sent_messages[-1].embeds[0].title)
            await general_cog.status.callback(general_cog, ctx)
            self.assertIn('Status', channel.sent_messages[-1].embeds[0].title)
            await general_cog.time.callback(general_cog, ctx)
            self.assertIn('Time', channel.sent_messages[-1].embeds[0].title)
            await general_cog.owner.callback(general_cog, ctx)
            self.assertIn('About Nexus', channel.sent_messages[-1].embeds[0].title)
            await general_cog.suggest.callback(general_cog, ctx)
            self.assertIn('Suggestions', channel.sent_messages[-1].embeds[0].title)

            # NexusBot.on_command_error placards
            bot = main_module.NexusBot(store=self.store)
            try:
                ctx.command = NS(name='kick', qualified_name='kick', signature='<member> [reason]')
                await bot.on_command_error(ctx, commands.MissingPermissions(['kick_members']))
                self.assertIn('Permission Denied', channel.sent_messages[-1].embeds[0].title)
                await bot.on_command_error(ctx, commands.MissingRequiredArgument(NS(name='member', displayed_name='member')))
                self.assertIn('Invalid Command Arguments', channel.sent_messages[-1].embeds[0].title)
            finally:
                await bot.message_cleanup.stop()
                await bot.close()
        finally:
            await general_cog.cog_unload()

    async def test_reaction_menu_manager_bounds(self):
        guild = make_guild(1)
        ch = make_text_channel(10, guild)
        mgr = ReactionMenuManager(self.bot, capacity=2)
        m1 = make_message(1, ch, NS(id=1))
        m2 = make_message(2, ch, NS(id=1))
        m3 = make_message(3, ch, NS(id=1))
        mgr.register(m1, guild_id=1, channel_id=10, emojis=('❌',), handler=mock.AsyncMock())
        mgr.register(m2, guild_id=1, channel_id=10, emojis=('❌',), handler=mock.AsyncMock())
        mgr.register(m3, guild_id=1, channel_id=10, emojis=('❌',), handler=mock.AsyncMock())
        self.assertEqual(list(mgr.sessions.keys()), [2, 3])
        mgr.close_all()


if __name__ == '__main__':
    unittest.main()
