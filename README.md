# NexusBot — Auto Moderation + AI Chat

Kartik Passricha's Discord bot, upgraded from the supplied NexusBot-main project.
Python 3.11+ recommended. Prefix: `&`. Launch with `python main.py` or `python Nexus.py`.

## Quick start (Windows PowerShell)

1. **Reset the old Discord bot token.** The uploaded source contained a hardcoded token.
   Reset it in the Discord Developer Portal → application → Bot → Reset Token.
   The updated source contains no real token. Removing it from code does not revoke it
   or erase it from GitHub history.
2. Extract this ZIP and open a terminal in `NexusBot-main`.
3. Create an environment and install dependencies:

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

4. Edit `.env` locally:

```dotenv
DISCORD_TOKEN=your_new_discord_bot_token
AI_API_KEY=your_ai_provider_api_key
AI_MODEL=gpt-4.1-mini
AI_BASE_URL=https://api.openai.com/v1
```

The default adapter uses OpenAI Chat Completions over asynchronous HTTP. Choose a
model available to your API account. A compatible provider must accept `messages`,
`max_completion_tokens`, and `store`, and return `choices[0].message.content`.
`AI_BASE_URL` ends at `/v1`, not `/chat/completions`. Remote endpoints require HTTPS;
HTTP is allowed for localhost. Local servers can use a dummy nonempty API key if
they do not require authentication. Do not commit `.env`.

AI needs API access and quota; a ChatGPT subscription is not an API credential.
Leaving AI credentials unset still allows moderation, games, and music.

5. In the Discord Developer Portal, enable **Message Content Intent** and
   **Server Members Intent** for the bot. Invite the bot with these permissions:

| Feature | Required permissions |
|---|---|
| Messages / commands / AI | View Channels, Send Messages, Embed Links; Send Messages in Threads if used there |
| Auto moderation | Manage Messages, Moderate Members, Read Message History |
| Music | Connect, Speak, plus the text permissions above |

Put the bot's highest role **above** ordinary members it should time out. Do not
use Administrator just to avoid setting permissions. Channel overrides still matter.
Bot owners, server administrators, and members at/above the bot cannot be timed out.

6. Launch:

```powershell
.\.venv\Scripts\python.exe main.py
```

7. In your server, as a member with **Manage Server**:

```text
&automod
&automod log #mod-logs
&add_banned_word badword "blocked phrase"
&ai channel #ai-chat
&ai on
```

Then, in `#ai-chat`:

```text
&chat Explain how async Python works
&chat Give me a simple example
&chatclear
```

You can also use `&ask <question>` or start a message with an actual mention of
your bot followed by a question. Do not type the literal string `@Nexus` unless
Discord resolves it to the bot's mention. Responses are public in that channel.

For macOS/Linux, use `python3 -m venv .venv`, `.venv/bin/python -m pip install -r requirements.txt`,
`cp .env.example .env`, and `.venv/bin/python main.py`.
Music additionally requires FFmpeg on PATH; check `ffmpeg -version`.

## Implemented plan

1. **Inspect and simplify startup:** make both entry points use the modular cogs,
   move credentials to environment variables, and load cogs once in `setup_hook`.
2. **Replace moderation with automatic checks:** inspect new and edited messages;
   run rules before commands and AI; delete violations, record warnings, and apply
   native Discord timeouts after repeated violations.
3. **Add AI conversations:** explicit commands/mentions, async provider requests,
   bounded user/channel-specific memory, cooldowns, limited concurrency, and errors
   that do not expose credentials or provider response bodies.
4. **Persist and test:** SQLite server settings and timestamped warnings, migration
   of existing blocked words, mocked Discord/provider tests, and setup documentation.

## Automatic moderation

Enabled by default. This is **bot-side, rule-based moderation**, not Discord's
native AutoMod rule configuration or an AI toxicity classifier. It runs only while
NexusBot is online and can see the messages. It does not scan old history.

| Rule / action | Default |
|---|---|
| Blocked words and phrases | Existing per-server list from `data/banned_words.json` |
| Spam | 6 messages within 10 seconds, in any visible channels of the same server |
| Duplicates | 3 matching messages within 30 seconds, across visible channels |
| Invite links | `discord.gg/`, `discord.com/invite/`, `discordapp.com/invite/` |
| Mass mentions | 5 distinct user/role mentions or a resolved everyone/here mention |
| Warning window | Previous 24 hours |
| Escalation | At 3 warnings, a 10-minute Discord timeout |

The current violating message is deleted; prior spam messages are not bulk-deleted.
Words use Unicode normalization, remove zero-width format characters, and match
word boundaries so substrings inside unrelated words are not blocked. This is not
complete obfuscation, phishing, toxicity, or attachment/image detection.

Owners and users with Administrator, Manage Messages, or Manage Server are exempt.
Bots, webhooks, and DMs are ignored. Configured role/channel exemptions also apply;
channel exemptions include its threads. Test using an ordinary account.
Edits are checked for words, invites, and mentions, but do not increment spam counts.
One message contributes at most one warning within the retained warning window.

Warnings remain after a timeout and expire with the configured window. Another
violation above the threshold may extend the timeout. Longer existing timeouts
are retained. Native timeouts expire through Discord even if NexusBot restarts.
Failed deletions/timeouts are reported; blocked content never executes as a command
or reaches the AI request path even if the bot cannot delete it.

### Management commands

All moderation commands require **Manage Server**. `&unmute` additionally requires
**Moderate Members** for both the caller and the bot and respects role hierarchy.

```text
&automod                         # Display configuration
&automod on
&automod off
&automod set invites off
&automod set spam_limit 8
&automod set spam_window 10
&automod set duplicate_limit 3
&automod set duplicate_window 30
&automod set mention_limit 5
&automod set warn_limit 3
&automod set warn_hours 24
&automod set timeout_minutes 10
&automod log #mod-logs
&automod log                     # Disable Discord audit-channel output
&automod ignorechannel #channel # Toggle channel exemption
&automod ignorerole @role        # Toggle role exemption
&add_banned_word word1 word2 "two words"
&remove_banned_word word1
&warnings @member
&clearwarnings @member
&unmute @member
```

Boolean settings: `words`, `spam`, `duplicates`, `invites`, `mentions` accept `on/off`.
Thresholds are validated and bounded. Word lists support up to 500 configured entries,
100 characters each for newly added entries. Audit logs contain IDs, reasons, warning
counts and action outcomes, not original message text. Protect the log channel.

## AI chat controls and privacy

- AI is **disabled per server by default**. `&ai` shows status and usage to everyone.
- Managers: `&ai on`, `&ai off`, `&ai channel #channel`.
- `&ai channel` with no argument removes the channel restriction. A restricted
  channel must match exactly; its threads are not implicitly enabled for chat.
- Only explicit requests are sent to AI. There is no passive channel-history scrape,
  attachment ingestion, web browsing, RAG, or tool execution.
- The prompt and up to six previous conversation turns go to the configured provider.
- Memory is isolated by server + channel + user; up to 200 conversations, six turns each.
- In-memory context expires after 30 minutes of inactivity (cleaned at least once a
  minute), and is lost on restart. `&chatclear` removes your contexts in this server.
  If a reply is in progress, wait for it before clearing.
- Disabling AI or changing its channel clears server memory and cancels active replies.
- Clearing bot memory does not delete existing Discord messages or provider records.
  Provider retention depends on the provider/account, even with `store: false`.
- Inputs are limited to 2,000 characters, outputs to 600 completion tokens and 6,000
  characters, split into Discord-sized messages with mentions disabled.
- 10-second cooldown per user/server; one concurrent request per user/server; three
  provider requests across the entire bot. Requests time out after 30 seconds.
- No automatic retries, so failures do not silently multiply billable requests.
- Rate limiting bounds bursts; it is not a monthly spending cap. Set provider-side
  budget controls and restrict chat to a channel if needed.

## Files and migration

| File | Purpose |
|---|---|
| `main.py` | Startup, credentials, intents, ordered moderation/command/AI routing |
| `Nexus.py` | Compatibility launcher for the same bot |
| `cogs/moderation.py` | Auto filters, Discord actions and manager commands |
| `cogs/ai_chat.py` | Chat commands, concurrency and memory lifecycle |
| `services/rules.py` | Pure moderation detection rules |
| `services/store.py` | SQLite settings and timestamped warnings |
| `services/ai.py` | HTTP provider adapter and bounded conversation memory |
| `tests/test_upgrade.py` | Offline regression and integration tests |
| `.env.example` | Credential/configuration template |

Existing datasets, models, website assets, and playlists are included. Music metadata
extraction runs in a worker thread, so it no longer blocks all moderation/AI handlers.
Truth/dare generation has bounded retries to avoid an infinite generation loop.

The original duplicate monolithic `Nexus.py` has been replaced by the compatibility
launcher. Legacy manual `kick`, `ban`, `mute`, `setroles`, `addrole`, and `removerole`
commands have been removed in favor of automatic enforcement and Discord's native
manual moderation UI. `unmute` now removes a native timeout.

Existing banned-word lists are used until the server's settings are saved in
`data/nexus.sqlite3`. Thereafter manage words using commands. Existing `warnings.json`
is preserved but **not imported**: it has no timestamps for reliable expiry. New
warnings start fresh. Existing playlists are unchanged.

If old members still have the legacy `Muted` role, review and remove that role in
Discord manually. The new `&unmute` command does not alter legacy role-based mutes.
Back up `data/nexus.sqlite3` while the bot is stopped. Run one bot process per database.
Database files and `.env` are gitignored. Do not run the old bot and the new bot together.

## Verification

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

The included test suite passed **32 tests** locally with Python 3.12 and discord.py
2.7.1. Tested: rules, expiry, isolation, SQLite restart/migration, permissions, role
hierarchy, failed deletes, edit handling, dispatch ordering, module loading, chat
limits, provider errors, timeout handling, output chunking and disabled mentions.
See `TEST_REPORT.md` for scope and remaining live checks.

No live Discord connection or paid AI request was made during development. Before
using in your main server, verify in a test server with an ordinary member account:

1. Configure a temporary blocked word and send it. Confirm deletion and warning/log.
2. Reach the warning threshold. Confirm the native timeout and expiry.
3. Send spam, an invite and mass mentions; edit a clean message to contain a blocked word.
4. Confirm staff exemptions and a configured ignored channel/role.
5. Enable AI in one channel, ask two related questions, and clear memory.
6. Verify another user's conversation does not appear in your context.
7. Check existing music and game commands with FFmpeg installed.

Official integration references:
- https://discordpy.readthedocs.io/en/stable/api.html#discord.Member.timeout
- https://discordpy.readthedocs.io/en/stable/api.html#discord.Client.setup_hook
- https://developers.openai.com/api/reference/resources/chat
