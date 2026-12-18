import asyncio
from collections import OrderedDict
import logging
import time
from datetime import timedelta
import discord
from discord.ext import commands
from services.embeds import (
    error_placard,
    info_placard,
    moderation_placard,
    success_placard,
    warning_placard,
)
from services.rules import RuleEngine, normalize

log = logging.getLogger('nexus.moderation')
BOOL_SETTINGS = {'spam', 'duplicates', 'invites', 'mentions', 'words'}
INT_SETTINGS = {
    'spam_limit': (3,50), 'spam_window': (2,60),
    'duplicate_limit': (2,20), 'duplicate_window': (5,300),
    'mention_limit': (2,50), 'warn_limit': (2,20),
    'warn_hours': (1,168), 'timeout_minutes': (1,40320),
}

class AutoModeration(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.store = bot.store
        self.engine = RuleEngine()
        self.notice_events = OrderedDict()

    async def cog_check(self, ctx):
        if ctx.guild is None:
            return False
        # Kick/ban have their own user and bot permission decorators below.
        if getattr(getattr(ctx, 'command', None), 'name', None) in {'kick', 'ban'}:
            return True
        return ctx.author.guild_permissions.manage_guild

    async def emit(self, channel, text='', *, embed=None, **kwargs):
        try:
            await channel.send(
                text,
                embed=embed,
                allowed_mentions=discord.AllowedMentions.none(),
                **kwargs,
            )
        except discord.HTTPException:
            log.warning('Could not send moderation notice in channel %s', channel.id)

    async def screen(self, message, *, edited=False):
        if message.guild is None or message.author.bot or message.webhook_id:
            return False
        guild, member = message.guild, message.author
        cfg = self.store.settings(guild.id)
        parent = getattr(message.channel, 'parent_id', None)
        if (not cfg['enabled'] or member.id == guild.owner_id
            or member.guild_permissions.administrator or member.guild_permissions.manage_messages
            or member.guild_permissions.manage_guild
            or message.channel.id in cfg['ignored_channels'] or parent in cfg['ignored_channels']
            or any(r.id in cfg['ignored_roles'] for r in member.roles)):
            return False
        reasons = self.engine.inspect(guild.id, member.id, message.content,
            len({u.id for u in message.mentions}) + len({r.id for r in message.role_mentions}),
            message.mention_everyone, cfg, edited=edited)
        if not reasons:
            return False
        # Persist and deduplicate before network awaits, so create/edit races cannot add two strikes.
        fresh, count = self.store.strike(guild.id, member.id, message.id, time.time(), cfg['warn_hours'])
        outcomes = []
        try:
            await message.delete()
            outcomes.append('deleted')
        except discord.NotFound:
            outcomes.append('already deleted')
        except discord.HTTPException:
            outcomes.append('deletion failed (check Manage Messages)')
        if not fresh:
            return True
        reason = 'AutoMod: ' + ', '.join(reasons)
        if count >= cfg['warn_limit']:
            me = guild.me
            if (me is None or not me.guild_permissions.moderate_members or member.top_role >= me.top_role):
                outcomes.append('timeout unavailable (permission/role hierarchy)')
            else:
                until = discord.utils.utcnow() + timedelta(minutes=cfg['timeout_minutes'])
                current = member.timed_out_until
                if current is not None and current >= until:
                    outcomes.append('existing longer timeout retained')
                else:
                    try:
                        await member.timeout(until, reason=reason)
                        outcomes.append(f'timeout {cfg["timeout_minutes"]} minutes')
                    except discord.HTTPException:
                        outcomes.append('timeout failed (check permissions/hierarchy)')
        alert_embed = moderation_placard(
            '⚠️ AutoMod Alert',
            f'Action triggered for <@{member.id}>.',
            severity='warning',
            bot=self.bot,
            footer_text='Auto Moderation',
        )
        alert_embed.add_field(name='Reasons', value=', '.join(reasons), inline=False)
        alert_embed.add_field(name='Warnings', value=f'{count}/{cfg["warn_limit"]}', inline=True)
        alert_embed.add_field(name='Outcomes', value='; '.join(outcomes), inline=True)
        await self.emit(
            message.channel,
            f'<@{member.id}> AutoMod: {", ".join(reasons)}. '
            f'Warnings: {count}/{cfg["warn_limit"]}. {"; ".join(outcomes)}.',
            embed=alert_embed,
            delete_after=12,
        )
        target = guild.get_channel(cfg['log_channel']) if cfg['log_channel'] else None
        audit = (f'AutoMod | user={member.id} channel={message.channel.id} message={message.id} '
                 f'| {", ".join(reasons)} | warnings={count} | {"; ".join(outcomes)}')
        log.info(audit)  # No original message text in logs.
        if target:
            audit_embed = moderation_placard(
                '🛡️ AutoMod Audit Log',
                f'User: `{member.id}` • Channel: <#{message.channel.id}> • Message: `{message.id}`',
                severity='warning',
                bot=self.bot,
                footer_text='AutoMod Audit',
            )
            audit_embed.add_field(name='Reasons', value=', '.join(reasons), inline=True)
            audit_embed.add_field(name='Warnings', value=f'{count}/{cfg["warn_limit"]}', inline=True)
            audit_embed.add_field(name='Outcomes', value='; '.join(outcomes), inline=False)
            await self.emit(target, embed=audit_embed)
        return True  # Block command and AI routing even if deletion failed.

    @commands.Cog.listener()
    async def on_raw_message_edit(self, payload):
        if payload.guild_id is None or 'content' not in payload.data:
            return
        channel = self.bot.get_channel(payload.channel_id)
        if channel is None:
            return
        try:
            message = await channel.fetch_message(payload.message_id)
        except discord.HTTPException:
            return
        await self.screen(message, edited=True)

    async def send_notice(self, user, guild, action, reason, *, pending=False):
        """DM is best-effort and must not prevent a permitted moderation action."""
        if getattr(user, 'bot', False):
            return False
        title = f'{action.title()} notice: {guild.name}'
        description = (
            f'A moderator has requested that you be {"kicked" if action == "kick" else "banned"} '
            f'from **{discord.utils.escape_markdown(guild.name)}**. '
            'The action is about to be attempted.' if pending else
            f'You have been {"kicked" if action == "kick" else "banned"} '
            f'from **{discord.utils.escape_markdown(guild.name)}**.'
        )
        embed = moderation_placard(
            title[:256],
            description,
            severity='warning',
            bot=self.bot,
            footer_text=f'Server ID: {guild.id}',
        )
        embed.add_field(name='Reason', value=reason[:1024], inline=False)
        try:
            await asyncio.wait_for(user.send(embed=embed, allowed_mentions=discord.AllowedMentions.none()), timeout=10)
            return True
        except (discord.HTTPException, asyncio.TimeoutError):
            return False

    async def notice_log(self, guild, user_id, action, delivered, *, success=True):
        text = (f'Moderation | action={action} user={user_id} '
                f'| action={"completed" if success else "failed"} '
                f'| DM={"sent" if delivered else "unavailable"}')
        log.info(text)
        cfg = self.store.settings(guild.id)
        channel = guild.get_channel(cfg['log_channel']) if cfg['log_channel'] else None
        if channel:
            log_embed = moderation_placard(
                '🛡️ Moderation Action Log',
                f'Action: **{action.title()}** • Target User: `{user_id}`',
                severity='info' if success else 'error',
                bot=self.bot,
                footer_text='Moderation Audit',
            )
            log_embed.add_field(name='Status', value='Completed' if success else 'Failed', inline=True)
            log_embed.add_field(name='Reason DM', value='Sent' if delivered else 'Unavailable', inline=True)
            await self.emit(channel, embed=log_embed)

    async def remove_member(self, ctx, member, action, reason):
        reason = reason.strip()
        if not reason or len(reason) > 350:
            return await ctx.send(embed=warning_placard(
                '⚠️ Invalid Reason',
                'Provide a reason between 1 and 350 characters.',
                bot=self.bot,
            ))
        me = ctx.guild.me
        if (me is None or member.id in {ctx.author.id, ctx.guild.owner_id, me.id}
                or member.top_role >= me.top_role
                or (ctx.author.id != ctx.guild.owner_id and member.top_role >= ctx.author.top_role)):
            return await ctx.send(embed=error_placard(
                '🚫 Action Blocked',
                'Cannot target this member: self/owner protection or role hierarchy prevents it.',
                bot=self.bot,
            ))
        delivered = await self.send_notice(member, ctx.guild, action, reason, pending=True)
        # Stable audit marker prevents a second notice from the audit-log listener.
        audit_reason = f'[Nexus notice:{ctx.message.id}] Moderator {ctx.author.id}: {reason}'
        try:
            if action == 'kick':
                await member.kick(reason=audit_reason)
            else:
                # Preserve message history unless a moderator separately deletes it.
                await member.ban(reason=audit_reason, delete_message_seconds=0)
        except discord.HTTPException:
            if delivered:
                try:
                    await asyncio.wait_for(member.send(
                        f'Update: the requested {action} from {ctx.guild.name} could not be completed by Nexus.',
                        allowed_mentions=discord.AllowedMentions.none()), timeout=10)
                except (discord.HTTPException, asyncio.TimeoutError):
                    pass
            await self.notice_log(ctx.guild, member.id, action, delivered, success=False)
            return await ctx.send(embed=error_placard(
                f'🚫 {action.title()} Failed',
                'Check permissions, role hierarchy, and whether the member is still present.',
                bot=self.bot,
            ))
        await self.notice_log(ctx.guild, member.id, action, delivered)
        done_embed = moderation_placard(
            f'🔨 Member {"Kicked" if action == "kick" else "Banned"}',
            f'Action completed for user `{member.id}`.',
            severity='success',
            bot=self.bot,
            requester=ctx.author,
        )
        done_embed.add_field(name='Reason', value=reason, inline=False)
        done_embed.add_field(
            name='Reason DM',
            value='Sent before removal' if delivered else 'Could not deliver (action still completed)',
            inline=True,
        )
        await ctx.send(embed=done_embed)

    @commands.command()
    @commands.guild_only()
    @commands.has_guild_permissions(kick_members=True)
    @commands.bot_has_guild_permissions(kick_members=True)
    async def kick(self, ctx, member: discord.Member, *, reason: str):
        """Kick a member, attempting a reason DM before removal."""
        await self.remove_member(ctx, member, 'kick', reason)

    @commands.command()
    @commands.guild_only()
    @commands.has_guild_permissions(ban_members=True)
    @commands.bot_has_guild_permissions(ban_members=True)
    async def ban(self, ctx, member: discord.Member, *, reason: str):
        """Ban a current member, attempting a reason DM before removal."""
        await self.remove_member(ctx, member, 'ban', reason)

    @commands.Cog.listener()
    async def on_audit_log_entry_create(self, entry):
        # Native Discord UI actions are observed after completion, while online.
        # Requires View Audit Log and the moderation intent (enabled by main.py).
        actions = {discord.AuditLogAction.kick: 'kick', discord.AuditLogAction.ban: 'ban'}
        action = actions.get(entry.action)
        target_id = getattr(entry.target, 'id', None)
        if action is None or target_id is None or entry.id in self.notice_events:
            return
        self.notice_events[entry.id] = None
        while len(self.notice_events) > 2000:
            self.notice_events.popitem(last=False)
        if (self.bot.user is not None and entry.user_id == self.bot.user.id
                and (entry.reason or '').startswith('[Nexus notice:')):
            return
        reason = entry.reason or 'No reason was provided by the moderator.'
        user = self.bot.get_user(target_id)
        if user is None:
            try:
                user = await self.bot.fetch_user(target_id)
            except discord.HTTPException:
                await self.notice_log(entry.guild, target_id, action, False)
                return
        delivered = await self.send_notice(user, entry.guild, action, reason)
        await self.notice_log(entry.guild, target_id, action, delivered)

    @commands.group(invoke_without_command=True)
    async def automod(self, ctx):
        cfg = self.store.settings(ctx.guild.id)
        settings = '\n'.join(f'{k}: {cfg[k]}' for k in ['enabled', *sorted(BOOL_SETTINGS), *INT_SETTINGS])
        embed = info_placard(
            '⚙️ Auto Moderation Configuration',
            f'```text\n{settings}\n```',
            bot=self.bot,
            requester=ctx.author,
            footer_text='Use &automod on/off, set, log, ignorechannel, ignorerole',
        )
        embed.add_field(name='Blocked Words', value=str(len(cfg['banned_words'])), inline=True)
        embed.add_field(
            name='Log Channel',
            value=f'<#{cfg["log_channel"]}>' if cfg['log_channel'] else 'Disabled',
            inline=True,
        )
        embed.add_field(
            name='Exemptions',
            value=f'Channels: {len(cfg["ignored_channels"])} | Roles: {len(cfg["ignored_roles"])}',
            inline=False,
        )
        await ctx.send(embed=embed)

    async def enable(self, ctx, value):
        cfg = self.store.settings(ctx.guild.id)
        cfg['enabled'] = value
        self.store.save(ctx.guild.id, cfg)
        if value:
            await ctx.send(embed=success_placard('⚙️ AutoMod Enabled', 'Automatic moderation is now enabled.', bot=self.bot))
        else:
            await ctx.send(embed=warning_placard('⚙️ AutoMod Disabled', 'Automatic moderation is now disabled.', bot=self.bot))

    @automod.command(name='on')
    async def enable_command(self, ctx):
        await self.enable(ctx, True)

    @automod.command(name='off')
    async def disable_command(self, ctx):
        await self.enable(ctx, False)

    @automod.command(name='set')
    async def set_setting(self, ctx, key: str, value: str):
        cfg = self.store.settings(ctx.guild.id)
        if key in BOOL_SETTINGS and value.lower() in {'on','off','true','false'}:
            cfg[key] = value.lower() in {'on','true'}
        elif key in INT_SETTINGS:
            lo, hi = INT_SETTINGS[key]
            try:
                number = int(value)
            except ValueError:
                return await ctx.send(embed=warning_placard('⚠️ Invalid Value', f'Use an integer from {lo} to {hi}.', bot=self.bot))
            if not lo <= number <= hi:
                return await ctx.send(embed=warning_placard('⚠️ Out of Range', f'Use an integer from {lo} to {hi}.', bot=self.bot))
            cfg[key] = number
        else:
            return await ctx.send(embed=warning_placard('⚠️ Unknown Setting', 'Unknown setting or invalid value. Use `&automod` for settings.', bot=self.bot))
        self.store.save(ctx.guild.id, cfg)
        await ctx.send(embed=success_placard('⚙️ AutoMod Setting Updated', f'`{key}` = `{cfg[key]}`', bot=self.bot))

    @automod.command(name='log')
    async def log_channel(self, ctx, channel: discord.TextChannel = None):
        cfg = self.store.settings(ctx.guild.id)
        cfg['log_channel'] = channel.id if channel else None
        self.store.save(ctx.guild.id, cfg)
        msg = (
            f'Moderation audit logs will be sent to {channel.mention}.'
            if channel else 'Moderation Discord logging disabled.'
        )
        await ctx.send(embed=success_placard('⚙️ Moderation Log Updated', msg, bot=self.bot))

    async def toggle_ignore(self, ctx, key, target):
        cfg = self.store.settings(ctx.guild.id)
        if target.id in cfg[key]:
            cfg[key].remove(target.id)
            result = 'removed'
        else:
            cfg[key].append(target.id)
            result = 'added'
        self.store.save(ctx.guild.id, cfg)
        await ctx.send(embed=info_placard('⚙️ Exemption Updated', f'Exemption **{result}**: `{target.id}`', bot=self.bot))

    @automod.command(name='ignorechannel')
    async def ignore_channel(self, ctx, channel: discord.TextChannel):
        await self.toggle_ignore(ctx, 'ignored_channels', channel)

    @automod.command(name='ignorerole')
    async def ignore_role(self, ctx, role: discord.Role):
        if role.is_default():
            return await ctx.send(embed=warning_placard('⚠️ Invalid Role', 'Cannot exempt `@everyone`. Use `&automod off` to disable filtering.', bot=self.bot))
        await self.toggle_ignore(ctx, 'ignored_roles', role)

    @commands.command()
    async def add_banned_word(self, ctx, *words):
        if not words:
            return await ctx.send(embed=warning_placard('⚠️ Usage', 'Usage: `&add_banned_word word1 word2 "two words"`', bot=self.bot))
        cfg = self.store.settings(ctx.guild.id)
        for word in words:
            word = normalize(word).strip()
            if word and len(word) <= 100 and word not in cfg['banned_words'] and len(cfg['banned_words']) < 500:
                cfg['banned_words'].append(word)
        self.store.save(ctx.guild.id, cfg)
        await ctx.send(embed=success_placard(
            '🛡️ Blocked Words Updated',
            f'Blocked-word list updated (**{len(cfg["banned_words"])}** entries; maximum 500).',
            bot=self.bot,
        ))

    @commands.command()
    async def remove_banned_word(self, ctx, *words):
        cfg = self.store.settings(ctx.guild.id)
        cfg['banned_words'] = [w for w in cfg['banned_words'] if normalize(w) not in {normalize(x) for x in words}]
        self.store.save(ctx.guild.id, cfg)
        await ctx.send(embed=success_placard('🛡️ Blocked Words Updated', 'Blocked-word list updated.', bot=self.bot))

    @commands.command()
    async def warnings(self, ctx, member: discord.Member):
        cfg = self.store.settings(ctx.guild.id)
        count = self.store.count(ctx.guild.id, member.id, time.time(), cfg['warn_hours'])
        embed = moderation_placard(
            '📋 User Moderation History',
            f'Member: <@{member.id}> (`{member.id}`)',
            severity='warning' if count > 0 else 'info',
            bot=self.bot,
            requester=ctx.author,
        )
        embed.add_field(name='Active Warnings', value=f'{count}/{cfg["warn_limit"]}', inline=True)
        embed.add_field(name='Window', value=f'Last {cfg["warn_hours"]} hour(s)', inline=True)
        await ctx.send(embed=embed)

    @commands.command()
    async def clearwarnings(self, ctx, member: discord.Member):
        self.store.clear(ctx.guild.id, member.id)
        await ctx.send(embed=moderation_placard(
            '🧹 Warnings Cleared',
            f'Cleared warnings for <@{member.id}> (`{member.id}`). Any existing timeout remains; use `&unmute` to remove it.',
            severity='success',
            bot=self.bot,
            requester=ctx.author,
        ))

    @commands.command()
    @commands.has_guild_permissions(moderate_members=True)
    @commands.bot_has_guild_permissions(moderate_members=True)
    async def unmute(self, ctx, member: discord.Member):
        if (member.id == ctx.guild.owner_id or member.top_role >= ctx.guild.me.top_role
            or (ctx.author.id != ctx.guild.owner_id and member.top_role >= ctx.author.top_role)):
            return await ctx.send(embed=error_placard(
                '🚫 Action Blocked',
                'Cannot change this member: role hierarchy prevents it.',
                bot=self.bot,
            ))
        await member.timeout(None, reason=f'Manual timeout removal by {ctx.author.id}')
        await ctx.send(embed=moderation_placard(
            '🔊 Timeout Removed',
            f'Removed Discord timeout for <@{member.id}> (`{member.id}`). Warnings remain until cleared or expired.',
            severity='success',
            bot=self.bot,
            requester=ctx.author,
        ))

async def setup(bot):
    await bot.add_cog(AutoModeration(bot))
