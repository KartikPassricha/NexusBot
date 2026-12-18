"""Deterministic moderation rules, independent of Discord and any AI provider."""
from collections import OrderedDict, deque
import re
import time
import unicodedata

INVITE = re.compile(r'(?<![\w.])(?:www\.)?(?:discord\.gg/|discord(?:app)?\.com/invite/)\S+', re.I)

def normalize(text):
    return ''.join(c for c in unicodedata.normalize('NFKC', text).casefold()
                   if unicodedata.category(c) != 'Cf')

def blocked_word(text, words):
    text = normalize(text)
    return any(re.search(r'(?<!\w)' + re.escape(normalize(w)) + r'(?!\w)', text)
               for w in words if w.strip())

class RuleEngine:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.recent = OrderedDict()

    def inspect(self, guild, user, content, mentions, everyone, cfg, *, edited=False):
        text = normalize(content)
        reasons = []
        if cfg['words'] and blocked_word(text, cfg['banned_words']):
            reasons.append('blocked word')
        if cfg['invites'] and INVITE.search(text):
            reasons.append('Discord invite')
        if cfg['mentions'] and (everyone or mentions >= cfg['mention_limit']):
            reasons.append('mass mentions')
        if not edited:
            now = self.clock()
            # Bounded cache; idle users expire on subsequent activity.
            while self.recent and now - next(iter(self.recent.values()))[-1][0] > 300:
                self.recent.popitem(last=False)
            key = (guild,user)
            events = self.recent.pop(key, deque(maxlen=100))
            events.append((now,text))
            self.recent[key] = events
            while len(self.recent) > 10000:
                self.recent.popitem(last=False)
            if cfg['spam'] and sum(now-t <= cfg['spam_window'] for t,_ in events) >= cfg['spam_limit']:
                reasons.append('message spam')
            if cfg['duplicates'] and text.strip() and sum(
                now-t <= cfg['duplicate_window'] and txt == text for t,txt in events
            ) >= cfg['duplicate_limit']:
                reasons.append('repeated message')
        return reasons
