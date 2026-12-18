import asyncio
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import discord
from discord.ext import commands

from main import NexusBot
from services.music_parser import parse_prefix_free_command
from services.playlists import (
    PlaylistExistsError,
    PlaylistNotFoundError,
    PlaylistPermissionError,
    PlaylistStore,
    PlaylistValidationError,
    Track,
)
from services.store import Store


def make_perms(*, manage_guild=False, administrator=False, view_channel=True,
               send_messages=True, embed_links=True, connect=True, speak=True,
               move_members=False):
    return NS(
        manage_guild=manage_guild,
        administrator=administrator,
        view_channel=view_channel,
        send_messages=send_messages,
        embed_links=embed_links,
        connect=connect,
        speak=speak,
        move_members=move_members,
        manage_messages=False,
    )


def make_audio_source():
    src = MagicMock(spec=discord.AudioSource)
    src.is_opus.return_value = False
    src.read.return_value = b'\x00' * 3840
    return src


def make_voice_client(channel, *, playing=False, paused=False, connected=True):
    vc = MagicMock()
    vc.channel = channel
    vc.source = None
    vc.is_connected.return_value = connected
    vc.is_playing.return_value = playing
    vc.is_paused.return_value = paused
    vc.play = MagicMock()
    vc.stop = MagicMock()
    vc.pause = MagicMock()
    vc.resume = MagicMock()
    vc.disconnect = AsyncMock()
    vc.move_to = AsyncMock()
    return vc


def make_voice_channel(vc_id=500, name='Music VC', *, perms=None, user_limit=0, members=None):
    ch = NS(id=vc_id, name=name, user_limit=user_limit, members=members or [])
    ch.permissions_for = MagicMock(return_value=perms or make_perms())
    ch.connect = AsyncMock(return_value=make_voice_client(ch))
    return ch


def make_text_channel(ch_id=100, name='music'):
    ch = NS(
        id=ch_id,
        name=name,
        mention=f'<#{ch_id}>',
        parent_id=None,
        last_message_id=None,
        send=AsyncMock(return_value=NS(id=999, edit=AsyncMock())),
        permissions_for=MagicMock(return_value=make_perms()),
    )
    return ch


def make_ctx(bot, *, guild_id=1, channel=None, author_id=10, admin=False, voice_channel=None, voice_client=None):
    channel = channel or make_text_channel()
    author = NS(
        id=author_id,
        name=f'user{author_id}',
        display_name=f'User{author_id}',
        mention=f'<@{author_id}>',
        bot=False,
        roles=[],
        guild_permissions=make_perms(manage_guild=admin, administrator=admin),
        voice=NS(channel=voice_channel) if voice_channel is not None else None,
    )
    me = NS(id=42, guild_permissions=make_perms(administrator=True))
    channels = {channel.id: channel}
    guild = NS(
        id=guild_id,
        owner_id=9999,
        me=me,
        voice_client=voice_client,
        get_channel=lambda cid: channels.get(cid),
    )
    message = NS(
        id=777,
        content='',
        author=author,
        channel=channel,
        guild=guild,
        webhook_id=None,
        attachments=[],
        _state=getattr(bot, '_connection', None),
    )
    return NS(
        bot=bot,
        guild=guild,
        channel=channel,
        author=author,
        message=message,
        voice_client=voice_client,
        command=NS(name='play', root_parent=None),
        send=channel.send,
        invoke=AsyncMock(),
    )


class MusicParserTests(unittest.TestCase):
    def test_valid_prefix_free_commands(self):
        cases = {
            'play shape of you': 'play shape of you',
            'Play Never Gonna Give You Up': 'play Never Gonna Give You Up',
            'play': 'play',
            'skip': 'skip',
            'SKIP': 'skip',
            'pause': 'pause',
            'resume': 'resume',
            'stop': 'stop',
            'queue': 'queue',
            'nowplaying': 'nowplaying',
            'np': 'np',
            'clear': 'clear',
            'shuffle': 'shuffle',
            'remove 2': 'remove 2',
            'volume 50': 'volume 50',
            'volume': 'volume',
            'loop': 'loop',
            'loop SONG': 'loop song',
            'loop queue': 'loop queue',
            'loop off': 'loop off',
            'playlist': 'playlist',
            'playlist create Road Trip': 'playlist create Road Trip',
            'playlist save chill': 'playlist save chill',
            'playlist load chill': 'playlist load chill',
            'playlist add chill faded': 'playlist add chill faded',
            'playlist remove chill 2': 'playlist remove chill 2',
            'playlist show chill': 'playlist show chill',
            'playlist list': 'playlist list',
            'playlist delete chill': 'playlist delete chill',
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(parse_prefix_free_command(raw), expected)

    def test_ordinary_conversation_ignored(self):
        ignored = [
            '',
            '   ',
            'I love listening to music',
            'skip this part of the movie',
            'stop talking please',
            'pause for a second bro',
            'queue is getting super long',
            'clear the chat someone',
            'shuffle your deck',
            'remove the last message please',
            'volume is way too high here',
            'loop around the corner',
            'playlist recommendations for gym?',
            'playing valorant later',
            '&play faded',
            '<@42> play faded',
            'hello everyone!',
        ]
        for raw in ignored:
            with self.subTest(raw=raw):
                self.assertIsNone(parse_prefix_free_command(raw))


class PlaylistStoreTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(':memory:', None)
        self.playlists = PlaylistStore(self.store.db)

    def tearDown(self):
        self.store.close()

    def test_crud_and_guild_isolation(self):
        meta = self.playlists.create(1, 'Chill Vibes', owner_id=10)
        self.assertEqual(meta['name'], 'Chill Vibes')

        with self.assertRaises(PlaylistExistsError):
            self.playlists.create(1, 'chill vibes', owner_id=11)

        meta_other = self.playlists.create(2, 'Chill Vibes', owner_id=11)
        self.assertEqual(meta_other['guild'], 2)
        self.assertEqual(len(self.playlists.list_guild(1)), 1)
        self.assertEqual(len(self.playlists.list_guild(2)), 1)

        t1 = Track(
            title='Faded',
            query='faded',
            source_url='https://youtube.com/watch?v=1',
            artist='Alan Walker',
            duration=212,
            thumbnail='https://img/1.jpg',
            stream_url='https://googlevideo.invalid/temp-token',
        )
        t2 = Track(
            title='Spectre',
            query='spectre',
            source_url='https://youtube.com/watch?v=2',
            duration=195,
        )
        self.playlists.add_track(1, 'Chill Vibes', 10, t1)
        self.playlists.add_track(1, 'Chill Vibes', 10, t2)

        loaded = self.playlists.get(1, 'chill vibes')
        self.assertEqual(len(loaded['tracks']), 2)
        self.assertEqual(loaded['tracks'][0].title, 'Faded')
        self.assertEqual(loaded['tracks'][0].source_url, 'https://youtube.com/watch?v=1')
        self.assertIsNone(loaded['tracks'][0].stream_url)

        with self.assertRaises(PlaylistValidationError):
            self.playlists.remove_track(1, 'Chill Vibes', 10, 5)

        _, removed = self.playlists.remove_track(1, 'Chill Vibes', 10, 1)
        self.assertEqual(removed.title, 'Faded')
        self.assertEqual(len(self.playlists.get(1, 'Chill Vibes')['tracks']), 1)

    def test_permissions_save_and_delete(self):
        t1 = Track(title='Song A', query='song a', source_url='https://yt/a', duration=120)
        t2 = Track(title='Song B', query='song b', source_url='https://yt/b', duration=180)
        _, status = self.playlists.save_queue(1, 'Party', 10, [t1])
        self.assertEqual(status, 'created')

        with self.assertRaises(PlaylistExistsError):
            self.playlists.save_queue(1, 'Party', 10, [t2], replace=False)

        with self.assertRaises(PlaylistPermissionError):
            self.playlists.save_queue(1, 'Party', 99, [t2], replace=True, is_admin=False)

        _, status = self.playlists.save_queue(1, 'Party', 99, [t2], replace=True, is_admin=True)
        self.assertEqual(status, 'replaced')
        self.assertEqual([t.title for t in self.playlists.get(1, 'Party')['tracks']], ['Song B'])

        with self.assertRaises(PlaylistPermissionError):
            self.playlists.delete(1, 'Party', 55, is_admin=False)

        self.playlists.delete(1, 'Party', 10)
        with self.assertRaises(PlaylistNotFoundError):
            self.playlists.get(1, 'Party')


class MusicChannelRoutingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.store = Store(':memory:', None)
        self.bot = NexusBot(self.store)
        await self.bot._async_setup_hook()
        await self.bot.setup_hook()
        self.bot._connection.user = NS(id=42)
        self.music_cog = self.bot.get_cog('Music')
        self.music_ext = self.bot.extensions['cogs.music']

    async def asyncTearDown(self):
        await self.bot.close()

    async def test_unconfigured_and_wrong_channel_rejection(self):
        ch_music = make_text_channel(100, 'music')
        ch_general = make_text_channel(200, 'general')
        ctx_general = make_ctx(self.bot, guild_id=1, channel=ch_general, admin=False)

        ctx_general.command = self.bot.get_command('play')
        with self.assertRaises(commands.CheckFailure) as cm:
            await self.music_cog.cog_check(ctx_general)
        self.assertIn('&music channel', str(cm.exception))

        admin_ctx = make_ctx(self.bot, guild_id=1, channel=ch_general, admin=True)
        admin_ctx.command = self.bot.get_command('music').get_command('channel')
        self.assertTrue(await self.music_cog.cog_check(admin_ctx))
        await self.music_cog.music_channel(admin_ctx, channel=ch_music)
        self.assertEqual(self.store.settings(1)['music_channel'], 100)

        ctx_general.guild = NS(
            id=1,
            get_channel=lambda cid: ch_music if cid == 100 else ch_general,
        )
        with self.assertRaises(commands.CheckFailure) as cm:
            await self.music_cog.cog_check(ctx_general)
        self.assertIn('<#100>', str(cm.exception))

        ctx_deleted = make_ctx(self.bot, guild_id=1, channel=ch_general)
        ctx_deleted.guild = NS(id=1, get_channel=lambda cid: None)
        ctx_deleted.command = self.bot.get_command('play')
        with self.assertRaises(commands.CheckFailure) as cm:
            await self.music_cog.cog_check(ctx_deleted)
        self.assertIn('no longer exists', str(cm.exception))

    async def test_prefix_free_routing_and_ai_isolation(self):
        ch_music = make_text_channel(100, 'music')
        ch_other = make_text_channel(200, 'general')
        cfg = self.store.settings(1)
        cfg['music_channel'] = 100
        self.store.save(1, cfg)

        vc_chan = make_voice_channel(500, 'Music VC')
        author = NS(
            id=10,
            name='user10',
            display_name='User10',
            mention='<@10>',
            bot=False,
            roles=[],
            guild_permissions=make_perms(),
            voice=NS(channel=vc_chan),
        )
        guild = NS(
            id=1,
            owner_id=9999,
            me=NS(id=42, guild_permissions=make_perms(administrator=True)),
            voice_client=None,
            get_channel=lambda cid: ch_music if cid == 100 else ch_other,
        )

        msg_other = NS(
            id=1, content='play faded', author=author, channel=ch_other,
            guild=guild, webhook_id=None, attachments=[], _state=self.bot._connection,
        )
        self.assertFalse(await self.music_cog.handle_music_message(msg_other))

        msg_chat = NS(
            id=2, content='I love listening to music', author=author, channel=ch_music,
            guild=guild, webhook_id=None, attachments=[], _state=self.bot._connection,
        )
        self.assertFalse(await self.music_cog.handle_music_message(msg_chat))

        # Full end-to-end on_message execution without mocking bot.invoke
        fake_info = {
            'title': 'Faded',
            'uploader': 'Alan Walker',
            'webpage_url': 'https://youtube.com/watch?v=faded',
            'duration': 212,
            'thumbnail': 'https://img/faded.jpg',
            'url': 'https://stream.invalid/faded',
        }
        msg_cmd = NS(
            id=3, content='play faded', author=author, channel=ch_music,
            guild=guild, webhook_id=None, attachments=[], _state=self.bot._connection,
        )
        async def fake_ctx_send(ctx_self, *args, **kwargs):
            return await ctx_self.channel.send(*args, **kwargs)

        with patch.object(self.music_ext, 'extract_track_info', return_value=fake_info), \
                patch('discord.FFmpegPCMAudio', side_effect=lambda *a, **kw: make_audio_source()), \
                patch.object(commands.Context, 'send', new=fake_ctx_send), \
                patch.object(self.bot.get_cog('AIChat'), 'handle_mention', new=AsyncMock()) as mock_ai, \
                patch.object(self.bot.get_cog('AutoModeration'), 'screen', new=AsyncMock(return_value=False)):
            await self.bot.on_message(msg_cmd)
            mock_ai.assert_not_awaited()
            player = self.bot.voice_players[1]
            self.assertEqual(player.current.title, 'Faded')

            # End-to-end prefix-free playlist create & invalid command error handling
            msg_pl = NS(
                id=4, content='playlist create Road Trip', author=author, channel=ch_music,
                guild=guild, webhook_id=None, attachments=[], _state=self.bot._connection,
            )
            await self.bot.on_message(msg_pl)
            self.assertEqual(self.music_cog.playlist_store.get(1, 'Road Trip')['name'], 'Road Trip')

            msg_bad_remove = NS(
                id=5, content='remove abc', author=author, channel=ch_music,
                guild=guild, webhook_id=None, attachments=[], _state=self.bot._connection,
            )
            await self.bot.on_message(msg_bad_remove)
            await asyncio.sleep(0)
            last_sent = ch_music.send.call_args.args[0]
            self.assertIn('remove', last_sent)

        # Non-music commands (e.g. &ping) remain unaffected in other channels
        msg_ping = NS(
            id=6, content='&ping', author=author, channel=ch_other,
            guild=guild, webhook_id=None, attachments=[], _state=self.bot._connection,
        )
        with patch.object(self.bot, 'invoke', new=AsyncMock()) as mock_invoke, \
                patch.object(self.bot.get_cog('AutoModeration'), 'screen', new=AsyncMock(return_value=False)):
            await self.bot.on_message(msg_ping)
            mock_invoke.assert_awaited_once()
            self.assertEqual(mock_invoke.call_args.args[0].command.name, 'ping')


class MusicPlayerAndControlsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.store = Store(':memory:', None)
        cfg = self.store.settings(1)
        cfg['music_channel'] = 100
        self.store.save(1, cfg)
        self.bot = NexusBot(self.store)
        await self.bot._async_setup_hook()
        await self.bot.setup_hook()
        self.bot._connection.user = NS(id=42)
        self.cog = self.bot.get_cog('Music')
        self.music_ext = self.bot.extensions['cogs.music']

    async def asyncTearDown(self):
        await self.bot.close()

    def _fake_info(self, title='Test Song', url='https://youtube.com/watch?v=abc', duration=180):
        return {
            'title': title,
            'uploader': 'Test Artist',
            'webpage_url': url,
            'duration': duration,
            'thumbnail': 'https://img/thumb.jpg',
            'url': 'https://stream.invalid/audio',
        }

    async def test_play_queue_controls_loop_volume_and_stop(self):
        ch = make_text_channel(100, 'music')
        vc_chan = make_voice_channel(500, 'Music VC')
        ctx = make_ctx(self.bot, guild_id=1, channel=ch, author_id=10, voice_channel=vc_chan)

        fake_infos = [
            self._fake_info('Song One', 'https://yt/1', 120),
            self._fake_info('Song Two', 'https://yt/2', 150),
            self._fake_info('Song Three', 'https://yt/3', 200),
        ]

        with patch.object(self.music_ext, 'extract_track_info', side_effect=fake_infos), \
                patch('discord.FFmpegPCMAudio', side_effect=lambda *a, **kw: make_audio_source()):
            await self.cog.play(ctx, query='song one')
            player = self.bot.voice_players[1]
            ctx.guild.voice_client = player.voice
            ctx.voice_client = player.voice
            player.voice.is_playing.return_value = True

            await self.cog.play(ctx, query='song two')
            await self.cog.play(ctx, query='song three')

            self.assertEqual(player.current.title, 'Song One')
            self.assertEqual([t.title for t in player.queue], ['Song Two', 'Song Three'])

            await self.cog.volume(ctx, level=50)
            self.assertEqual(player.volume, 0.5)

            await self.cog.volume(ctx, level=150)
            self.assertEqual(player.volume, 0.5)

            await self.cog.loop(ctx, mode='song')
            self.assertEqual(player.loop_mode, 'song')

            await self.cog.remove(ctx, position=99)
            self.assertEqual(len(player.queue), 2)
            await self.cog.remove(ctx, position=1)
            self.assertEqual([t.title for t in player.queue], ['Song Three'])

            await self.cog.pause(ctx)
            player.voice.pause.assert_called_once()
            player.voice.is_playing.return_value = False
            player.voice.is_paused.return_value = True

            await self.cog.resume(ctx)
            player.voice.resume.assert_called_once()
            await self.cog.nowplaying(ctx)
            await self.cog.queue(ctx)

            await self.cog.stop(ctx)
            self.assertNotIn(1, self.bot.voice_players)
            self.assertEqual(player.queue, [])
            player.voice.disconnect.assert_awaited_once()

    async def test_concurrent_play_requests_safe(self):
        ch = make_text_channel(100, 'music')
        vc_chan = make_voice_channel(500, 'Music VC')
        ctx1 = make_ctx(self.bot, guild_id=1, channel=ch, author_id=10, voice_channel=vc_chan)
        ctx2 = make_ctx(self.bot, guild_id=1, channel=ch, author_id=11, voice_channel=vc_chan)

        shared_vc = make_voice_client(vc_chan, playing=False)

        async def connect_and_register():
            ctx1.guild.voice_client = shared_vc
            ctx2.guild.voice_client = shared_vc
            return shared_vc

        vc_chan.connect = AsyncMock(side_effect=connect_and_register)

        with patch.object(self.music_ext, 'extract_track_info', side_effect=[
            self._fake_info('Concurrent A', 'https://yt/a', 100),
            self._fake_info('Concurrent B', 'https://yt/b', 110),
        ]), patch('discord.FFmpegPCMAudio', side_effect=lambda *a, **kw: make_audio_source()):
            await asyncio.gather(
                self.cog.play(ctx1, query='a'),
                self.cog.play(ctx2, query='b'),
            )
            vc_chan.connect.assert_awaited_once()
            shared_vc.play.assert_called_once()
            player = self.bot.voice_players[1]
            self.assertIsNotNone(player.current)
            self.assertEqual(len(player.queue), 1)
            self.assertEqual(
                {player.current.title, player.queue[0].title},
                {'Concurrent A', 'Concurrent B'},
            )

    async def test_loop_song_and_loop_queue_progression(self):
        ch = make_text_channel(100, 'music')
        vc_chan = make_voice_channel(500, 'Music VC')
        vc = make_voice_client(vc_chan, playing=False)
        ctx = make_ctx(self.bot, guild_id=1, channel=ch, voice_channel=vc_chan, voice_client=vc)
        player = self.music_ext.MusicPlayer(ctx)
        player.voice = vc

        t1 = Track(title='T1', query='t1', source_url='https://yt/1', stream_url='https://s/1', extracted_at=10**9)
        t2 = Track(title='T2', query='t2', source_url='https://yt/2', stream_url='https://s/2', extracted_at=10**9)
        player.current = t1
        player.queue = [t2]

        with patch('discord.FFmpegPCMAudio', side_effect=lambda *a, **kw: make_audio_source()), \
                patch.object(self.music_ext.time, 'monotonic', return_value=10**9):
            player.loop_mode = 'song'
            await player.play_next()
            self.assertEqual(player.current.title, 'T1')
            self.assertEqual([t.title for t in player.queue], ['T2'])

            player._skipping = True
            await player.play_next()
            self.assertEqual(player.current.title, 'T2')

            player.loop_mode = 'queue'
            player.queue = [t1]
            await player.play_next()
            self.assertEqual(player.current.title, 'T1')
            self.assertEqual([t.title for t in player.queue], ['T2'])

    async def test_voice_channel_validation_and_admin_override(self):
        ch = make_text_channel(100, 'music')
        vc_a = make_voice_channel(500, 'Room A')
        vc_b = make_voice_channel(501, 'Room B')
        bot_vc = make_voice_client(vc_a, playing=True)

        ctx_no_vc = make_ctx(self.bot, guild_id=1, channel=ch, author_id=10, voice_channel=None, voice_client=bot_vc)
        await self.cog.skip(ctx_no_vc)
        bot_vc.stop.assert_not_called()

        ctx_wrong_vc = make_ctx(self.bot, guild_id=1, channel=ch, author_id=11, voice_channel=vc_b, voice_client=bot_vc)
        await self.cog.skip(ctx_wrong_vc)
        bot_vc.stop.assert_not_called()

        ctx_admin = make_ctx(self.bot, guild_id=1, channel=ch, author_id=12, admin=True, voice_channel=vc_b, voice_client=bot_vc)
        await self.cog.skip(ctx_admin)
        bot_vc.stop.assert_called_once()

        bad_vc = make_voice_channel(502, 'Muted Room', perms=make_perms(connect=True, speak=False))
        ctx_perm = make_ctx(self.bot, guild_id=1, channel=ch, author_id=13, voice_channel=bad_vc, voice_client=None)
        await self.cog.play(ctx_perm, query='faded')
        bad_vc.connect.assert_not_awaited()

    async def test_playlist_commands_end_to_end_with_dedup(self):
        ch = make_text_channel(100, 'music')
        vc_chan = make_voice_channel(500, 'Music VC')
        ctx = make_ctx(self.bot, guild_id=1, channel=ch, author_id=10, voice_channel=vc_chan)

        def fake_extract(q):
            if 'one' in q.lower() or q == 'https://yt/1':
                return self._fake_info('Track One', 'https://yt/1', 100)
            return self._fake_info('Track Two', 'https://yt/2', 200)

        with patch.object(self.music_ext, 'extract_track_info', side_effect=fake_extract) as mock_extract, \
                patch('discord.FFmpegPCMAudio', side_effect=lambda *a, **kw: make_audio_source()):
            await self.cog.playlist_create(ctx, name='Focus Mix')
            await self.cog.playlist_add(ctx, args='Focus Mix track one')
            await self.cog.playlist_add(ctx, args='"Focus Mix" track two')
            await self.cog.playlist_show(ctx, name='Focus Mix')
            await self.cog.playlist_list(ctx)

            await self.cog.playlist_load(ctx, args='Focus Mix')
            # Track One had no stored stream_url, so playback resolved https://yt/1 freshly.
            self.assertEqual(mock_extract.call_args_list[-1].args[0], 'https://yt/1')
            player = self.bot.voice_players[1]
            self.assertEqual(player.current.title, 'Track One')
            self.assertEqual([t.title for t in player.queue], ['Track Two'])
            ctx.guild.voice_client = player.voice
            ctx.voice_client = player.voice
            player.voice.is_playing.return_value = True

            await self.cog.playlist_load(ctx, args='Focus Mix')
            self.assertEqual([t.title for t in player.queue], ['Track Two'])

            await self.cog.playlist_save(ctx, args='Saved Queue')
            saved = self.cog.playlist_store.get(1, 'Saved Queue')
            self.assertEqual([t.title for t in saved['tracks']], ['Track One', 'Track Two'])

            await self.cog.playlist_remove(ctx, args='Focus Mix 1')
            self.assertEqual(len(self.cog.playlist_store.get(1, 'Focus Mix')['tracks']), 1)
            await self.cog.playlist_delete(ctx, name='Focus Mix')

    async def test_legacy_playlist_commands_preserved(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_file = Path(tmpdir) / 'playlists.json'
            with patch.object(self.music_ext, 'PLAYLIST_FILE', str(tmp_file)), \
                    patch.object(self.music_ext, 'playlists', {}):
                ch = make_text_channel(100, 'music')
                ctx = make_ctx(self.bot, guild_id=1, channel=ch, author_id=77)
                await self.cog.create_playlist(ctx)
                await self.cog.add_to_playlist(ctx, song='lumiere')
                await self.cog.show_playlist(ctx)
                self.assertIn('1. lumiere', ch.send.call_args.args[0])
                await self.cog.delete_playlist(ctx)
                self.assertEqual(self.music_ext.playlists[str(1)], {})

    async def test_voice_disconnect_event_cleans_player(self):
        ch = make_text_channel(100, 'music')
        vc_chan = make_voice_channel(500, 'Music VC')
        ctx = make_ctx(self.bot, guild_id=1, channel=ch, voice_channel=vc_chan)
        player = self.cog._get_or_create_player(ctx)
        player.queue.append(Track(title='Queued', query='q', source_url='https://yt/q'))
        player.is_playing = True

        # Real discord.VoiceState objects expose .channel (not .guild); guild lives on member/channel.
        bot_member = NS(id=42, guild=NS(id=1))
        before_state = discord.VoiceState(
            data={'session_id': 's1'},
            channel=NS(id=500, guild=NS(id=1)),
        )
        after_state = discord.VoiceState(data={'session_id': 's1'}, channel=None)
        await self.cog.on_voice_state_update(bot_member, before_state, after_state)
        self.assertNotIn(1, self.bot.voice_players)
        self.assertFalse(player.is_playing)
        self.assertEqual(player.queue, [])

    async def test_extract_track_info_retries_on_unreadable_403_stream(self):
        fake_ydl_instances = []

        class FakeYDL:
            def __init__(self, _opts):
                self.attempt = len(fake_ydl_instances)
                fake_ydl_instances.append(self)

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def extract_info(self, query, download=False):
                if self.attempt == 0:
                    return {
                        'entries': [{
                            'title': 'Song',
                            'url': 'https://bad-403.invalid/stream',
                            'formats': [{'url': 'https://bad-403.invalid/alt', 'acodec': 'opus', 'vcodec': 'none', 'abr': 128}],
                        }]
                    }
                return {
                    'entries': [{
                        'title': 'Song',
                        'url': 'https://bad-403.invalid/stream2',
                        'formats': [{'url': 'https://good-200.invalid/audio', 'acodec': 'mp4a', 'vcodec': 'none', 'abr': 128}],
                    }]
                }

            def urlopen(self, url):
                if 'good-200' not in url:
                    raise RuntimeError('HTTP Error 403: Forbidden')
                return NS(read=lambda _n: b'x', close=lambda: None)

        with patch.object(self.music_ext.yt_dlp, 'YoutubeDL', FakeYDL):
            info = self.music_ext.extract_track_info('shape of you')
        self.assertEqual(info['url'], 'https://good-200.invalid/audio')
        self.assertEqual(len(fake_ydl_instances), 2)

    async def test_volume_source_forwards_ffmpeg_error_and_reports_to_channel(self):
        raw = make_audio_source()
        raw._current_error = RuntimeError('FFmpeg exited with code 1. Stderr: HTTP 403 Forbidden')
        vol = self.music_ext.VolumeAudioSource(raw, volume=0.8)
        self.assertIs(vol._current_error, raw._current_error)

        ch = make_text_channel(100, 'music')
        vc_chan = make_voice_channel(500, 'Music VC')
        vc = make_voice_client(vc_chan, playing=False)
        ctx = make_ctx(self.bot, guild_id=1, channel=ch, voice_channel=vc_chan, voice_client=vc)
        player = self.music_ext.MusicPlayer(ctx)
        player.voice = vc
        player.loop_mode = 'song'
        player.current = Track(title='Broken', query='broken', source_url='https://yt/b', duration=120)

        await player.play_next(error=raw._current_error)
        self.assertIsNone(player.current)
        self.assertFalse(player.is_playing)
        sent_embed = ch.send.call_args.kwargs['embed']
        self.assertIn('Playback failed', sent_embed.description)


if __name__ == '__main__':
    unittest.main()
