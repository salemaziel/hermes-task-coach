"""Conversational routes. History capture uses Discord's separate wire format."""
from dataclasses import dataclass
import re
from types import MappingProxyType


@dataclass(frozen=True)
class Profile:
    pattern: str
    id_kind: str
    max_body: int
    history_adapter: bool = False
    reply_hint: str = '\n\nQuote-reply this message to answer.'

    def parse_destination(self, dest):
        match = re.fullmatch(self.pattern, dest)
        if not match:
            raise ValueError('destination must identify the exact channel or thread')
        return match[1], 'none'


PROFILES = MappingProxyType({
    'discord': Profile(r'discord:(.+)', 'snowflake', 1800, True, ''),
    'signal': Profile(r'signal:(\+[1-9][0-9]{6,14}|group:[A-Za-z0-9+/=_-]+)', 'timestamp', 7500),
    'phone': Profile(r'phone:(phone)', 'opaque', 4000),
})


def compare_ids(route, a, b):
    if a == b:
        return 0
    if PROFILES[route['platform']].id_kind == 'opaque' or not (a.isdecimal() and b.isdecimal()):
        return None
    return (int(a) > int(b)) - (int(a) < int(b))


def latest(rows):
    from .coaching import instant
    best = rows[0]
    for row in rows[1:]:
        a, b = row['receipt'], best['receipt']
        times = instant(a['delivered_at']), instant(b['delivered_at'])
        if times[0] > times[1] or (times[0] == times[1] and
                compare_ids(row['route'], a['message_id'], b['message_id']) == 1):
            best = row
    return best


def require_history(route):
    if route and not PROFILES[route['platform']].history_adapter:
        raise ValueError(f"history not available on {route['platform']}")
