import os

from discord.ext import commands
import markovify

from services.embeds import game_placard, warning_placard


class Games(commands.Cog):
    def __init__(self, client):
        self.client = client
        self.models = {}

        # load all models
        for filename in os.listdir("models"):
            if filename.endswith(".json"):
                key = filename.replace(".json", "")
                with open(f"models/{filename}", "r", encoding="utf-8") as f:
                    self.models[key] = markovify.NewlineText.from_json(f.read())

    def generate(self, key):
        if key not in self.models:
            return None

        result = None
        for _ in range(3):
            result = self.models[key].make_sentence(tries=50)
            if result:
                break

        return result

    # TRUTH
    @commands.command()
    async def truth(self, ctx, difficulty="easy"):
        difficulty = difficulty.lower()
        key = f"truth_{difficulty}"

        if difficulty == "nsfw" and not ctx.channel.is_nsfw():
            return await ctx.send(embed=warning_placard(
                "🔞 NSFW Channel Required",
                "NSFW truth can only be used in NSFW channels.",
                bot=self.client,
            ))

        result = self.generate(key)
        if not result:
            return await ctx.send(embed=warning_placard(
                "🎮 Invalid Category",
                "Invalid category or no sentence generated. Try: `easy`, `medium`, `hard`, `funny`, `romantic`, `dark`, `spicy`, `cringe`, `nsfw`.",
                bot=self.client,
            ))

        await ctx.send(embed=game_placard(
            difficulty,
            result,
            is_truth=True,
            bot=self.client,
            requester=ctx.author,
        ))

    # DARE
    @commands.command()
    async def dare(self, ctx, difficulty="easy"):
        difficulty = difficulty.lower()
        key = f"dare_{difficulty}"

        if difficulty == "nsfw" and not ctx.channel.is_nsfw():
            return await ctx.send(embed=warning_placard(
                "🔞 NSFW Channel Required",
                "NSFW dare can only be used in NSFW channels.",
                bot=self.client,
            ))

        result = self.generate(key)
        if not result:
            return await ctx.send(embed=warning_placard(
                "🎮 Invalid Category",
                "Invalid category or no sentence generated. Try: `easy`, `medium`, `hard`, `funny`, `romantic`, `dark`, `spicy`, `cringe`, `nsfw`.",
                bot=self.client,
            ))

        await ctx.send(embed=game_placard(
            difficulty,
            result,
            is_truth=False,
            bot=self.client,
            requester=ctx.author,
        ))


async def setup(client):
    await client.add_cog(Games(client))
