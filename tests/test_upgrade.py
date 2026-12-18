import asyncio
import copy
import os
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
import discord
from services.store import Store, DEFAULTS
from services.rules import RuleEngine, blocked_word
from services.ai import AIClient, AIError, ConversationMemory
from cogs.moderation import AutoModeration
from cogs.ai_chat import AIChat
from main import NexusBot

class RulesTests(unittest.TestCase):
    def setUp(self):
        self.now=0;self.engine=RuleEngine(lambda:self.now);self.cfg=copy.deepcopy(DEFAULTS)
    def inspect(self,text,guild=1,user=2,mentions=0,everyone=False,edited=False):
        return self.engine.inspect(guild,user,text,mentions,everyone,self.cfg,edited=edited)
    def test_word_boundaries_unicode(self):
        for text in ['BAD\u200bword!','ＢＡＤＷＯＲＤ']:
            self.assertTrue(blocked_word(text,['badword']))
        self.assertFalse(blocked_word('classroom',['ass']))
        self.assertTrue(blocked_word('a bad phrase!',['bad phrase']))
    def test_invites(self):
        for text in ['https://discord.gg/abc','DISCORD.COM/invite/abc','discordapp.com/invite/abc']:
            self.assertIn('Discord invite',self.inspect(text,edited=True))
        self.assertNotIn('Discord invite',self.inspect('https://notdiscord.gg/abc',edited=True))
    def test_spam_expiry(self):
        for n in range(5):self.assertNotIn('message spam',self.inspect(str(n)))
        self.assertIn('message spam',self.inspect('six'))
        self.now=11;self.assertNotIn('message spam',self.inspect('later'))
    def test_duplicates_isolation(self):
        self.inspect('repeat');self.inspect('repeat')
        self.assertNotIn('repeated message',self.inspect('repeat',guild=7))
        self.assertNotIn('repeated message',self.inspect('repeat',user=7))
        self.assertIn('repeated message',self.inspect('REPEAT'))
    def test_edits_no_spam(self):
        for _ in range(10):self.assertEqual(self.inspect('clean',edited=True),[])
        self.assertEqual(self.inspect('clean'),[])
    def test_mentions_toggle(self):
        self.assertIn('mass mentions',self.inspect('x',mentions=5))
        self.assertIn('mass mentions',self.inspect('x',everyone=True))
        self.cfg['mentions']=False
        self.assertNotIn('mass mentions',self.inspect('x',mentions=100,everyone=True))

class StorageTests(unittest.TestCase):
    def test_restart_migration_isolation(self):
        with tempfile.TemporaryDirectory() as d:
            legacy=Path(d)/'words.json';legacy.write_text('{"1":["oldword"]}')
            path=Path(d)/'state.db';s=Store(path,legacy)
            self.assertEqual(s.settings(1)['banned_words'],['oldword'])
            cfg=s.settings(1);cfg['enabled']=False;s.save(1,cfg)
            self.assertTrue(s.settings(2)['enabled'])
            s.strike(1,2,3,100,24);s.close();s=Store(path,legacy)
            self.assertFalse(s.settings(1)['enabled'])
            self.assertEqual(s.count(1,2,101,24),1);s.close()
    def test_dedup_expiry_clear(self):
        s=Store(':memory:',None)
        self.assertEqual(s.strike(1,2,3,100,1),(True,1))
        self.assertEqual(s.strike(1,2,3,101,1),(False,1))
        self.assertEqual(s.count(2,2,101,1),0)
        self.assertEqual(s.count(1,2,3701,1),0)
        s.strike(1,2,4,3702,1);s.clear(1,2)
        self.assertEqual(s.count(1,2,3703,1),0);s.close()

class MemoryTests(unittest.TestCase):
    def test_isolation_ttl_turns_clear(self):
        now=[0];m=ConversationMemory(lambda:now[0],ttl=30,capacity=2);key=(1,2,3)
        for _ in range(9):m.append(key,'hi','hello')
        self.assertEqual(len(m.get(key)),12)
        for other in [(2,2,3),(1,3,3),(1,2,4)]:self.assertEqual(m.get(other),[])
        m.append((1,9,3),'x','y');m.clear_user(1,3);self.assertEqual(len(m.entries),0)
        m.append(key,'x','y');now[0]=31;self.assertEqual(m.get(key),[])
    def test_capacity(self):
        m=ConversationMemory(capacity=2)
        for user in range(3):m.append((1,2,user),'x','y')
        self.assertEqual(m.get((1,2,0)),[]);self.assertEqual(len(m.entries),2)

def message(content='badword',mid=123):
    member=NS(id=2,bot=False,roles=[],top_role=1,timed_out_until=None,
        guild_permissions=NS(administrator=False,manage_messages=False,manage_guild=False),timeout=AsyncMock())
    channel=NS(id=3,parent_id=None,send=AsyncMock(),typing=MagicMock())
    channel.typing.return_value.__aenter__=AsyncMock();channel.typing.return_value.__aexit__=AsyncMock(return_value=False)
    guild=NS(id=1,owner_id=99,me=NS(top_role=10,guild_permissions=NS(moderate_members=True)),get_channel=lambda _:channel)
    return NS(id=mid,content=content,author=member,channel=channel,guild=guild,
        mentions=[],role_mentions=[],mention_everyone=False,webhook_id=None,delete=AsyncMock())

class ModerationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.store=Store(':memory:',None)
        cfg=self.store.settings(1);cfg['banned_words']=['badword'];self.store.save(1,cfg)
        self.cog=AutoModeration(NS(store=self.store))
    async def asyncTearDown(self):self.store.close()
    async def test_timeout_dedup(self):
        for mid in [1,2,3]:
            msg=message(mid=mid);self.assertTrue(await self.cog.screen(msg))
        msg.author.timeout.assert_awaited_once()
        await self.cog.screen(msg,edited=True);msg.author.timeout.assert_awaited_once()
        self.assertEqual(self.store.count(1,2,time.time(),24),3)
    async def test_dm_bot_admin(self):
        msg=message();msg.guild=None;self.assertFalse(await self.cog.screen(msg))
        msg=message();msg.author.bot=True;self.assertFalse(await self.cog.screen(msg))
        msg=message();msg.author.guild_permissions.administrator=True;self.assertFalse(await self.cog.screen(msg))
    async def test_ignored_thread_role(self):
        cfg=self.store.settings(1);cfg['ignored_channels']=[8];cfg['ignored_roles']=[9];self.store.save(1,cfg)
        msg=message();msg.channel.parent_id=8;self.assertFalse(await self.cog.screen(msg))
        msg=message();msg.author.roles=[NS(id=9)];self.assertFalse(await self.cog.screen(msg))
    async def test_forbidden_delete_still_blocks(self):
        msg=message();msg.delete.side_effect=discord.Forbidden(NS(status=403,reason='Forbidden'),'missing')
        self.assertTrue(await self.cog.screen(msg))
        self.assertIn('deletion failed',msg.channel.send.call_args.args[0])
    async def test_hierarchy(self):
        for mid in range(3):
            msg=message(mid=mid);msg.author.top_role=20;await self.cog.screen(msg)
            msg.author.timeout.assert_not_awaited()
    async def test_edit_detection(self):self.assertTrue(await self.cog.screen(message(),edited=True))
    async def test_management_permission(self):
        ctx=NS(guild=NS(),author=NS(guild_permissions=NS(manage_guild=False)))
        self.assertFalse(await self.cog.cog_check(ctx))
        ctx.author.guild_permissions.manage_guild=True;self.assertTrue(await self.cog.cog_check(ctx))

class RoutingTests(unittest.IsolatedAsyncioTestCase):
    async def test_blocked_never_dispatch(self):
        moderator=NS(screen=AsyncMock(return_value=True))
        fake=NS(get_cog=lambda _:moderator,get_context=AsyncMock(),invoke=AsyncMock())
        await NexusBot.on_message(fake,message('&chat badword'))
        fake.get_context.assert_not_awaited();fake.invoke.assert_not_awaited()
    async def test_clean_routes(self):
        moderator=NS(screen=AsyncMock(return_value=False));chat=NS(handle_mention=AsyncMock());ctx=NS(prefix='&')
        fake=NS(get_cog=lambda n:moderator if n=='AutoModeration' else chat,get_context=AsyncMock(return_value=ctx),invoke=AsyncMock())
        await NexusBot.on_message(fake,message('&chat hi'))
        fake.invoke.assert_awaited_once();chat.handle_mention.assert_not_awaited()
        ctx.prefix=None;await NexusBot.on_message(fake,message('<@42> hi'));chat.handle_mention.assert_awaited_once()
    async def test_extensions_load(self):
        async with NexusBot(Store(':memory:',None)) as bot:
            await bot.setup_hook()
            self.assertEqual(set(bot.cogs),{'AutoModeration','AIChat','Music','Games','General'})
            for name in ['chat','ask','automod','ai','unmute','play','truth']:self.assertIsNotNone(bot.get_command(name))

class ChatTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.store=Store(':memory:',None);cfg=self.store.settings(1);cfg['ai_enabled']=True;self.store.save(1,cfg)
        self.cog=AIChat(NS(store=self.store,user=NS(id=42)))
        self.cog.provider=NS(configured=True,complete=AsyncMock(return_value='Hello!'),close=AsyncMock())
    async def asyncTearDown(self):await self.cog.cog_unload();self.store.close()
    async def test_memory_cooldown(self):
        msg=message('hi');await self.cog.respond(msg,'hi');self.assertEqual(len(self.cog.memory.get((1,3,2))),2)
        await self.cog.respond(msg,'again');self.cog.provider.complete.assert_awaited_once()
        self.cog.last_used.clear();await self.cog.respond(msg,'follow up')
        self.assertEqual(len(self.cog.provider.complete.call_args.args[0]),2)
    async def test_disabled_channel_key(self):
        cfg=self.store.settings(1);cfg['ai_enabled']=False;self.store.save(1,cfg);await self.cog.respond(message(),'hi')
        cfg['ai_enabled']=True;cfg['ai_channel']=99;self.store.save(1,cfg);await self.cog.respond(message(),'hi')
        cfg['ai_channel']=None;self.store.save(1,cfg);self.cog.provider.configured=False;await self.cog.respond(message(),'hi')
        self.cog.provider.complete.assert_not_awaited()
    async def test_error_no_memory_releases_busy(self):
        self.cog.provider.complete.side_effect=AIError('Try again later');msg=message();await self.cog.respond(msg,'hello')
        self.assertEqual(self.cog.memory.get((1,3,2)),[]);self.assertEqual(self.cog.active,{})
        self.assertEqual(msg.channel.send.call_args.args[0],'Try again later')
    async def test_explicit_mention(self):
        await self.cog.handle_mention(message('hello <@42>'));self.cog.provider.complete.assert_not_awaited()
        await self.cog.handle_mention(message('<@!42> hello'));self.cog.provider.complete.assert_awaited_once()
    async def test_busy_limit(self):
        self.cog.active={i:None for i in range(3)}
        await self.cog.respond(message(),'hi');self.cog.provider.complete.assert_not_awaited();self.cog.active.clear()
    async def test_chunks_no_pings(self):
        msg=message();await self.cog.reply(msg.channel,'@everyone '+ 'x'*4000)
        self.assertEqual(msg.channel.send.await_count,3)
        for call in msg.channel.send.call_args_list:
            self.assertLessEqual(len(call.args[0]),1900);self.assertFalse(call.kwargs['allowed_mentions'].everyone)
    async def test_disable_inflight(self):
        async def answer(*args):
            cfg=self.store.settings(1);cfg['ai_enabled']=False;self.store.save(1,cfg);return 'must not be sent'
        self.cog.provider.complete.side_effect=answer;msg=message();await self.cog.respond(msg,'hi')
        msg.channel.send.assert_not_awaited();self.assertEqual(self.cog.memory.get((1,3,2)),[])

class ProviderTests(unittest.IsolatedAsyncioTestCase):
    def client(self,status=200,data=None):
        with patch.dict(os.environ,{'AI_API_KEY':'test-only','AI_BASE_URL':'https://example.invalid/v1'}):client=AIClient()
        response=MagicMock();response.status=status
        response.json=AsyncMock(return_value=data or {'choices':[{'message':{'content':'Hi'}}]})
        cm=MagicMock();cm.__aenter__=AsyncMock(return_value=response);cm.__aexit__=AsyncMock(return_value=False)
        client.session=MagicMock(closed=False);client.session.post.return_value=cm;return client
    async def test_payload(self):
        c=self.client();self.assertEqual(await c.complete([],'hello'),'Hi');args=c.session.post.call_args.kwargs
        self.assertFalse(args['allow_redirects']);self.assertFalse(args['json']['store'])
        self.assertEqual(args['json']['messages'][-1]['content'],'hello')
    async def test_http_errors(self):
        for status in [401,403,429,500,302]:
            with self.subTest(status=status):
                with self.assertRaises(AIError):await self.client(status).complete([],'hello')
    async def test_invalid_response(self):
        with self.assertRaises(AIError):await self.client(data={'choices':[]}).complete([],'hello')
    async def test_timeout(self):
        c=self.client();c.session.post.return_value.__aenter__.side_effect=asyncio.TimeoutError()
        with self.assertRaises(AIError):await c.complete([],'hello')
    async def test_insecure_url(self):
        with patch.dict(os.environ,{'AI_BASE_URL':'http://example.com/v1'}):
            with self.assertRaises(ValueError):AIClient()

if __name__=='__main__':unittest.main()
