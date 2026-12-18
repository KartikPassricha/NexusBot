"""Unified Nexus embed (placard) design system and reaction-menu manager."""
import asyncio
from collections import OrderedDict
from dataclasses import dataclass, field
import logging

import discord

log = logging.getLogger('nexus.embeds')

BOT_NAME = 'Nexus'

COLOR_PRIMARY = discord.Color.from_rgb(43, 58, 128)   # Dark blue/purple
COLOR_SUCCESS = discord.Color.from_rgb(46, 204, 113)  # Green
COLOR_WARNING = discord.Color.from_rgb(243, 156, 18)  # Orange
COLOR_ERROR = discord.Color.from_rgb(231, 76, 60)     # Red
COLOR_INFO = discord.Color.from_rgb(52, 152, 219)     # Blue
COLOR_MUSIC = discord.Color.from_rgb(142, 68, 173)    # Purple

HELP_EMOJIS = ('⬅️', '➡️', '🏠', '❌')
NOW_PLAYING_EMOJIS = ('⏯️', '⏭️', '⏹️', '🔁', '🔀', '📜', '🔉', '🔊', '❌')
QUEUE_EMOJIS = ('⬅️', '➡️', '🔀', '❌')
PAGINATION_EMOJIS = ('⬅️', '➡️', '❌')

MAX_SESSIONS = 300


def _avatar_url(user) -> str | None:
    if user is None:
        return None
    disp = getattr(user, 'display_avatar', None)
    if disp is not None:
        return getattr(disp, 'url', None)
    av = getattr(user, 'avatar', None)
    if av is not None:
        return getattr(av, 'url', None)
    return None


def make_placard(
    title: str,
    description: str = '',
    *,
    color: discord.Color = COLOR_PRIMARY,
    bot=None,
    requester=None,
    footer_text: str | None = None,
    timestamp: bool = True,
    thumbnail: str | None = None,
    url: str | None = None,
) -> discord.Embed:
    """Create a consistently styled Nexus Discord embed."""
    embed = discord.Embed(
        title=title[:256],
        description=description[:4096] if description else None,
        color=color,
        timestamp=discord.utils.utcnow() if timestamp else None,
        url=url if url and url.startswith(('http://', 'https://')) else None,
    )
    bot_user = getattr(bot, 'user', None) if bot is not None else None
    bot_icon = _avatar_url(bot_user)
    if requester is not None:
        req_name = getattr(requester, 'display_name', None) or str(requester)
        req_icon = _avatar_url(requester)
        embed.set_author(name=req_name[:256], icon_url=req_icon)
    if thumbnail:
        embed.set_thumbnail(url=thumbnail)
    footer = f'{BOT_NAME} • {footer_text}' if footer_text else BOT_NAME
    embed.set_footer(text=footer[:2048], icon_url=bot_icon)
    return embed


def info_placard(title: str, description: str = '', **kwargs) -> discord.Embed:
    kwargs.setdefault('color', COLOR_INFO)
    return make_placard(title, description, **kwargs)


def success_placard(title: str, description: str = '', **kwargs) -> discord.Embed:
    kwargs.setdefault('color', COLOR_SUCCESS)
    return make_placard(title, description, **kwargs)


def warning_placard(title: str, description: str = '', **kwargs) -> discord.Embed:
    kwargs.setdefault('color', COLOR_WARNING)
    return make_placard(title, description, **kwargs)


def error_placard(title: str, description: str = '', **kwargs) -> discord.Embed:
    kwargs.setdefault('color', COLOR_ERROR)
    return make_placard(title, description, **kwargs)


def music_placard(title: str, description: str = '', **kwargs) -> discord.Embed:
    kwargs.setdefault('color', COLOR_MUSIC)
    return make_placard(title, description, **kwargs)


def ai_placard(title: str, description: str = '', **kwargs) -> discord.Embed:
    kwargs.setdefault('color', COLOR_PRIMARY)
    return make_placard(title, description, **kwargs)


def moderation_placard(
    title: str,
    description: str = '',
    *,
    severity: str = 'info',
    **kwargs,
) -> discord.Embed:
    palette = {
        'info': COLOR_INFO,
        'success': COLOR_SUCCESS,
        'warning': COLOR_WARNING,
        'error': COLOR_ERROR,
    }
    kwargs.setdefault('color', palette.get(severity, COLOR_WARNING))
    return make_placard(title, description, **kwargs)


def game_placard(
    category: str,
    prompt: str,
    *,
    is_truth: bool = True,
    bot=None,
    requester=None,
) -> discord.Embed:
    kind = 'TRUTH' if is_truth else 'DARE'
    icon = '🟢' if is_truth else '🔴'
    color = COLOR_SUCCESS if is_truth else COLOR_ERROR
    return make_placard(
        f'{icon} {kind} ({category.upper()})',
        prompt,
        color=color,
        bot=bot,
        requester=requester,
        footer_text=f'Games • {kind.title()}',
    )


def split_text_for_embeds(text: str, limit: int = 3800) -> list[str]:
    """Split long text into chunks fitting Discord embed descriptions without dropping data."""
    if not text:
        return ['']
    chunks: list[str] = []
    remaining = text
    while len(remaining) > limit:
        window = remaining[:limit]
        split_at = window.rfind('\n\n')
        if split_at < limit // 2:
            split_at = window.rfind('\n')
        if split_at < limit // 2:
            split_at = window.rfind(' ')
        if split_at <= 0:
            split_at = limit
        chunks.append(remaining[:split_at].rstrip())
        remaining = remaining[split_at:].lstrip()
    if remaining:
        chunks.append(remaining)
    return chunks


def build_help_page(page: int, *, bot=None, requester=None) -> discord.Embed:
    """Build one of the 4 official Nexus interactive help menu pages."""
    page = max(1, min(4, page))
    req_label = getattr(requester, 'display_name', None) or (str(requester) if requester else '')
    footer_note = f'Page {page}/4' + (f' • Requested by {req_label}' if req_label else '')
    bot_user = getattr(bot, 'user', None) if bot is not None else None
    thumb = _avatar_url(bot_user)

    if page == 1:
        embed = make_placard(
            '🏠 Nexus Help — Page 1: General Commands',
            'Welcome to **Nexus**. Use the reactions below to switch pages:\n'
            '⬅️ Previous • ➡️ Next • 🏠 Home • ❌ Close',
            color=COLOR_PRIMARY,
            bot=bot,
            footer_text=footer_note,
            thumbnail=thumb,
        )
        embed.add_field(
            name='ℹ️ General Commands (Everyone)',
            value=(
                '**`&help`** — Open this interactive 4-page command menu.\n'
                'Example: `&help`\n'
                '**`&ping`** — Check bot WebSocket latency.\n'
                'Example: `&ping`\n'
                '**`&status`** — Show active status of bot systems.\n'
                'Example: `&status`\n'
                '**`&time`** — Show the current system date and time.\n'
                'Example: `&time`\n'
                '**`&owner`** — View creator and bot background info.\n'
                'Example: `&owner`\n'
                '**`&suggest`** — Get the link to submit feature suggestions.\n'
                'Example: `&suggest`'
            ),
            inline=False,
        )
        return embed

    if page == 2:
        embed = make_placard(
            '🤖 Nexus Help — Page 2: AI & Utility Commands',
            'Chat with Nexus AI using prefix commands, mentions, or a dedicated AI channel.',
            color=COLOR_INFO,
            bot=bot,
            footer_text=footer_note,
            thumbnail=thumb,
        )
        embed.add_field(
            name='💬 Prefix Commands (Everyone)',
            value=(
                '**`&chat <question>`** *(alias: `&ask`)* — Ask Nexus AI a question.\n'
                'Example: `&chat Explain async Python`\n'
                '**`&chatclear`** — Clear your in-memory conversation history in this server.\n'
                'Example: `&chatclear`'
            ),
            inline=False,
        )
        embed.add_field(
            name='✨ Mention & Channel Interaction',
            value=(
                '**`@Nexus <question>`** — Start any message with an actual bot mention to chat.\n'
                '**Dedicated AI Channel:** When enabled, type normal messages directly in the configured AI channel without `&` or `@Nexus`.\n'
                '*(Context keeps up to 6 turns for 30 minutes of inactivity.)*'
            ),
            inline=False,
        )
        embed.add_field(
            name='🛠️ AI Configuration & Auto-Cleanup (Admin / Manage Messages)',
            value=(
                '**`&ai`** — View AI status, selected channel, and privacy info.\n'
                '**`&ai on`** / **`&ai off`** — Enable or disable AI chat in this server.\n'
                '**`&ai channel [#channel]`** — Restrict auto-replies to one channel (omit channel to clear).\n'
                '*Utility:* Messages in configured AI and Music channels auto-delete after **1 hour** (pinned messages preserved).'
            ),
            inline=False,
        )
        return embed

    if page == 3:
        embed = make_placard(
            '🎵 Nexus Help — Page 3: Music Commands',
            'Music commands work **only in the dedicated music channel** (configure with `&music channel #channel`). '
            'Inside that channel, supported commands work **with `&` or without any prefix** — '
            'or type a song name directly to search and play.',
            color=COLOR_MUSIC,
            bot=bot,
            footer_text=footer_note,
            thumbnail=thumb,
        )
        embed.add_field(
            name='▶️ Playback',
            value=(
                '`play <song/query>`, `join`, `leave`, `skip`, `pause`, `resume`, `stop`\n'
                'Example: `play faded` or `&play shape of you`'
            ),
            inline=False,
        )
        embed.add_field(
            name='📜 Queue & Controls',
            value=(
                '**Queue:** `queue`, `nowplaying` *(or `np`)*, `remove <position>`, `clear`, `shuffle`\n'
                '**Controls:** `loop song`, `loop queue`, `loop off`, `volume <1-100>`\n'
                'Example: `remove 2` • `volume 50` • `loop queue`'
            ),
            inline=False,
        )
        embed.add_field(
            name='🎶 Named Playlists',
            value=(
                '`playlist create <name>`, `playlist save <name>`, `playlist load <name>`, '
                '`playlist load <name> --replace`, `playlist add <name> <song/query>`, '
                '`playlist remove <name> <position>`, `playlist show <name>`, '
                '`playlist list`, `playlist delete <name>`'
            ),
            inline=False,
        )
        embed.add_field(
            name='🗂️ Legacy Playlist Commands (`&` prefix)',
            value=(
                '`&create_playlist`, `&delete_playlist`, `&add_to_playlist <song>`, '
                '`&show_playlist`, `&play_playlist [position]`'
            ),
            inline=False,
        )
        return embed

    embed = make_placard(
        '🛡️ Nexus Help — Page 4: Moderation, Games & Admin',
        'Moderation actions, automatic filters, server setup, and Truth & Dare games.',
        color=COLOR_WARNING,
        bot=bot,
        footer_text=footer_note,
        thumbnail=thumb,
    )
    embed.add_field(
        name='🔨 Moderation & Warnings',
        value=(
            '**`&kick @member <reason>`** *(Kick Members)* — Kick a member with a reason DM.\n'
            '**`&ban @member <reason>`** *(Ban Members)* — Ban a member with a reason DM.\n'
            '**`&unmute @member`** *(Moderate Members)* — Remove a Discord timeout.\n'
            '**`&warnings @member`** / **`&clearwarnings @member`** *(Manage Server)* — View or clear warnings.'
        ),
        inline=False,
    )
    embed.add_field(
        name='⚙️ AutoMod & Server Admin (Manage Server / Admin)',
        value=(
            '**`&automod`** — View settings • **`&automod on/off`** — Toggle AutoMod.\n'
            '**`&automod set <setting> <value>`** — Configure rules/thresholds.\n'
            '**`&automod log [#channel]`** — Set or disable audit log channel.\n'
            '**`&automod ignorechannel #channel`** / **`&automod ignorerole @role`** — Toggle exemptions.\n'
            '**`&add_banned_word <words...>`** / **`&remove_banned_word <words...>`** — Manage blocked words.\n'
            '**`&music`** / **`&music channel [#channel]`** / **`&music off`** — Configure music channel.\n'
            '**`&clear_chat`** *(Administrator)* — Clear non-pinned messages in configured AI/music cleanup channel.'
        ),
        inline=False,
    )
    embed.add_field(
        name='🎮 Games (Everyone)',
        value=(
            '**`&truth [category]`** / **`&dare [category]`**\n'
            'Categories: `easy`, `medium`, `hard`, `funny`, `romantic`, `dark`, `spicy`, `cringe`, `nsfw` '
            '*(NSFW channels only for `nsfw`)*.\n'
            'Example: `&truth funny` • `&dare dark`'
        ),
        inline=False,
    )
    return embed


def build_now_playing_placard(
    track,
    *,
    volume: float,
    loop_mode: str,
    format_duration_fn,
    paused: bool = False,
    queue_length: int = 0,
    status_note: str | None = None,
    bot=None,
) -> discord.Embed:
    """Build the interactive Now Playing placard for MusicPlayer."""
    status = 'Paused' if paused else 'Playing'
    title = '⏸️ Now Playing (Paused)' if paused else '🎵 Now Playing'
    embed = music_placard(
        title,
        f'**{track.title}**',
        bot=bot,
        thumbnail=getattr(track, 'thumbnail', None),
        url=getattr(track, 'source_url', None),
        footer_text=status_note or f'Status: {status} • React below to control playback',
    )
    if getattr(track, 'artist', None):
        embed.add_field(name='Artist / Channel', value=track.artist[:256], inline=True)
    embed.add_field(name='Duration', value=format_duration_fn(track.duration), inline=True)
    embed.add_field(name='Requested by', value=str(track.requester)[:256], inline=True)
    embed.add_field(name='Status', value=status, inline=True)
    embed.add_field(name='Volume', value=f'{int(round(volume * 100))}%', inline=True)
    embed.add_field(name='Loop', value=f'`{loop_mode}`', inline=True)
    if queue_length > 0:
        embed.add_field(name='Up Next', value=f'{queue_length} track(s) in queue', inline=False)
    return embed


def build_music_request_placard(
    query: str,
    *,
    requester,
    search_status: str,
    queue_position: str,
    playback_status: str,
    track=None,
    error_message: str | None = None,
    format_duration_fn=None,
    bot=None,
) -> discord.Embed:
    """Build the NEXUS — MUSIC REQUEST placard for direct plain-text song requests."""
    if error_message:
        description = f'Could not load **{query}**: {error_message}'
        color = COLOR_WARNING
        footer = 'Search failed • Try a more specific song name or &play'
    elif track is not None:
        dur = f' (`{format_duration_fn(track.duration)}`)' if format_duration_fn else ''
        description = f'**{track.title}**{dur}'
        color = COLOR_MUSIC
        footer = 'Music Request'
    else:
        description = f'🔎 Searching for **{query}**...'
        color = COLOR_MUSIC
        footer = 'Resolving track via music search'

    embed = music_placard(
        '🎵 NEXUS — MUSIC REQUEST',
        description,
        color=color,
        bot=bot,
        requester=requester,
        thumbnail=getattr(track, 'thumbnail', None) if track is not None else None,
        url=getattr(track, 'source_url', None) if track is not None else None,
        footer_text=footer,
    )
    req_name = getattr(requester, 'display_name', None) or str(requester)
    embed.add_field(name='Requested Song', value=query[:256], inline=True)
    embed.add_field(name='Requester', value=req_name[:256], inline=True)
    embed.add_field(name='Search Status', value=search_status[:256], inline=True)
    embed.add_field(name='Queue Position', value=queue_position[:256], inline=True)
    embed.add_field(name='Playback Status', value=playback_status[:256], inline=True)
    return embed


def build_queue_placard(
    current,
    upcoming: list,
    *,
    page: int,
    per_page: int = 10,
    loop_mode: str,
    volume: float,
    format_duration_fn,
    bot=None,
) -> tuple[discord.Embed, int]:
    """Build a paginated queue placard and return (embed, total_pages)."""
    total_pages = max(1, (len(upcoming) + per_page - 1) // per_page)
    page = max(1, min(total_pages, page))
    start = (page - 1) * per_page
    slice_items = upcoming[start:start + per_page]

    lines = []
    if current is not None:
        lines.append(
            f'**Now Playing:** **{current.title}** '
            f'(`{format_duration_fn(current.duration)}`) — *{current.requester}*\n'
        )
    if slice_items:
        lines.append('**Up Next:**')
        for offset, track in enumerate(slice_items, start=start + 1):
            lines.append(
                f'`{offset}.` **{track.title}** (`{format_duration_fn(track.duration)}`) — *{track.requester}*'
            )
    elif current is None:
        lines.append('Queue is empty.')
    else:
        lines.append('*No upcoming tracks in the queue.*')

    total_dur = sum(t.duration for t in upcoming if t.duration and t.duration > 0)
    footer = (
        f'Page {page}/{total_pages} • Upcoming: {len(upcoming)} • '
        f'Loop: {loop_mode} • Volume: {int(round(volume * 100))}%'
    )
    if total_dur > 0:
        footer += f' • Queue Duration: {format_duration_fn(total_dur)}'
    embed = music_placard('🎶 Music Queue', '\n'.join(lines), bot=bot, footer_text=footer)
    return embed, total_pages


def build_playlist_show_placard(
    meta: dict,
    *,
    page: int = 1,
    per_page: int = 10,
    format_duration_fn,
    bot=None,
) -> tuple[discord.Embed, int]:
    """Build a paginated playlist details placard and return (embed, total_pages)."""
    tracks = meta['tracks']
    total_pages = max(1, (len(tracks) + per_page - 1) // per_page)
    page = max(1, min(total_pages, page))
    start = (page - 1) * per_page
    slice_items = tracks[start:start + per_page]

    total_seconds = sum(t.duration for t in tracks if t.duration and t.duration > 0)
    lines = []
    for idx, track in enumerate(slice_items, start=start + 1):
        artist_part = f' — {track.artist}' if track.artist else ''
        lines.append(
            f'`{idx}.` **{track.title}**{artist_part} (`{format_duration_fn(track.duration)}`)'
        )
    body = '\n'.join(lines) if lines else '*This playlist is empty.*'

    updated_ts = meta.get('updated_at') or meta.get('created_at')
    footer = f'Page {page}/{total_pages} • {len(tracks)} track(s)'
    embed = music_placard(f'🎶 Playlist: {meta["name"]}', body, bot=bot, footer_text=footer)
    embed.add_field(name='Tracks', value=str(len(tracks)), inline=True)
    embed.add_field(
        name='Total Duration',
        value=format_duration_fn(total_seconds) if total_seconds > 0 else 'Unknown',
        inline=True,
    )
    embed.add_field(name='Owner', value=f'<@{meta["owner_id"]}>', inline=True)
    if updated_ts:
        embed.add_field(name='Last Updated', value=f'<t:{int(updated_ts)}:R>', inline=True)
    return embed, total_pages


def build_playlist_list_placard(
    items: list[dict],
    *,
    page: int = 1,
    per_page: int = 10,
    format_duration_fn,
    bot=None,
) -> tuple[discord.Embed, int]:
    """Build a paginated server playlist directory placard."""
    total_pages = max(1, (len(items) + per_page - 1) // per_page)
    page = max(1, min(total_pages, page))
    start = (page - 1) * per_page
    slice_items = items[start:start + per_page]

    if not slice_items:
        embed = music_placard(
            '📭 Server Playlists',
            'No playlists have been created in this server yet.\nCreate one with `playlist create <name>`.',
            bot=bot,
            footer_text='Page 1/1',
        )
        return embed, 1

    lines = []
    for idx, pl in enumerate(slice_items, start=start + 1):
        dur = format_duration_fn(pl['total_duration']) if pl['total_duration'] > 0 else '0:00'
        lines.append(
            f'`{idx}.` **{pl["name"]}** — {pl["track_count"]} track(s) ({dur}) • Owner: <@{pl["owner_id"]}>'
        )
    embed = music_placard(
        '🎶 Server Playlists',
        '\n'.join(lines),
        bot=bot,
        footer_text=f'Page {page}/{total_pages} • {len(items)} playlist(s)',
    )
    return embed, total_pages


@dataclass
class ReactionMenuSession:
    """State for an active reaction-controlled placard."""

    message_id: int
    guild_id: int
    channel_id: int
    emojis: tuple[str, ...]
    handler: object
    owner_id: int | None = None
    public: bool = False
    validator: object = None
    on_timeout: object = None
    timeout: float = 180.0
    kind: str = 'menu'
    state: dict = field(default_factory=dict)
    message: object = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    timer_handle: object = None
    closed: bool = False


class ReactionMenuManager:
    """Bounded registry of active reaction menus with automatic timeout cleanup."""

    def __init__(self, bot, *, capacity: int = MAX_SESSIONS):
        self.bot = bot
        self.capacity = capacity
        self.sessions: OrderedDict[int, ReactionMenuSession] = OrderedDict()

    def _schedule_timer(self, session: ReactionMenuSession):
        if session.timer_handle is not None:
            session.timer_handle.cancel()
            session.timer_handle = None
        if session.timeout <= 0:
            return
        try:
            loop = getattr(self.bot, 'loop', None) or asyncio.get_running_loop()
            session.timer_handle = loop.call_later(
                session.timeout,
                lambda mid=session.message_id: loop.create_task(self.expire(mid)),
            )
        except RuntimeError:
            session.timer_handle = None

    def register(
        self,
        message,
        *,
        guild_id: int,
        channel_id: int,
        emojis: tuple[str, ...],
        handler,
        owner_id: int | None = None,
        public: bool = False,
        validator=None,
        on_timeout=None,
        timeout: float = 180.0,
        kind: str = 'menu',
        state: dict | None = None,
    ) -> ReactionMenuSession:
        while len(self.sessions) >= self.capacity:
            old_id, old_session = self.sessions.popitem(last=False)
            old_session.closed = True
            if old_session.timer_handle is not None:
                old_session.timer_handle.cancel()

        existing = self.sessions.pop(message.id, None)
        if existing is not None:
            existing.closed = True
            if existing.timer_handle is not None:
                existing.timer_handle.cancel()

        session = ReactionMenuSession(
            message_id=message.id,
            guild_id=guild_id,
            channel_id=channel_id,
            emojis=tuple(emojis),
            handler=handler,
            owner_id=owner_id,
            public=public,
            validator=validator,
            on_timeout=on_timeout,
            timeout=timeout,
            kind=kind,
            state=state if state is not None else {},
            message=message,
        )
        self.sessions[message.id] = session
        self._schedule_timer(session)
        return session

    async def attach_reactions(self, message, emojis: tuple[str, ...]) -> None:
        """Add control emojis to a message gracefully, ignoring permission/deletion errors."""
        if message is None or not hasattr(message, 'add_reaction'):
            return
        for emoji in emojis:
            try:
                await message.add_reaction(emoji)
            except discord.NotFound:
                return
            except discord.Forbidden:
                return
            except discord.HTTPException as exc:
                log.warning('Could not add reaction %s to message %s: %s', emoji, message.id, exc)
                return

    async def _clear_reactions_safely(self, message, emojis: tuple[str, ...] = ()):
        if message is None:
            return
        if hasattr(message, 'clear_reactions'):
            try:
                await message.clear_reactions()
                return
            except (discord.Forbidden, discord.NotFound, discord.HTTPException):
                pass
        bot_user = getattr(self.bot, 'user', None)
        if bot_user is None or not hasattr(message, 'remove_reaction'):
            return
        for emoji in emojis:
            try:
                await message.remove_reaction(emoji, bot_user)
            except (discord.Forbidden, discord.NotFound, discord.HTTPException):
                break

    async def expire(self, message_id: int):
        session = self.sessions.get(message_id)
        if session is None:
            return
        async with session.lock:
            if session.closed:
                return
            session.closed = True
            self.sessions.pop(message_id, None)
            if session.timer_handle is not None:
                session.timer_handle.cancel()
                session.timer_handle = None
            if session.on_timeout is not None:
                try:
                    await session.on_timeout(session)
                except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                    pass
            await self._clear_reactions_safely(session.message, session.emojis)

    async def close(self, message_id: int, *, delete_message: bool = False, closed_embed=None):
        session = self.sessions.get(message_id)
        if session is None:
            return
        session.closed = True
        self.sessions.pop(message_id, None)
        if session.timer_handle is not None:
            session.timer_handle.cancel()
            session.timer_handle = None
        msg = session.message
        if msg is None:
            return
        if delete_message:
            try:
                await msg.delete()
                return
            except (discord.Forbidden, discord.NotFound, discord.HTTPException):
                pass
        await self._clear_reactions_safely(msg, session.emojis)
        if closed_embed is not None:
            try:
                await msg.edit(embed=closed_embed)
            except (discord.Forbidden, discord.NotFound, discord.HTTPException):
                pass

    def discard(self, message_id: int):
        """Remove a session silently (e.g., when its message is deleted)."""
        session = self.sessions.pop(message_id, None)
        if session is not None:
            session.closed = True
            if session.timer_handle is not None:
                session.timer_handle.cancel()
                session.timer_handle = None

    def close_all(self):
        for session in list(self.sessions.values()):
            session.closed = True
            if session.timer_handle is not None:
                session.timer_handle.cancel()
                session.timer_handle = None
        self.sessions.clear()

    async def handle_raw_reaction_add(self, payload) -> bool:
        bot_user = getattr(self.bot, 'user', None)
        if bot_user is not None and payload.user_id == bot_user.id:
            return False
        session = self.sessions.get(payload.message_id)
        if session is None:
            return False
        if payload.guild_id != session.guild_id or payload.channel_id != session.channel_id:
            return False
        emoji = str(payload.emoji)
        if emoji not in session.emojis:
            return False

        async with session.lock:
            if session.closed or self.sessions.get(payload.message_id) is not session:
                return False

            member = getattr(payload, 'member', None)
            if member is None:
                guild = self.bot.get_guild(payload.guild_id) if hasattr(self.bot, 'get_guild') else None
                if guild is not None:
                    member = guild.get_member(payload.user_id)
            if getattr(member, 'bot', False):
                return False

            authorized = True
            if not session.public and session.owner_id is not None and payload.user_id != session.owner_id:
                authorized = False
            elif session.validator is not None:
                authorized = bool(await session.validator(session, payload, member))

            # Try removing the user's reaction either way so controls stay clean.
            if session.message is not None and member is not None:
                try:
                    await session.message.remove_reaction(payload.emoji, member)
                except (discord.Forbidden, discord.NotFound, discord.HTTPException):
                    pass

            if not authorized:
                return False

            self._schedule_timer(session)
            try:
                await session.handler(session, emoji, payload, member)
            except discord.NotFound:
                self.discard(session.message_id)
                return False
            except (discord.Forbidden, discord.HTTPException) as exc:
                log.warning('Reaction handler failed on message %s: %s', session.message_id, exc)
            return True
