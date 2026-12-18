from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

import discord
from discord.ext import commands

from main import NexusBot
from services.music_parser import parse_auto_song_query, parse_prefix_free_command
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
    state = {'playing': playing, 'paused': paused, 'connected': connected}
    vc = MagicMock()
    vc.channel = channel
    vc.source = None
    vc.is_connected.side_effect = lambda: state['connected']
    vc.is_playing.side_effect = lambda: state['playing'] and not state['paused']
    vc.is_paused.side_effect = lambda: state['paused']

    def _play(source, after=None):
        vc.source = source
        state['playing'] = True
        state['paused'] = False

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

    vc.play.side_effect = _play
    vc.pause.side_effect = _pause
    vc.resume.side_effect = _resume
    vc.stop.side_effect = _stop
    vc.disconnect = AsyncMock(side_effect=_disconnect)
    return vc


def make_voice_channel(vc_id=500, name='Music VC', *, perms=None):
    ch = NS(id=vc_id, name=name, user_limit=0, members=[])
    ch.permissions_for = MagicMock(return_value=perms or make_perms())
    vc = make_voice_client(ch)
    ch.connect = AsyncMock(return_value=vc)
    ch._vc = vc
    return ch


def make_text_channel(ch_id=100, name='music'):
    counter = {'id': 900 + ch_id * 10}
    sent_messages = []

    ch = NS(
        id=ch_id,
        name=name,
        mention=f'<#{ch_id}>',
        parent_id=None,
        last_message_id=None,
        permissions_for=MagicMock(return_value=make_perms()),
        sent_messages=sent_messages,
    )

    async def _send(*args, **kwargs):
        counter['id'] += 1
        msg = NS(id=counter['id'], embeds=[], channel=ch, edit_history=[])
        if kwargs.get('embed') is not None:
            msg.embeds = [kwargs['embed']]

        async def _edit(**ed_kwargs):
            if 'embed' in ed_kwargs and ed_kwargs['embed'] is not None:
                msg.embeds = [ed_kwargs['embed']]
                msg.edit_history.append(ed_kwargs['embed'])

        msg.edit = AsyncMock(side_effect=_edit)
        ch.last_message_id = msg.id
        sent_messages.append(msg)
        return msg

    ch.send = AsyncMock(side_effect=_send)
    return ch


class AutoSongParserTests(unittest.TestCase):
    def test_valid_song_queries_detected(self):
        queries = [
            'Faded Alan Walker',
            'Believer Imagine Dragons',
            'Night Changes One Direction',
            'Interstellar soundtrack',
            'lofi hip hop',
            'Arijit Singh latest songs',
            '  Shape   of   You  ',
            'https://www.youtube.com/watch?v=60ItHLz5WEA',
            'https://youtu.be/60ItHLz5WEA',
            'https://open.spotify.com/track/12345',
        ]
        for raw in queries:
            with self.subTest(raw=raw):
                parsed = parse_auto_song_query(raw)
                self.assertIsNotNone(parsed)
                self.assertEqual(parsed, ' '.join(raw.strip().split()))

    def test_false_positives_and_commands_rejected(self):
        ignored = [
            '',
            '   ',
            'hello',
            'hi everyone',
            'hello everyone',
            'how are you?',
            'How are you?',
            'good morning',
            'thanks',
            'skip this movie',
            'I love listening to music',
            'can someone help me?',
            'play Faded Alan Walker',
            '&play Faded Alan Walker',
            'skip',
            'pause',
            'playlist load gym',
            'volume 50',
            'playing valorant later',
            'nice song bro',
            'the bot is broken',
            'music is too loud',
            '<@42> Faded Alan Walker',
            'https://example.com/not-music',
            'hello\nworld',
            '12345 67890',
        ]
        for raw in ignored:
            with self.subTest(raw=raw):
                self.assertIsNone(parse_auto_song_query(raw))

    def test_prefix_free_commands_take_priority_and_remain_unchanged(self):
        self.assertEqual(parse_prefix_free_command('skip'), 'skip')
        self.assertEqual(parse_prefix_free_command('pause'), 'pause')
        self.assertEqual(parse_prefix_free_command('playlist load gym'), 'playlist load gym')
        self.assertEqual(parse_prefix_free_command('volume 50'), 'volume 50')
        self.assertIsNone(parse_prefix_free_command('Faded Alan Walker'))


class AutoSongPlaybackTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.store = Store(':memory:', None)
        self.bot = NexusBot(self.store)
        await self.bot._async_setup_hook()
        await self.bot.setup_hook()
        self.bot._connection.user = NS(id=42, display_name='Nexus', display_avatar=None)
        self.music_cog = self.bot.get_cog('Music')
        self.music_ext = self.bot.extensions['cogs.music']

    async def asyncTearDown(self):
        await self.bot.close()

    def _make_guild_env(self, guild_id=1, music_ch_id=100, general_ch_id=200):
        ch_music = make_text_channel(music_ch_id, f'music-{guild_id}')
        ch_general = make_text_channel(general_ch_id, f'general-{guild_id}')
        vc_chan = make_voice_channel(500 + guild_id, f'VC-{guild_id}')
        cfg = self.store.settings(guild_id)
        cfg['music_channel'] = music_ch_id
        self.store.save(guild_id, cfg)

        author1 = NS(
            id=10 + guild_id * 10,
            name=f'alice-{guild_id}',
            display_name=f'Alice{guild_id}',
            mention=f'<@{10 + guild_id * 10}>',
            bot=False,
            roles=[],
            guild_permissions=make_perms(),
            voice=NS(channel=vc_chan),
        )
        author2 = NS(
            id=11 + guild_id * 10,
            name=f'bob-{guild_id}',
            display_name=f'Bob{guild_id}',
            mention=f'<@{11 + guild_id * 10}>',
            bot=False,
            roles=[],
            guild_permissions=make_perms(),
            voice=NS(channel=vc_chan),
        )
        no_vc_user = NS(
            id=12 + guild_id * 10,
            name=f'idle-{guild_id}',
            display_name=f'Idle{guild_id}',
            mention=f'<@{12 + guild_id * 10}>',
            bot=False,
            roles=[],
            guild_permissions=make_perms(),
            voice=None,
        )

        channels = {music_ch_id: ch_music, general_ch_id: ch_general}
        guild = NS(
            id=guild_id,
            name=f'Guild {guild_id}',
            owner_id=9999,
            me=NS(id=42, guild_permissions=make_perms(administrator=True)),
            voice_client=None,
            get_channel=lambda cid: channels.get(cid),
        )

        def make_msg(msg_id, content, *, author=author1, channel=ch_music, attachments=None):
            return NS(
                id=msg_id,
                content=content,
                author=author,
                channel=channel,
                guild=guild,
                webhook_id=None,
                attachments=attachments or [],
                _state=self.bot._connection,
            )

        return NS(
            guild=guild,
            ch_music=ch_music,
            ch_general=ch_general,
            vc_chan=vc_chan,
            author1=author1,
            author2=author2,
            no_vc_user=no_vc_user,
            make_msg=make_msg,
        )

    async def test_auto_search_playback_queue_controls_and_false_positives(self):
        env = self._make_guild_env(guild_id=1)

        def fake_extract(query):
            q_lower = query.lower()
            if 'faded' in q_lower:
                return {
                    'title': 'Faded',
                    'uploader': 'Alan Walker',
                    'webpage_url': 'https://youtube.com/watch?v=faded',
                    'duration': 212,
                    'thumbnail': 'https://img/faded.jpg',
                    'url': 'https://stream.invalid/faded',
                }
            if 'believer' in q_lower:
                return {
                    'title': 'Believer',
                    'uploader': 'Imagine Dragons',
                    'webpage_url': 'https://youtube.com/watch?v=believer',
                    'duration': 204,
                    'thumbnail': 'https://img/believer.jpg',
                    'url': 'https://stream.invalid/believer',
                }
            if 'interstellar' in q_lower:
                return {
                    'title': 'Interstellar Main Theme',
                    'uploader': 'Hans Zimmer',
                    'webpage_url': 'https://youtube.com/watch?v=interstellar',
                    'duration': 240,
                    'thumbnail': 'https://img/interstellar.jpg',
                    'url': 'https://stream.invalid/interstellar',
                }
            return {
                'title': query.title(),
                'uploader': 'Artist',
                'webpage_url': 'https://youtube.com/watch?v=generic',
                'duration': 180,
                'url': 'https://stream.invalid/generic',
            }

        async def fake_ctx_send(ctx_self, *args, **kwargs):
            return await ctx_self.channel.send(*args, **kwargs)

        with patch.object(self.music_ext, 'extract_track_info', side_effect=fake_extract) as mock_extract, \
             patch('discord.FFmpegPCMAudio', side_effect=lambda *a, **kw: make_audio_source()), \
             patch.object(commands.Context, 'send', new=fake_ctx_send), \
             patch.object(self.bot.get_cog('AIChat'), 'handle_mention', new=AsyncMock()) as mock_ai, \
             patch.object(self.bot.get_cog('AutoModeration'), 'screen', new=AsyncMock(return_value=False)):

            # 1. User not in voice channel -> displays helpful embed, does not search
            await self.bot.on_message(env.make_msg(1, 'Faded Alan Walker', author=env.no_vc_user))
            mock_extract.assert_not_called()
            self.assertIn('Voice Channel Required', env.ch_music.sent_messages[-1].embeds[0].title)

            # 2. Message in general channel -> ignored completely by music system
            await self.bot.on_message(env.make_msg(2, 'Faded Alan Walker', channel=env.ch_general))
            mock_extract.assert_not_called()
            self.assertEqual(len(env.ch_general.sent_messages), 0)

            # 3. Conversation & false positives in music channel -> ignored completely
            for idx, chat_text in enumerate(
                ('hello everyone', 'How are you?', 'skip this movie', 'good morning', 'thanks', 'I love listening to music'),
                start=10,
            ):
                await self.bot.on_message(env.make_msg(idx, chat_text))
            mock_extract.assert_not_called()

            # 4. Direct song request when idle: "Faded Alan Walker" -> plays & shows placards
            mock_ai.reset_mock()
            await self.bot.on_message(env.make_msg(20, 'Faded Alan Walker', author=env.author1))
            mock_extract.assert_called_once_with('Faded Alan Walker')
            mock_ai.assert_not_awaited()
            player = self.bot.voice_players[1]
            env.guild.voice_client = player.voice
            self.assertEqual(player.current.title, 'Faded')

            # First message sent is NEXUS — MUSIC REQUEST (edited in place), second is Now Playing placard
            req_msg = env.ch_music.sent_messages[-2]
            np_msg = env.ch_music.sent_messages[-1]
            self.assertIn('NEXUS — MUSIC REQUEST', req_msg.embeds[0].title)
            field_map = {f.name: f.value for f in req_msg.embeds[0].fields}
            self.assertEqual(field_map['Requested Song'], 'Faded Alan Walker')
            self.assertEqual(field_map['Requester'], 'Alice1')
            self.assertEqual(field_map['Search Status'], 'Resolved')
            self.assertEqual(field_map['Queue Position'], 'Now Playing (#1)')
            self.assertIn('Now Playing', np_msg.embeds[0].title)
            self.assertIn('Faded', np_msg.embeds[0].description)

            # 5. Multiple users requesting songs while Faded is playing -> queued without spam
            sent_before = len(env.ch_music.sent_messages)
            await self.bot.on_message(env.make_msg(21, 'Believer Imagine Dragons', author=env.author2))
            self.assertEqual(len(env.ch_music.sent_messages), sent_before + 1)
            q1_msg = env.ch_music.sent_messages[-1]
            q1_fields = {f.name: f.value for f in q1_msg.embeds[0].fields}
            self.assertEqual(q1_fields['Requester'], 'Bob1')
            self.assertEqual(q1_fields['Queue Position'], '#1')
            self.assertEqual(q1_fields['Playback Status'], 'Queued')

            await self.bot.on_message(env.make_msg(22, 'Interstellar soundtrack', author=env.author1))
            q2_msg = env.ch_music.sent_messages[-1]
            q2_fields = {f.name: f.value for f in q2_msg.embeds[0].fields}
            self.assertEqual(q2_fields['Queue Position'], '#2')
            self.assertEqual([t.title for t in player.queue], ['Believer', 'Interstellar Main Theme'])

            # 6. Command priority: pause, volume 50, skip, playlist load gym, &play
            mock_extract.reset_mock()
            await self.bot.on_message(env.make_msg(23, 'pause'))
            player.voice.pause.assert_called_once()
            mock_extract.assert_not_called()

            await self.bot.on_message(env.make_msg(24, 'volume 50'))
            self.assertAlmostEqual(player.volume, 0.5)
            mock_extract.assert_not_called()

            await self.bot.on_message(env.make_msg(25, 'skip'))
            player.voice.stop.assert_called_once()
            self.assertTrue(player._skipping)
            mock_extract.assert_not_called()

            await self.bot.on_message(env.make_msg(26, 'playlist create gym'))
            await self.bot.on_message(env.make_msg(27, 'playlist load gym'))
            self.assertIn('Empty Playlist', env.ch_music.sent_messages[-1].embeds[0].title)
            mock_extract.assert_not_called()

            # Prefixed &play still works and adds to existing queue using standard Added to Queue placard
            await self.bot.on_message(env.make_msg(28, '&play Spectre Alan Walker'))
            self.assertIn('Added to Queue', env.ch_music.sent_messages[-1].embeds[0].title)
            mock_extract.assert_called_once_with('Spectre Alan Walker')

    async def test_search_failure_and_multi_guild_isolation(self):
        env1 = self._make_guild_env(guild_id=1, music_ch_id=101, general_ch_id=201)
        env2 = self._make_guild_env(guild_id=2, music_ch_id=102, general_ch_id=202)

        def fail_then_ok(query):
            if 'nonexistent' in query.lower():
                raise ValueError('No matching tracks found.')
            return {
                'title': 'Faded',
                'uploader': 'Alan Walker',
                'webpage_url': 'https://youtube.com/watch?v=faded',
                'duration': 212,
                'url': 'https://stream.invalid/faded',
            }

        async def fake_ctx_send(ctx_self, *args, **kwargs):
            return await ctx_self.channel.send(*args, **kwargs)

        with patch.object(self.music_ext, 'extract_track_info', side_effect=fail_then_ok), \
             patch('discord.FFmpegPCMAudio', side_effect=lambda *a, **kw: make_audio_source()), \
             patch.object(commands.Context, 'send', new=fake_ctx_send), \
             patch.object(self.bot.get_cog('AutoModeration'), 'screen', new=AsyncMock(return_value=False)):

            # Guild 1 search failure shows error on Music Request placard
            await self.bot.on_message(env1.make_msg(100, 'completely nonexistent track xyz'))
            err_msg = env1.ch_music.sent_messages[-1]
            self.assertIn('NEXUS — MUSIC REQUEST', err_msg.embeds[0].title)
            err_fields = {f.name: f.value for f in err_msg.embeds[0].fields}
            self.assertEqual(err_fields['Search Status'], 'No Result Found')
            self.assertEqual(err_fields['Queue Position'], 'Not Queued')
            self.assertIsNone(self.bot.voice_players[1].current)

            # Guild 2 auto search plays independently without disturbing Guild 1
            await self.bot.on_message(env2.make_msg(200, 'Faded Alan Walker'))
            self.assertEqual(self.bot.voice_players[2].current.title, 'Faded')
            self.assertIsNone(self.bot.voice_players[1].current)


if __name__ == '__main__':
    unittest.main()
