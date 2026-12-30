from __future__ import annotations

import secrets
import time
from typing import Callable, Protocol

ENTITY = "cli_pairing"
TTL_SECONDS = 300

STATUS_PENDING = "pending"
STATUS_APPROVED = "approved"
STATUS_CONSUMED = "consumed"


class PairingError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class PairingPersistence(Protocol):
    def get(self, code: str) -> dict | None: ...

    def put(self, code: str, data: dict) -> None: ...


class StorePersistence:
    def __init__(self, store):
        for name in ("master_get", "master_put"):
            if not callable(getattr(store, name, None)):
                raise TypeError(
                    f"cli_pairing.StorePersistence: store に {name} がありません "
                    f"(store_router を渡してください)"
                )
        self._store = store

    def get(self, code: str) -> dict | None:
        return self._store.master_get(ENTITY, code)

    def put(self, code: str, data: dict) -> None:
        self._store.master_put(ENTITY, code, data)


def _new_code() -> str:
    return secrets.token_urlsafe(6)[:8].upper()


class PairingTable:
    def __init__(
        self,
        persistence: PairingPersistence,
        *,
        clock: Callable[[], float] = time.time,
        ttl_seconds: int = TTL_SECONDS,
        new_code: Callable[[], str] = _new_code,
    ):
        self._p = persistence
        self._clock = clock
        self._ttl = int(ttl_seconds)
        self._new_code = new_code

    @property
    def ttl_seconds(self) -> int:
        return self._ttl

    def _now(self) -> int:
        return int(self._clock())

    def _find(self, code: str) -> dict:
        code = (code or "").strip().upper()
        rec = self._p.get(code) if code else None
        if not rec:
            raise PairingError(404, "Invalid or expired code")
        if self._now() > int(rec.get("expires", 0)):
            raise PairingError(410, "Code expired")
        return rec

    def start(self) -> str:
        now = self._now()
        for _ in range(5):
            code = self._new_code()
            existing = self._p.get(code)
            if existing is None or now > int(existing.get("expires", 0)):
                self._p.put(code, {
                    "code": code,
                    "status": STATUS_PENDING,
                    "created_at": now,
                    "expires": now + self._ttl,
                })
                return code
        raise PairingError(503, "Could not allocate a pairing code; try again")

    def approve(self, code: str, *, sub: str, email: str) -> dict:
        rec = self._find(code)
        if rec.get("status") in (STATUS_APPROVED, STATUS_CONSUMED):
            if rec.get("sub") != sub:
                raise PairingError(409, "Code already approved by another account")
            return {"status": STATUS_APPROVED, "email": rec.get("email", "")}
        self._p.put(rec["code"], {
            **rec,
            "status": STATUS_APPROVED,
            "sub": sub,
            "email": email,
            "approved_at": self._now(),
        })
        return {"status": STATUS_APPROVED, "email": email}

    def poll(self, code: str) -> dict:
        rec = self._find(code)
        if rec.get("status") == STATUS_CONSUMED:
            raise PairingError(409, "Code already used (this login has completed)")
        if rec.get("status") != STATUS_APPROVED:
            return {"status": STATUS_PENDING}
        self._p.put(rec["code"], {**rec, "status": STATUS_CONSUMED, "consumed_at": self._now()})
        return {"status": STATUS_APPROVED, "sub": rec.get("sub", ""), "email": rec.get("email", "")}
