"""Single-process SQLite settings and expiring strikes; no message text stored."""
import json
import sqlite3
from pathlib import Path

DEFAULTS = {
    'enabled': True, 'spam': True, 'duplicates': True, 'invites': True,
    'mentions': True, 'words': True, 'spam_limit': 6, 'spam_window': 10,
    'duplicate_limit': 3, 'duplicate_window': 30, 'mention_limit': 5,
    'warn_limit': 3, 'warn_hours': 24, 'timeout_minutes': 10,
    'log_channel': None, 'ignored_channels': [], 'ignored_roles': [],
    'banned_words': [], 'ai_enabled': False, 'ai_channel': None,
    'music_channel': None,
}

class Store:
    def __init__(self, path='data/nexus.sqlite3', legacy='data/banned_words.json'):
        if str(path) != ':memory:':
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.executescript('''
          CREATE TABLE IF NOT EXISTS settings (guild INTEGER PRIMARY KEY, value TEXT NOT NULL);
          CREATE TABLE IF NOT EXISTS strikes (
            guild INTEGER, user INTEGER, message INTEGER, created REAL,
            PRIMARY KEY (guild, message));
          CREATE INDEX IF NOT EXISTS strikes_user ON strikes(guild,user,created);
        ''')
        self.legacy = {}
        if legacy and Path(legacy).exists():
            self.legacy = json.loads(Path(legacy).read_text(encoding='utf-8'))
            if not isinstance(self.legacy, dict):
                raise ValueError('banned_words.json must contain a guild-to-word-list object')

    def settings(self, guild):
        cfg = json.loads(json.dumps(DEFAULTS))
        row = self.db.execute('SELECT value FROM settings WHERE guild=?', (guild,)).fetchone()
        if row:
            cfg.update(json.loads(row[0]))
        else:
            words = self.legacy.get(str(guild), [])
            cfg['banned_words'] = [w for w in words if isinstance(w, str)]
        return cfg

    def save(self, guild, cfg):
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO settings VALUES (?,?)', (guild, json.dumps(cfg)))

    def strike(self, guild, user, message, now, hours):
        with self.db:
            self.db.execute('DELETE FROM strikes WHERE guild=? AND created<?', (guild, now-hours*3600))
            cursor = self.db.execute('INSERT OR IGNORE INTO strikes VALUES (?,?,?,?)', (guild,user,message,now))
        return cursor.rowcount == 1, self.count(guild,user,now,hours)

    def count(self, guild, user, now, hours):
        return self.db.execute('SELECT COUNT(*) FROM strikes WHERE guild=? AND user=? AND created>=?',
                               (guild,user,now-hours*3600)).fetchone()[0]

    def clear(self, guild, user):
        with self.db:
            self.db.execute('DELETE FROM strikes WHERE guild=? AND user=?', (guild,user))

    def close(self):
        self.db.close()
