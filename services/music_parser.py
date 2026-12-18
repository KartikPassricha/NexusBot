"""Strict parser for prefix-free music commands and auto song queries."""
import re
from urllib.parse import urlparse

EXACT_NO_ARG_COMMANDS = frozenset({
    'skip',
    'pause',
    'resume',
    'stop',
    'queue',
    'nowplaying',
    'np',
    'clear',
    'shuffle',
    'join',
    'leave',
})

SINGLE_ARG_OPTIONAL_COMMANDS = frozenset({'remove', 'volume', 'loop'})

PLAYLIST_SUBCOMMANDS = frozenset({
    'create',
    'save',
    'load',
    'add',
    'remove',
    'show',
    'list',
    'delete',
})

LEGACY_MUSIC_COMMANDS = frozenset({
    'create_playlist',
    'delete_playlist',
    'add_to_playlist',
    'show_playlist',
    'play_playlist',
})

RESERVED_COMMAND_WORDS = (
    EXACT_NO_ARG_COMMANDS
    | SINGLE_ARG_OPTIONAL_COMMANDS
    | LEGACY_MUSIC_COMMANDS
    | frozenset({
        'play',
        'playing',
        'playlist',
        'help',
        'music',
        'automod',
        'chatclear',
        'clearwarnings',
        'add_banned_word',
        'remove_banned_word',
        'unmute',
        'warnings',
        'kick',
        'ban',
        'ping',
        'suggest',
    })
)

_MEDIA_URL_HOSTS = frozenset({
    'youtube.com',
    'www.youtube.com',
    'm.youtube.com',
    'music.youtube.com',
    'youtu.be',
    'www.youtu.be',
    'soundcloud.com',
    'www.soundcloud.com',
    'm.soundcloud.com',
    'on.soundcloud.com',
    'spotify.com',
    'open.spotify.com',
    'music.apple.com',
    'bandcamp.com',
})

_CONVO_STARTER_WORDS = frozenset({
    'hi',
    'hello',
    'hey',
    'hiya',
    'heya',
    'yo',
    'sup',
    'wassup',
    'whatsup',
    'greetings',
    'welcome',
    'gm',
    'gn',
    'bye',
    'goodbye',
    'cya',
    'thanks',
    'thank',
    'thx',
    'ty',
    'tysm',
    'sorry',
    'sry',
    'mb',
    'please',
    'pls',
    'plz',
    'ok',
    'okay',
    'yeah',
    'yea',
    'yep',
    'yup',
    'nah',
    'nope',
    'yes',
    'no',
    'maybe',
    'sure',
    'alright',
    'aight',
    'lol',
    'lmao',
    'lmfao',
    'rofl',
    'haha',
    'hahaha',
    'hehe',
    'omg',
    'wtf',
    'bruh',
    'bro',
    'idk',
    'idc',
    'ikr',
    'tbh',
    'ngl',
    'imo',
    'imho',
    'btw',
    'wait',
    'hold',
})

_TRAILING_CHAT_WORDS = frozenset({
    'everyone',
    'everybody',
    'guys',
    'folks',
    'fam',
    'chat',
    'bro',
    'bruh',
    'dude',
    'pls',
    'please',
    'lol',
    'lmao',
    'lmfao',
    'rofl',
    'tbh',
    'ngl',
    'idk',
    'imo',
    'haha',
    'hahaha',
    'hehe',
    'xd',
})

_CONVO_PATTERNS = (
    re.compile(
        r'^(?:good\s+(?:morning|afternoon|evening|night|day|job|luck|work)|'
        r'well\s+done|welcome\s+back|see\s+(?:ya|you)|talk\s+(?:soon|later)|'
        r'be\s+right\s+back|no\s+(?:problem|worries)|you(?:\'?re)?\s+welcome|'
        r'my\s+bad|all\s+good|sounds\s+good|makes\s+sense|fair\s+enough|'
        r'same\s+here|me\s+too|never\s+mind|one\s+(?:sec|second|minute|moment)|'
        r'wait\s+a\s+(?:sec|second|minute)|hold\s+(?:on|up))\b'
    ),
    re.compile(
        r'^(?:how\s+(?:are|is|was|were|do|did|can|could|r)|'
        r'what\s+(?:is|are|was|were|do|did|time)|what\'?s|'
        r'why\s+(?:is|are|was|were|do|did|won\'?t|wont)|'
        r'who\s+(?:is|are|was|were)|where\s+(?:is|are|was|were)|'
        r'can\s+(?:someone|anyone|anybody|you|i|we)|'
        r'could\s+(?:someone|anyone|you|i|we)|'
        r'would\s+(?:someone|anyone|you)|will\s+(?:you|someone|anyone)|'
        r'do\s+(?:you|u|they|we)|does\s+(?:anyone|anybody|this|it)|'
        r'did\s+(?:you|anyone|someone)|is\s+(?:anyone|anybody|there|this|it)|'
        r'are\s+(?:you|u|they|there)|have\s+(?:you|u|we|anyone))\b'
    ),
    re.compile(
        r'^(?:i|we|you|u|they|someone|anyone|everybody|everyone|nobody)\s+'
        r'(?:love|hate|like|prefer|enjoy|miss|am|was|were|are|think|thought|'
        r'feel|believe|know|knew|guess|hope|wish|mean|agree|disagree|said|'
        r'told|asked|want\s+to|need\s+to|have\s+to|going\s+to|gonna|'
        r'trying\s+to|tryna|listening|playing|watching|doing|leaving|'
        r'joining|heard|hear)\b'
    ),
    re.compile(
        r'^(?:i\'?m|im|i\'?ve|ive|i\'?d|you\'?re|youre|you\'?ve|we\'?re|'
        r'they\'?re|that\'?s|thats|it\'?s|there\'?s|here\'?s|don\'?t|dont|'
        r'can\'?t|cant|won\'?t|wont|didn\'?t|didnt|isn\'?t|isnt|aren\'?t|arent)\b'
    ),
    re.compile(
        r'^(?:good|great|nice|cool|amazing|awesome|sick|fire|mid|bad|'
        r'terrible|worst|favorite|favourite)\s+'
        r'(?:song|track|tune|beat|vibe|music|choice|pick|taste|one|job|work|bot)$'
    ),
    re.compile(
        r'^(?:the|this|my|your|our|that)\s+'
        r'(?:bot|music|audio|sound|song|track|queue|playlist|volume|vc|voice|'
        r'mic|stream|player|channel|server)\s+'
        r'(?:is|are|was|were|isn\'?t|isnt|sounds|stopped|broke|broken|'
        r'lagging|crashed|bugged|working|not|doesn\'?t|doesnt|won\'?t|wont)\b'
    ),
    re.compile(r'\b(?:help\s+(?:me|us|pls|please|here)|(?:love|like|hate|enjoy)\s+(?:this|that|the)\s+(?:song|track|music|bot|playlist|vibe))\b'),
)

_LEADING_WORD_RE = re.compile(r'^([A-Za-z]+)(?:\s+(.*))?$', re.DOTALL)
_TOKEN_STRIP_RE = re.compile(r"^[^\w']+|[^\w']+$")


def parse_prefix_free_command(content: str, *, prefix: str = '&') -> str | None:
    """Return normalized command text if content matches a supported prefix-free command.

    Returns None for ordinary conversation, prefixed messages, or unsupported commands.
    """
    text = content.strip()
    if not text or text.startswith(prefix):
        return None

    match = _LEADING_WORD_RE.match(text)
    if not match:
        return None

    cmd = match.group(1).lower()
    rest = (match.group(2) or '').strip()

    if cmd in EXACT_NO_ARG_COMMANDS:
        return cmd if not rest else None

    if cmd == 'play':
        return f'play {rest}'.strip()

    if cmd in SINGLE_ARG_OPTIONAL_COMMANDS:
        if not rest:
            return cmd
        tokens = rest.split()
        if len(tokens) == 1:
            arg = tokens[0].lower() if cmd == 'loop' else tokens[0]
            return f'{cmd} {arg}'
        return None

    if cmd == 'playlist':
        if not rest:
            return 'playlist'
        sub_match = _LEADING_WORD_RE.match(rest)
        if not sub_match:
            return None
        sub = sub_match.group(1).lower()
        sub_rest = (sub_match.group(2) or '').strip()
        if sub == 'help' and not sub_rest:
            return 'playlist'
        if sub in PLAYLIST_SUBCOMMANDS:
            return f'playlist {sub} {sub_rest}'.strip()
        return None

    return None


def _is_supported_media_url(text: str) -> bool:
    """Return True when text is a single URL pointing to a recognized music provider."""
    if ' ' in text or len(text) > 256:
        return False
    parsed = urlparse(text)
    if parsed.scheme not in {'http', 'https'} or not parsed.netloc:
        return False
    host = (parsed.hostname or '').lower()
    return host in _MEDIA_URL_HOSTS or host.endswith('.bandcamp.com')


def parse_auto_song_query(content: str, *, prefix: str = '&') -> str | None:
    """Return a validated music search query if content looks like a direct song request.

    Rejects prefixed commands, recognized prefix-free commands, ordinary chat,
    questions, mentions, code blocks, non-media URLs, and ambiguous single words.
    """
    if not content or '\n' in content or '\r' in content:
        return None
    text = content.strip()
    if not text:
        return None
    if parse_prefix_free_command(text, prefix=prefix) is not None:
        return None
    if text.startswith((prefix, '!', '/', '.', '?', '-', '<', '>', '@', '#', '`')):
        return None
    if any(marker in text for marker in ('<@', '<#', '<a:', '<:', '```', '@everyone', '@here')):
        return None

    lowered = text.lower()
    if 'http://' in lowered or 'https://' in lowered or 'www.' in lowered:
        return text if _is_supported_media_url(text) else None

    cleaned = ' '.join(text.split())
    if len(cleaned) > 100:
        return None
    if cleaned.endswith(('?', '¿', '...', '!!', '?!', '!?')):
        return None
    if '. ' in cleaned or '; ' in cleaned:
        return None
    if sum(1 for ch in cleaned if ch.isalpha()) < 3:
        return None

    words = cleaned.split()
    norm_words = [_TOKEN_STRIP_RE.sub('', w).lower() for w in words]
    norm_words = [w for w in norm_words if w]
    if not 2 <= len(norm_words) <= 8:
        return None

    if norm_words[0] in RESERVED_COMMAND_WORDS:
        return None
    if norm_words[0] in _CONVO_STARTER_WORDS:
        return None
    if norm_words[-1] in _TRAILING_CHAT_WORDS:
        return None

    normalized_phrase = cleaned.lower()
    for pattern in _CONVO_PATTERNS:
        if pattern.search(normalized_phrase):
            return None

    return cleaned
