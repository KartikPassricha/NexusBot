import asyncio
from collections import OrderedDict
import logging
import re
import time
import discord
from discord.ext import commands, tasks
from services.ai import AIClient, AIError, ConversationMemory
from services.embeds import (
    ai_placard,
    error_placard,
    info_placard,
    split_text_for_embeds,
    success_placard,
    warning_placard,
)
from services.message_cleanup import missing_cleanup_permissions

log = logging.getLogger('nexus.ai')

def ai_staff_only():
    """Use real server permissions, never trust a role's display name."""
    async def predicate(ctx):
        if ctx.guild is None:
            raise commands.NoPrivateMessage()
        permissions = ctx.author.guild_permissions
        if permissions.administrator or permissions.manage_messages:
            return True
        raise commands.CheckFailure(
            'AI configuration requires Administrator or Manage Messages permission.'
        )
    return commands.check(predicate)


class AIChat(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.provider = AIClient()
        self.memory = ConversationMemory()
        self.last_used = OrderedDict()
        self.active = {}  # (guild, user) -> current task; bounds concurrency across channels.

    async def cog_load(self):
        self.cleanup.start()

    async def cog_unload(self):
        self.cleanup.cancel()
        pending = list(self.active.values())
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)
        await self.provider.close()

    @tasks.loop(minutes=1)
    async def cleanup(self):
        self.memory.prune()
        now = time.monotonic()
        for key, used in list(self.last_used.items()):
            if now-used >= 10:
                self.last_used.pop(key, None)

    async def reply(self, channel, text):
        # Discord limits message length; never ping users/roles through generated text.
        for start in range(0, len(text), 1900):
            await channel.send(text[start:start+1900], allowed_mentions=discord.AllowedMentions.none(),
                               suppress_embeds=True)

    async def send_ai_response(self, channel, requester, answer: str):
        """Send an AI answer across one or more Nexus AI placards without truncation."""
        chunks = split_text_for_embeds(answer, limit=3800)
        total = len(chunks)
        for idx, chunk in enumerate(chunks, start=1):
            footer = 'AI Chat' if total == 1 else f'AI Chat • Part {idx}/{total}'
            embed = ai_placard(
                '🤖 Nexus AI' if idx == 1 else f'🤖 Nexus AI (Part {idx}/{total})',
                chunk,
                bot=self.bot,
                requester=requester if idx == 1 else None,
                footer_text=footer,
            )
            await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())

    async def _send_placard(self, channel, embed):
        await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())

    async def respond(self, message, prompt):
        if message.guild is None:
            return
        cfg = self.bot.store.settings(message.guild.id)
        if not cfg['ai_enabled']:
            return await self._send_placard(
                message.channel,
                warning_placard(
                    '🤖 AI Chat Disabled',
                    'AI chat is disabled here. An administrator or moderator with **Manage Messages** can use `&ai on`.',
                    bot=self.bot,
                ),
            )
        if cfg['ai_channel'] and message.channel.id != cfg['ai_channel']:
            return await self._send_placard(
                message.channel,
                info_placard('🤖 Wrong Channel', f'Use AI chat in <#{cfg["ai_channel"]}>.', bot=self.bot),
            )
        if not self.provider.configured:
            return await self._send_placard(
                message.channel,
                error_placard(
                    '🤖 AI Not Configured',
                    'AI is not configured. The bot owner must set `AI_API_KEY` and `AI_MODEL` in `.env`.',
                    bot=self.bot,
                ),
            )
        prompt = prompt.strip()
        if not 1 <= len(prompt) <= 2000:
            return await self._send_placard(
                message.channel,
                warning_placard('🤖 Invalid Question', 'Please send a question between 1 and 2,000 characters.', bot=self.bot),
            )
        user_key = (message.guild.id,message.author.id)
        if user_key in self.active:
            return await self._send_placard(
                message.channel,
                warning_placard('🤖 Request In Progress', 'Your previous AI request is still running.', bot=self.bot),
            )
        now = time.monotonic()
        if now-self.last_used.get(user_key, float('-inf')) < 10:
            return await self._send_placard(
                message.channel,
                warning_placard('⏳ Cooldown Active', 'Wait 10 seconds between AI requests.', bot=self.bot),
            )
        if len(self.active) >= 3:
            return await self._send_placard(
                message.channel,
                warning_placard('🤖 AI Busy', 'AI chat is busy. Please try again shortly.', bot=self.bot),
            )
        self.last_used[user_key] = now
        self.last_used.move_to_end(user_key)
        while len(self.last_used) > 10000:
            self.last_used.popitem(last=False)
        self.active[user_key] = asyncio.current_task()
        key = (message.guild.id,message.channel.id,message.author.id)
        try:
            async with message.channel.typing():
                answer = await self.provider.complete(self.memory.get(key), prompt)
            # A manager may disable AI or change the channel during the request.
            current = self.bot.store.settings(message.guild.id)
            if not current['ai_enabled'] or (current['ai_channel'] and current['ai_channel'] != message.channel.id):
                return
            await self.send_ai_response(message.channel, message.author, answer)
            self.memory.append(key, prompt, answer)
        except AIError as exc:
            await message.channel.send(
                str(exc),
                embed=error_placard('⚠️ AI Chat Error', str(exc), bot=self.bot),
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.HTTPException:
            log.warning('AI response could not be sent to channel %s', message.channel.id)
        finally:
            self.active.pop(user_key, None)

    @commands.command(aliases=['ask'])
    @commands.guild_only()
    async def chat(self, ctx, *, prompt: str):
        await self.respond(ctx.message, prompt)

    async def handle_mention(self, message):
        """Route plain messages in the selected AI channel after AutoMod.

        Keep this method name for compatibility with the existing main.py.
        Elsewhere, retain explicit mention behavior. Commands are routed by
        main.py and must never trigger a second AI response here.
        """
        if (message.guild is None or message.author.bot or message.webhook_id
                or not message.content.strip() or message.content.startswith('&')):
            return
        cfg = self.bot.store.settings(message.guild.id)
        match = None
        if self.bot.user is not None:
            match = re.match(rf'^<@!?{self.bot.user.id}>\s*', message.content)
        prompt = message.content[match.end():] if match else message.content

        if cfg['ai_enabled'] and cfg['ai_channel'] == message.channel.id:
            # Only the explicitly selected channel gets automatic responses.
            await self.respond(message, prompt)
        elif match:
            await self.respond(message, prompt)

    @commands.command()
    @commands.guild_only()
    async def chatclear(self, ctx):
        if (ctx.guild.id,ctx.author.id) in self.active:
            return await ctx.send(embed=warning_placard(
                '🤖 AI Chat Busy',
                'Wait for your current AI reply, then run `&chatclear`.',
                bot=self.bot,
            ))
        self.memory.clear_user(ctx.guild.id,ctx.author.id)
        await ctx.send(embed=success_placard(
            '🧹 AI Memory Cleared',
            'Your AI conversation memory in this server has been cleared. Discord messages are unchanged.',
            bot=self.bot,
            requester=ctx.author,
        ))

    @commands.group(invoke_without_command=True)
    @commands.guild_only()
    @ai_staff_only()
    async def ai(self, ctx):
        cfg = self.bot.store.settings(ctx.guild.id)
        perm_warning = ''
        if cfg['ai_channel']:
            ch = ctx.guild.get_channel(cfg['ai_channel'])
            missing = missing_cleanup_permissions(ctx.guild, ch)
            if missing:
                perm_warning = (
                    f'\n⚠️ Missing permissions in <#{cfg["ai_channel"]}> for 1-hour message cleanup: '
                    + ', '.join(missing) + '.'
                )
        embed = info_placard(
            '🤖 Nexus AI Configuration',
            (
                f'In the selected AI channel, type normally: no command or mention is needed.\n'
                f'Without a selected channel, use `&chat`, `&ask`, or start with `@Nexus`.\n'
                f'Prompts and up to 6 prior turns are sent to the configured AI provider; '
                f'memory expires after 30 minutes of inactivity or restart (`&chatclear` clears now).'
                f'{perm_warning}'
            ),
            bot=self.bot,
            requester=ctx.author,
            footer_text='AI Configuration',
        )
        embed.add_field(name='AI Enabled', value='Yes' if cfg['ai_enabled'] else 'No', inline=True)
        embed.add_field(name='Provider Configured', value='Yes' if self.provider.configured else 'No', inline=True)
        embed.add_field(
            name='Channel',
            value=f'<#{cfg["ai_channel"]}>' if cfg['ai_channel'] else 'Any channel (explicit command/mention)',
            inline=False,
        )
        await ctx.send(embed=embed)

    @ai.command(name='on')
    @ai_staff_only()
    async def enable(self, ctx):
        if not self.provider.configured:
            return await ctx.send(embed=error_placard(
                '🤖 AI Not Configured',
                'Set `AI_API_KEY` and `AI_MODEL` in `.env` and restart the bot first.',
                bot=self.bot,
            ))
        cfg = self.bot.store.settings(ctx.guild.id)
        cfg['ai_enabled'] = True
        self.bot.store.save(ctx.guild.id,cfg)
        await ctx.send(embed=success_placard(
            '🤖 AI Chat Enabled',
            'Prompts and recent conversation context go to the configured provider. '
            'Use `&ai channel #channel` to select where I reply to normal messages.',
            bot=self.bot,
            requester=ctx.author,
        ))

    @ai.command(name='off')
    @ai_staff_only()
    async def disable(self, ctx):
        cfg = self.bot.store.settings(ctx.guild.id)
        cfg['ai_enabled'] = False
        self.bot.store.save(ctx.guild.id,cfg)
        self.memory.clear_guild(ctx.guild.id)
        for (guild,_), task in list(self.active.items()):
            if guild == ctx.guild.id:
                task.cancel()
        await ctx.send(embed=warning_placard(
            '🤖 AI Chat Disabled',
            "AI disabled and this server's in-memory chat history cleared.",
            bot=self.bot,
            requester=ctx.author,
        ))

    @ai.command(name='channel')
    @ai_staff_only()
    async def channel(self, ctx, channel: discord.TextChannel = None):
        cfg = self.bot.store.settings(ctx.guild.id)
        cfg['ai_channel'] = channel.id if channel else None
        self.bot.store.save(ctx.guild.id,cfg)
        self.memory.clear_guild(ctx.guild.id)
        for (guild,_), task in list(self.active.items()):
            if guild == ctx.guild.id:
                task.cancel()
        if channel:
            missing = missing_cleanup_permissions(ctx.guild, channel)
            perm_warning = (
                '\n⚠️ For 1-hour auto-cleanup, grant: ' + ', '.join(missing) + '.'
                if missing else ''
            )
            text = (
                f'AI channel set to {channel.mention}. Type normal messages there; '
                'no `&chat` command or mention is needed. '
                + ('AI is enabled. ' if cfg['ai_enabled'] else 'Run `&ai on` to enable AI. ')
                + 'Text messages in this channel and recent conversation context are sent '
                  'to the configured AI provider. Existing memory has been cleared.'
                + perm_warning
            )
            embed = (
                warning_placard('🤖 AI Channel Updated', text, bot=self.bot, requester=ctx.author)
                if missing else
                success_placard('🤖 AI Channel Updated', text, bot=self.bot, requester=ctx.author)
            )
            await ctx.send(f'AI channel updated ({channel.mention}).{perm_warning}', embed=embed)
        else:
            await ctx.send(embed=info_placard(
                '🤖 AI Channel Cleared',
                'Automatic channel replies disabled; existing memory cleared. '
                'Use `&chat`, `&ask`, or mention the bot to request an AI reply.',
                bot=self.bot,
                requester=ctx.author,
            ))

async def setup(bot):
    await bot.add_cog(AIChat(bot))
