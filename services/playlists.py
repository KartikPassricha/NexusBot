"""SQLite-backed named playlist storage and track metadata helpers."""
from dataclasses import dataclass
import sqlite3
import time

MAX_PLAYLIST_NAME_LEN = 64
MAX_PLAYLIST_TRACKS = 200
MAX_GUILD_PLAYLISTS = 100


class PlaylistError(Exception):
    """Base error for user-facing playlist failures."""


class PlaylistValidationError(PlaylistError):
    """Raised when playlist arguments or limits are invalid."""


class PlaylistNotFoundError(PlaylistError):
    """Raised when a named playlist does not exist in the guild."""


class PlaylistExistsError(PlaylistError):
    """Raised when creating or overwriting a conflicting playlist."""


class PlaylistPermissionError(PlaylistError):
    """Raised when a user lacks ownership or administrator rights."""


@dataclass
class Track:
    """Normalized track metadata stored in queues and playlists."""

    title: str
    query: str
    source_url: str = ''
    requester: str = 'Unknown'
    requester_id: int | None = None
    artist: str | None = None
    duration: int | None = None
    thumbnail: str | None = None
    stream_url: str | None = None
    extracted_at: float = 0.0

    def dedup_key(self) -> str:
        """Return a stable key to avoid loading duplicate tracks."""
        base = self.source_url.strip() or self.query.strip()
        return base.casefold()

    @classmethod
    def from_queue_item(cls, item) -> 'Track':
        """Normalize either a Track or a legacy (query, requester) tuple."""
        if isinstance(item, cls):
            return item
        if isinstance(item, tuple) and len(item) >= 2:
            query, requester = str(item[0]), str(item[1])
            return cls(title=query, query=query, requester=requester)
        raise TypeError(f'Unsupported queue item type: {type(item).__name__}')


def format_duration(seconds: int | float | None) -> str:
    """Format duration seconds as M:SS or H:MM:SS."""
    if seconds is None:
        return 'Unknown'
    try:
        total = int(seconds)
    except (TypeError, ValueError):
        return 'Unknown'
    if total < 0:
        return 'Unknown'
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f'{hours}:{minutes:02d}:{secs:02d}'
    return f'{minutes}:{secs:02d}'


def strip_wrapping_quotes(text: str) -> str:
    """Remove one matching pair of single or double quotes if present."""
    cleaned = text.strip()
    if len(cleaned) >= 2 and cleaned[0] == cleaned[-1] and cleaned[0] in {'"', "'"}:
        return cleaned[1:-1].strip()
    return cleaned


def normalize_playlist_name(name: str) -> tuple[str, str]:
    """Validate and return (display_name, casefolded_key)."""
    display = strip_wrapping_quotes(name)
    display = ' '.join(display.split())
    if not display:
        raise PlaylistValidationError('Provide a playlist name.')
    if len(display) > MAX_PLAYLIST_NAME_LEN:
        raise PlaylistValidationError(
            f'Playlist name must be at most {MAX_PLAYLIST_NAME_LEN} characters.'
        )
    if display.startswith('-'):
        raise PlaylistValidationError('Playlist name cannot start with `-`.')
    return display, display.casefold()


class PlaylistStore:
    """Manages guild-scoped named playlists inside the existing SQLite database."""

    def __init__(self, db: sqlite3.Connection):
        self.db = db
        self.db.executescript(
            '''
            CREATE TABLE IF NOT EXISTS playlists (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                guild INTEGER NOT NULL,
                name TEXT NOT NULL,
                name_key TEXT NOT NULL,
                owner_id INTEGER NOT NULL,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                UNIQUE (guild, name_key)
            );
            CREATE TABLE IF NOT EXISTS playlist_tracks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                playlist_id INTEGER NOT NULL,
                position INTEGER NOT NULL,
                title TEXT NOT NULL,
                artist TEXT,
                source_url TEXT NOT NULL,
                query TEXT NOT NULL,
                duration INTEGER,
                thumbnail TEXT,
                added_by INTEGER
            );
            CREATE INDEX IF NOT EXISTS playlist_tracks_order
                ON playlist_tracks(playlist_id, position);
            '''
        )

    def _row_to_meta(self, row) -> dict:
        return {
            'id': row[0],
            'guild': row[1],
            'name': row[2],
            'name_key': row[3],
            'owner_id': row[4],
            'created_at': row[5],
            'updated_at': row[6],
        }

    def _fetch_meta(self, guild_id: int, name: str) -> dict | None:
        _, key = normalize_playlist_name(name)
        row = self.db.execute(
            'SELECT id, guild, name, name_key, owner_id, created_at, updated_at '
            'FROM playlists WHERE guild=? AND name_key=?',
            (guild_id, key),
        ).fetchone()
        return self._row_to_meta(row) if row else None

    def _fetch_tracks(self, playlist_id: int) -> list[Track]:
        rows = self.db.execute(
            'SELECT title, artist, source_url, query, duration, thumbnail, added_by '
            'FROM playlist_tracks WHERE playlist_id=? ORDER BY position ASC',
            (playlist_id,),
        ).fetchall()
        return [
            Track(
                title=row[0],
                artist=row[1],
                source_url=row[2],
                query=row[3],
                duration=row[4],
                thumbnail=row[5],
                requester_id=row[6],
            )
            for row in rows
        ]

    def _ensure_owner_or_admin(self, meta: dict, actor_id: int, is_admin: bool):
        if not is_admin and meta['owner_id'] != actor_id:
            raise PlaylistPermissionError(
                f'Only the playlist owner (<@{meta["owner_id"]}>) or a server administrator can modify `{meta["name"]}`.'
            )

    def create(self, guild_id: int, name: str, owner_id: int) -> dict:
        """Create an empty named playlist for the guild."""
        display, key = normalize_playlist_name(name)
        existing = self._fetch_meta(guild_id, display)
        if existing is not None:
            raise PlaylistExistsError(
                f'Playlist `{existing["name"]}` already exists in this server.'
            )
        count = self.db.execute(
            'SELECT COUNT(*) FROM playlists WHERE guild=?', (guild_id,)
        ).fetchone()[0]
        if count >= MAX_GUILD_PLAYLISTS:
            raise PlaylistValidationError(
                f'This server reached the limit of {MAX_GUILD_PLAYLISTS} saved playlists.'
            )
        now = time.time()
        with self.db:
            cur = self.db.execute(
                'INSERT INTO playlists (guild, name, name_key, owner_id, created_at, updated_at) '
                'VALUES (?, ?, ?, ?, ?, ?)',
                (guild_id, display, key, owner_id, now, now),
            )
        return {
            'id': cur.lastrowid,
            'guild': guild_id,
            'name': display,
            'name_key': key,
            'owner_id': owner_id,
            'created_at': now,
            'updated_at': now,
        }

    def get(self, guild_id: int, name: str) -> dict:
        """Return playlist metadata and ordered tracks."""
        meta = self._fetch_meta(guild_id, name)
        if meta is None:
            display, _ = normalize_playlist_name(name)
            raise PlaylistNotFoundError(f'Playlist `{display}` does not exist.')
        meta['tracks'] = self._fetch_tracks(meta['id'])
        return meta

    def list_guild(self, guild_id: int) -> list[dict]:
        """List all playlists in a guild with track counts and total durations."""
        rows = self.db.execute(
            '''
            SELECT p.id, p.name, p.owner_id, p.created_at, p.updated_at,
                   COUNT(t.id), COALESCE(SUM(CASE WHEN t.duration > 0 THEN t.duration ELSE 0 END), 0)
            FROM playlists p
            LEFT JOIN playlist_tracks t ON t.playlist_id = p.id
            WHERE p.guild = ?
            GROUP BY p.id
            ORDER BY p.name_key ASC
            ''',
            (guild_id,),
        ).fetchall()
        return [
            {
                'id': row[0],
                'name': row[1],
                'owner_id': row[2],
                'created_at': row[3],
                'updated_at': row[4],
                'track_count': row[5],
                'total_duration': row[6],
            }
            for row in rows
        ]

    def save_queue(
        self,
        guild_id: int,
        name: str,
        actor_id: int,
        tracks: list[Track],
        *,
        is_admin: bool = False,
        replace: bool = False,
    ) -> tuple[dict, str]:
        """Save queue tracks into a new or owned playlist without storing stream URLs."""
        if not tracks:
            raise PlaylistValidationError('There are no tracks in the queue to save.')
        if len(tracks) > MAX_PLAYLIST_TRACKS:
            raise PlaylistValidationError(
                f'Playlists support at most {MAX_PLAYLIST_TRACKS} tracks.'
            )
        display, key = normalize_playlist_name(name)
        meta = self._fetch_meta(guild_id, display)
        now = time.time()
        if meta is None:
            count = self.db.execute(
                'SELECT COUNT(*) FROM playlists WHERE guild=?', (guild_id,)
            ).fetchone()[0]
            if count >= MAX_GUILD_PLAYLISTS:
                raise PlaylistValidationError(
                    f'This server reached the limit of {MAX_GUILD_PLAYLISTS} saved playlists.'
                )
            with self.db:
                cur = self.db.execute(
                    'INSERT INTO playlists (guild, name, name_key, owner_id, created_at, updated_at) '
                    'VALUES (?, ?, ?, ?, ?, ?)',
                    (guild_id, display, key, actor_id, now, now),
                )
                playlist_id = cur.lastrowid
                self._insert_tracks(playlist_id, tracks, actor_id)
            meta = self._fetch_meta(guild_id, display)
            return meta, 'created'

        self._ensure_owner_or_admin(meta, actor_id, is_admin)
        existing_count = self.db.execute(
            'SELECT COUNT(*) FROM playlist_tracks WHERE playlist_id=?', (meta['id'],)
        ).fetchone()[0]
        if existing_count > 0 and not replace:
            raise PlaylistExistsError(
                f'Playlist `{meta["name"]}` already has {existing_count} track(s). '
                f'Use `playlist save {meta["name"]} --replace` to overwrite it or choose another name.'
            )
        with self.db:
            self.db.execute('DELETE FROM playlist_tracks WHERE playlist_id=?', (meta['id'],))
            self._insert_tracks(meta['id'], tracks, actor_id)
            self.db.execute('UPDATE playlists SET updated_at=? WHERE id=?', (now, meta['id']))
        meta['updated_at'] = now
        return meta, ('replaced' if existing_count > 0 else 'filled')

    def _insert_tracks(self, playlist_id: int, tracks: list[Track], fallback_actor: int):
        rows = [
            (
                playlist_id,
                idx,
                track.title[:300],
                track.artist[:200] if track.artist else None,
                (track.source_url or track.query)[:1000],
                track.query[:1000],
                track.duration,
                track.thumbnail[:1000] if track.thumbnail else None,
                track.requester_id if track.requester_id is not None else fallback_actor,
            )
            for idx, track in enumerate(tracks, start=1)
        ]
        self.db.executemany(
            'INSERT INTO playlist_tracks '
            '(playlist_id, position, title, artist, source_url, query, duration, thumbnail, added_by) '
            'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
            rows,
        )

    def add_track(
        self,
        guild_id: int,
        name: str,
        actor_id: int,
        track: Track,
        *,
        is_admin: bool = False,
    ) -> tuple[dict, int]:
        """Append one track to an existing playlist after checking permissions."""
        meta = self.get(guild_id, name)
        self._ensure_owner_or_admin(meta, actor_id, is_admin)
        current_count = len(meta['tracks'])
        if current_count >= MAX_PLAYLIST_TRACKS:
            raise PlaylistValidationError(
                f'Playlist `{meta["name"]}` is full ({MAX_PLAYLIST_TRACKS} tracks max).'
            )
        new_pos = current_count + 1
        now = time.time()
        with self.db:
            self.db.execute(
                'INSERT INTO playlist_tracks '
                '(playlist_id, position, title, artist, source_url, query, duration, thumbnail, added_by) '
                'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                (
                    meta['id'],
                    new_pos,
                    track.title[:300],
                    track.artist[:200] if track.artist else None,
                    (track.source_url or track.query)[:1000],
                    track.query[:1000],
                    track.duration,
                    track.thumbnail[:1000] if track.thumbnail else None,
                    track.requester_id if track.requester_id is not None else actor_id,
                ),
            )
            self.db.execute('UPDATE playlists SET updated_at=? WHERE id=?', (now, meta['id']))
        return meta, new_pos

    def remove_track(
        self,
        guild_id: int,
        name: str,
        actor_id: int,
        position: int,
        *,
        is_admin: bool = False,
    ) -> tuple[dict, Track]:
        """Remove a 1-based track position from a playlist and re-index."""
        meta = self.get(guild_id, name)
        self._ensure_owner_or_admin(meta, actor_id, is_admin)
        tracks = meta['tracks']
        if not tracks:
            raise PlaylistValidationError(f'Playlist `{meta["name"]}` is empty.')
        if position < 1 or position > len(tracks):
            raise PlaylistValidationError(
                f'Invalid track position `{position}`. Choose between 1 and {len(tracks)}.'
            )
        removed = tracks.pop(position - 1)
        now = time.time()
        with self.db:
            self.db.execute('DELETE FROM playlist_tracks WHERE playlist_id=?', (meta['id'],))
            self._insert_tracks(meta['id'], tracks, meta['owner_id'])
            self.db.execute('UPDATE playlists SET updated_at=? WHERE id=?', (now, meta['id']))
        return meta, removed

    def delete(
        self,
        guild_id: int,
        name: str,
        actor_id: int,
        *,
        is_admin: bool = False,
    ) -> dict:
        """Delete a playlist after validating owner or administrator permission."""
        meta = self._fetch_meta(guild_id, name)
        if meta is None:
            display, _ = normalize_playlist_name(name)
            raise PlaylistNotFoundError(f'Playlist `{display}` does not exist.')
        self._ensure_owner_or_admin(meta, actor_id, is_admin)
        with self.db:
            self.db.execute('DELETE FROM playlist_tracks WHERE playlist_id=?', (meta['id'],))
            self.db.execute('DELETE FROM playlists WHERE id=?', (meta['id'],))
        return meta

    def match_name_and_rest(self, guild_id: int, raw_args: str) -> tuple[str, str] | None:
        """Match an unquoted multi-word playlist name prefix against guild playlists."""
        stripped = raw_args.strip()
        if not stripped:
            return None
        rows = self.db.execute(
            'SELECT name FROM playlists WHERE guild=?', (guild_id,)
        ).fetchall()
        folded_input = stripped.casefold()
        candidates = sorted((r[0] for r in rows), key=lambda n: len(n), reverse=True)
        for name in candidates:
            key = name.casefold()
            if folded_input.startswith(key) and (
                len(folded_input) == len(key) or folded_input[len(key)].isspace()
            ):
                rest = stripped[len(name):].strip()
                return name, rest
        return None
