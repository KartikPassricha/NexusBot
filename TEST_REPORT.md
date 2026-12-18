# NexusBot upgrade verification

Date: 2026-10-03

Result: 32 local automated tests passed. All five cogs loaded successfully and both
launchers compile. No Discord login, real member action, or paid AI call was performed.

Command: `python -m unittest discover -s tests -v`

Environment: Python 3.12, discord.py 2.7.1, aiohttp 3.14.3, python-dotenv 1.2.4,
markovify 0.9.4, yt-dlp 2026.8.19. `requirements.txt` uses compatibility ranges;
`requirements-tested.txt` records the exact direct dependency versions tested.

| Area | Coverage |
|---|---|
| Detection | Word boundaries, Unicode normalization, invite domains, spam window, duplicate isolation, edits, mentions |
| Persistence | Legacy word loading, guild isolation, restart persistence, timestamp expiry, duplicate-event handling, clearing |
| Discord actions | Warnings, timeout threshold, role hierarchy, DM/bot/admin exemptions, ignored thread parent/role, deletion failure, manager check |
| Routing | Blocked messages never dispatch; clean command/mention routing; all cogs load |
| AI memory | Server/channel/user isolation, six-turn limit, TTL, capacity and clearing |
| Chat | Cooldown, disabled/key/channel gates, provider failure cleanup, explicit mentions, concurrency cap, chunking and disabled pings, disable during request |
| HTTP adapter | Payload, 401/403/429/500/redirect failures, malformed response, timeout, insecure remote URL rejection |

Discord messages, members and provider responses are mocked in automated tests.
Actual Discord permissions/intents, timeout behavior, model access/quota, voice
playback, FFmpeg, network connectivity, and streaming sources require a live smoke
test. The README includes the steps. Rule-based filtering does not cover every form
of obfuscation, attachment content, malicious links or toxicity.
