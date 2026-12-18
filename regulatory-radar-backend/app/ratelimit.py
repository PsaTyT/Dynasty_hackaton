# ratelimit.py — prostoj potokobezopasnyj limit popytok v pamyati processa
import threading
import time
from collections import defaultdict, deque

_lock = threading.Lock()
_events = defaultdict(deque)


def _sejchas() -> float:
    return time.monotonic()


def _chistka(ochered, window: int):
    granica = _sejchas() - window
    while ochered and ochered[0] < granica:
        ochered.popleft()


def blokirovan(klyuch: str, limit: int, window: int) -> bool:
    with _lock:
        q = _events.get(klyuch)
        if not q:
            return False
        _chistka(q, window)
        if not q:
            _events.pop(klyuch, None)
            return False
        return len(q) >= limit


def zapisat(klyuch: str, window: int):
    with _lock:
        q = _events[klyuch]
        _chistka(q, window)
        q.append(_sejchas())


def ochistit(klyuch: str):
    with _lock:
        _events.pop(klyuch, None)


def sbrosit_vse():
    with _lock:
        _events.clear()
