import logging
import os
from pathlib import Path
import discord
from discord.ext import commands
from dotenv import load_dotenv
from services.embeds import error_placard, warning_placard
from services.message_cleanup import MessageCleanupService
from services.store import Store

ROOT = Path(__file__).resolve().parent
log = logging.getLogger('nexus')

class NexusBot(commands.Bot):
    def __init__(self, store=None):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True
        super().__init__(command_prefix='&', intents=intents, help_command=None,
                         allowed_mentions=discord.AllowedMentions.none())
        self.store = store if store is not None else Store(ROOT / 'data/nexus.sqlite3', ROOT / 'data/banned_words.json')
        self.message_cleanup = MessageCleanupService(self)

    async def setup_hook(self):
        # Loading once avoids duplicate extension errors after reconnects.
        for name in ('moderation', 'ai_chat', 'general', 'games', 'music'):
            await self.load_extension(f'cogs.{name}')
        self.message_cleanup.start()

    async def on_ready(self):
        log.info('NexusBot connected as %s', self.user)
        self.message_cleanup.start()
        await self.change_presence(activity=discord.Game('&help'))

    async def on_message(self, message):
        if message.author.bot or message.webhook_id or message.guild is None:
            return
        moderator = self.get_cog('AutoModeration')
        if moderator is None:
            log.error('Moderation unavailable; message routing stopped')
            return
        if await moderator.screen(message):
            return
        ctx = await self.get_context(message)
        if ctx.prefix is not None:
            await self.invoke(ctx)
        else:
            music = self.get_cog('Music')
            if music is not None and hasattr(music, 'handle_music_message'):
                if await music.handle_music_message(message):
                    return
            chat = self.get_cog('AIChat')
            if chat:
                await chat.handle_mention(message)

    async def on_command_error(self, ctx, error):
        embed = None
        if isinstance(error, commands.CommandNotFound):
            text = 'Unknown command. Use `&help`.'
            embed = warning_placard('Unknown Command', text, bot=self)
        elif isinstance(error, commands.CheckFailure) and getattr(error, 'user_message', None):
            text = error.user_message
            embed = warning_placard('Command Restricted', text, bot=self)
        elif isinstance(error, (commands.MissingPermissions, commands.BotMissingPermissions, commands.CheckFailure)):
            text = 'This command is not allowed here, or the required permissions are missing.'
            embed = error_placard('Permission Denied', text, bot=self)
        elif isinstance(error, commands.UserInputError):
            shown_prefix = '&' if ctx.prefix is None else ctx.prefix
            usage = f'`{shown_prefix}{ctx.command.qualified_name} {ctx.command.signature}`'
            text = f'Check the arguments. Usage: {usage}'
            embed = error_placard('Invalid Command Arguments', f'Usage: {usage}', bot=self)
        elif isinstance(error, commands.CommandOnCooldown):
            text = f'Try again in {error.retry_after:.0f} seconds.'
            embed = warning_placard('Cooldown Active', text, bot=self)
        else:
            cause = getattr(error, 'original', error)
            log.error('Command failed: %s', type(cause).__name__)
            text = 'The command failed. Check bot permissions and the local console.'
            embed = error_placard('Command Failed', text, bot=self)
        try:
            if isinstance(error, commands.UserInputError):
                await ctx.send(text, embed=embed)
            else:
                await ctx.send(embed=embed)
        except discord.HTTPException:
            log.warning('Could not send command error')

    async def close(self):
        try:
            await self.message_cleanup.stop()
            await super().close()
        finally:
            self.store.close()

def main():
    os.chdir(ROOT)  # Existing game/model and playlist relative paths remain valid.
    load_dotenv(ROOT / '.env')
    token = os.getenv('DISCORD_TOKEN', '').strip()
    if not token or token == 'paste_new_discord_token_here':
        raise SystemExit('Set DISCORD_TOKEN in .env first (see .env.example).')
    logging.basicConfig(level=logging.INFO)
    NexusBot().run(token)

if __name__ == '__main__':
    main()
