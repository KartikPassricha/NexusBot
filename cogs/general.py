from datetime import datetime

from discord.ext import commands

from services.embeds import (
    COLOR_ERROR,
    COLOR_PRIMARY,
    COLOR_SUCCESS,
    COLOR_WARNING,
    HELP_EMOJIS,
    ReactionMenuManager,
    build_help_page,
    info_placard,
    make_placard,
)


class General(commands.Cog):
    def __init__(self, client):
        self.client = client
        self.help_menus = ReactionMenuManager(client)

    async def cog_unload(self):
        self.help_menus.close_all()

    @commands.Cog.listener()
    async def on_raw_reaction_add(self, payload):
        await self.help_menus.handle_raw_reaction_add(payload)

    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload):
        self.help_menus.discard(payload.message_id)

    async def _handle_help_reaction(self, session, emoji, payload, member):
        if emoji == '❌':
            closed_embed = build_help_page(
                session.state['page'],
                bot=self.client,
                requester=session.state.get('requester'),
            )
            closed_embed.set_footer(text='Nexus • Help menu closed')
            await self.help_menus.close(
                session.message_id,
                delete_message=True,
                closed_embed=closed_embed,
            )
            return

        current_page = session.state['page']
        if emoji == '⬅️':
            new_page = max(1, current_page - 1)
        elif emoji == '➡️':
            new_page = min(4, current_page + 1)
        elif emoji == '🏠':
            new_page = 1
        else:
            return

        if new_page == current_page:
            return

        session.state['page'] = new_page
        embed = build_help_page(
            new_page,
            bot=self.client,
            requester=session.state.get('requester'),
        )
        await session.message.edit(embed=embed)

    async def _handle_help_timeout(self, session):
        if session.message is None:
            return
        embed = build_help_page(
            session.state['page'],
            bot=self.client,
            requester=session.state.get('requester'),
        )
        embed.set_footer(text='Nexus • Help menu expired (run &help to reopen)')
        await session.message.edit(embed=embed)

    # STATUS
    @commands.command()
    async def status(self, ctx):
        embed = info_placard(
            '📊 Nexus System Status',
            'All core modules and background protections are active.',
            bot=self.client,
            requester=ctx.author,
        )
        embed.add_field(name='🎵 Music Player', value='✅ Dedicated channel + playlists', inline=True)
        embed.add_field(name='⚙️ Auto Moderation', value='✅ Active (`&automod`)', inline=True)
        embed.add_field(name='🎮 Games', value='✅ Truth & Dare ML ready', inline=True)
        embed.add_field(name='🤖 AI Chat', value='Use `&ai` for server status', inline=True)
        embed.add_field(name='🧹 Auto Cleanup', value='✅ 1-hour AI/Music retention', inline=True)
        await ctx.send(embed=embed)

    # PING
    @commands.command()
    async def ping(self, ctx):
        latency = round(self.client.latency * 1000)
        if latency <= 100:
            color = COLOR_SUCCESS
            quality = 'Excellent'
        elif latency <= 200:
            color = COLOR_WARNING
            quality = 'Moderate'
        else:
            color = COLOR_ERROR
            quality = 'High'

        embed = make_placard(
            '🏓 Pong!',
            f'Gateway latency: **{latency} ms** ({quality})',
            color=color,
            bot=self.client,
            requester=ctx.author,
            footer_text='Latency Check',
        )
        await ctx.send(embed=embed)

    # TIME
    @commands.command()
    async def time(self, ctx):
        current_time = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        embed = info_placard(
            '🕒 Current Time',
            f'System time: `{current_time}`',
            bot=self.client,
            requester=ctx.author,
            footer_text='Clock',
        )
        await ctx.send(embed=embed)

    # OWNER
    @commands.command()
    async def owner(self, ctx):
        embed = make_placard(
            '🤖 About Nexus',
            (
                f'Hello {ctx.author.mention}!\n\n'
                '**Bot created by Kartik.**\n'
                'Started in 2021 as a Truth & Dare bot, now powered by ML, music, playlists, '
                'auto-moderation, and AI chat.\n\n'
                'Use `&help` to explore all 4 command pages.'
            ),
            color=COLOR_PRIMARY,
            bot=self.client,
            requester=ctx.author,
            footer_text='Creator Info',
        )
        await ctx.send(embed=embed)

    # SUGGESTION LINK
    @commands.command()
    async def suggest(self, ctx):
        embed = info_placard(
            '📝 Suggestions & Feedback',
            'Have a feature idea or improvement?\n👉 [Open Suggestions Form](https://forms.gle/3t1G1gD6ZY8QPMrc9)',
            bot=self.client,
            requester=ctx.author,
            footer_text='Feedback',
        )
        await ctx.send(embed=embed)

    # HELP (4-PAGE INTERACTIVE MENU)
    @commands.command()
    async def help(self, ctx, *, options: str = ''):
        is_public = '--public' in options.lower().split()
        embed = build_help_page(1, bot=self.client, requester=ctx.author)
        msg = await ctx.send(embed=embed)
        guild_id = ctx.guild.id if ctx.guild is not None else None
        self.help_menus.register(
            msg,
            guild_id=guild_id,
            channel_id=ctx.channel.id,
            emojis=HELP_EMOJIS,
            handler=self._handle_help_reaction,
            owner_id=None if is_public else ctx.author.id,
            public=is_public,
            on_timeout=self._handle_help_timeout,
            timeout=180.0,
            kind='help',
            state={'page': 1, 'requester': ctx.author},
        )
        await self.help_menus.attach_reactions(msg, HELP_EMOJIS)


async def setup(client):
    await client.add_cog(General(client))
