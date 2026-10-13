"""Identifiers for stored records: UUIDv7 (RFC 9562) as 32 lowercase hex characters.

The first 48 bits are the Unix time in milliseconds, so ids sort roughly by creation time and
keep B-tree inserts local. Uniqueness never depends on the clock: 62 bits are random in every
id. Within this process ids are also strictly increasing, even if the wall clock steps back,
because a 12-bit counter follows the timestamp (RFC 9562 §6.2, method 1). Nothing should rely
on that order across processes or restarts; use the stored timestamps and `seq` for ordering.
"""

import secrets
import threading
import time

_lock = threading.Lock()
_last_ms = 0
_counter = 0
_MS_MASK = (1 << 48) - 1


def new_id() -> str:
    global _last_ms, _counter
    with _lock:
        now_ms = time.time_ns() // 1_000_000
        if now_ms > _last_ms:
            # A random start leaves room to count up within the same millisecond.
            _last_ms, _counter = now_ms, secrets.randbits(11)
        else:
            _counter += 1
            if _counter > 0xFFF:  # 4096 ids in one millisecond: borrow the next one
                _last_ms, _counter = _last_ms + 1, secrets.randbits(11)
        value = (
            (_last_ms & _MS_MASK) << 80
            | 0x7 << 76  # version 7
            | _counter << 64
            | 0b10 << 62  # RFC 9562 variant
            | secrets.randbits(62)
        )
    return f"{value:032x}"
