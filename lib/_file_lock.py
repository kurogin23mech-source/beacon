from __future__ import annotations

import errno
import os
import random
import sys
import time
from typing import IO


_LOCK_TOTAL_TIMEOUT_S = float(
    os.environ.get("BEACON_LOCK_TIMEOUT_S", "30")
)

_LOCK_BACKOFF_MIN_S = 0.001
_LOCK_BACKOFF_MAX_S = 0.05

_TRANSIENT_LOCK_ERRNOS = frozenset({
    errno.EDEADLK,
    errno.EAGAIN,
    errno.EACCES,
    errno.EINTR,
})


def _sleep_backoff(attempt: int) -> None:
    cap = min(_LOCK_BACKOFF_MAX_S, _LOCK_BACKOFF_MIN_S * (2 ** attempt))
    time.sleep(random.uniform(_LOCK_BACKOFF_MIN_S, cap))


def _retry_lock(acquire) -> None:
    deadline = time.monotonic() + _LOCK_TOTAL_TIMEOUT_S
    attempt = 0
    last_err: OSError | None = None
    while True:
        try:
            acquire()
            return
        except OSError as e:
            if e.errno not in _TRANSIENT_LOCK_ERRNOS:
                raise
            last_err = e
            if time.monotonic() >= deadline:
                raise
            _sleep_backoff(attempt)
            attempt += 1


if os.name == "posix":
    import fcntl as _fcntl

    def lock_shared(f: IO) -> None:
        _retry_lock(lambda: _fcntl.flock(f.fileno(), _fcntl.LOCK_SH))

    def lock_exclusive(f: IO) -> None:
        _retry_lock(lambda: _fcntl.flock(f.fileno(), _fcntl.LOCK_EX))

    def unlock(f: IO) -> None:
        try:
            _fcntl.flock(f.fileno(), _fcntl.LOCK_UN)
        except OSError as e:
            if e.errno == errno.EINTR:
                _fcntl.flock(f.fileno(), _fcntl.LOCK_UN)
            else:
                raise

elif os.name == "nt":
    import msvcrt as _msvcrt

    _LOCK_BYTES = 1
    _LOCK_OFFSET = 0

    def _try_acquire(f: IO) -> None:
        pos = f.tell()
        try:
            f.seek(_LOCK_OFFSET)
            _msvcrt.locking(f.fileno(), _msvcrt.LK_NBLCK, _LOCK_BYTES)
        finally:
            f.seek(pos)

    def lock_shared(f: IO) -> None:
        _retry_lock(lambda: _try_acquire(f))

    def lock_exclusive(f: IO) -> None:
        _retry_lock(lambda: _try_acquire(f))

    def unlock(f: IO) -> None:
        pos = f.tell()
        try:
            f.seek(_LOCK_OFFSET)
            _msvcrt.locking(f.fileno(), _msvcrt.LK_UNLCK, _LOCK_BYTES)
        finally:
            f.seek(pos)

else:
    _warned = False

    def _warn_once() -> None:
        global _warned
        if not _warned:
            sys.stderr.write(
                f"[beacon] WARNING: no file-lock implementation for os.name="
                f"{os.name!r}. Lost-update protection is disabled.\n"
            )
            _warned = True

    def lock_shared(f: IO) -> None:
        _warn_once()

    def lock_exclusive(f: IO) -> None:
        _warn_once()

    def unlock(f: IO) -> None:
        _warn_once()


__all__ = ["lock_shared", "lock_exclusive", "unlock"]
