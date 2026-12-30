from __future__ import annotations

import os
import time
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

import store_router as db
from cli_pairing import PairingError, PairingTable

CLI_SESSION_MAX_AGE = 86400 * 90
_LEGACY_CLI_TOKEN_LIFETIME = 86400 * 30


def _signed_in_at(user: dict) -> int:
    try:
        auth_time = int(user.get("auth_time") or 0)
    except (TypeError, ValueError):
        auth_time = 0
    if auth_time:
        return auth_time
    try:
        exp = int(user.get("exp") or 0)
    except (TypeError, ValueError):
        exp = 0
    return exp - _LEGACY_CLI_TOKEN_LIFETIME if exp else int(time.time())


class DevLoginRequest(BaseModel):
    email: str
    name: str = ""


class CliApproveRequest(BaseModel):
    code: str


def make_router(
    require_auth: Callable,
    *,
    make_cli_token: Callable[..., tuple[str, int]],
    get_local_dev_enabled: Callable[[], bool],
    get_auth_provider: Callable[[], str],
    pairing_table: PairingTable,
) -> APIRouter:
    for _name, _dep in (
        ("require_auth", require_auth),
        ("make_cli_token", make_cli_token),
        ("get_local_dev_enabled", get_local_dev_enabled),
        ("get_auth_provider", get_auth_provider),
    ):
        if not callable(_dep):
            raise TypeError(
                f"routers_auth.make_router: {_name} must be callable, "
                f"got {type(_dep).__name__} — pass a function, not a value."
            )

    if not isinstance(pairing_table, PairingTable):
        raise TypeError(
            "routers_auth.make_router: pairing_table must be a cli_pairing.PairingTable "
            f"(got {type(pairing_table).__name__}) — the CLI pairing codes must live in "
            "a store every server instance can see (ms-187 e-7488)."
        )

    router = APIRouter()

    @router.get("/api/auth/config")
    def auth_config():
        provider = get_auth_provider()
        if provider == "cognito":
            return {
                "provider": "cognito",
                "client_id": os.environ.get("BEACON_COGNITO_CLIENT_ID", ""),
                "cognito_domain": os.environ.get("BEACON_COGNITO_HOSTED_UI_DOMAIN", ""),
                "region": os.environ.get("AWS_REGION", "ap-northeast-1"),
                "local_dev": get_local_dev_enabled(),
            }
        return {
            "provider": "firebase",
            "client_id": os.environ.get("BEACON_OAUTH_CLIENT_ID", ""),
            "local_dev": get_local_dev_enabled(),
        }

    @router.post("/api/auth/dev-login")
    def dev_login(body: DevLoginRequest):
        if not get_local_dev_enabled():
            raise HTTPException(status_code=404, detail="Not found")
        email = (body.email or "").strip().lower()
        if not email:
            raise HTTPException(status_code=400, detail="email required")
        sub = f"dev:{email}"
        token, expiry = make_cli_token(sub, email)
        db.get_or_create_user(sub, email)
        name = (body.name or "").strip()
        if name:
            db.update_user(sub, {"display_name": name})
        return {"status": "ok", "id_token": token, "email": email, "token_expiry": expiry}

    @router.post("/api/auth/exchange-cli-token")
    def exchange_cli_token(user: dict = Depends(require_auth)):
        sub = user.get("sub", "")
        email = user.get("email", "")
        if not sub:
            raise HTTPException(status_code=400, detail="missing sub claim")
        signed_in_at = _signed_in_at(user)
        if int(time.time()) - signed_in_at > CLI_SESSION_MAX_AGE:
            raise HTTPException(
                status_code=401,
                detail="Sign-in is too old to renew; run `beacon auth login` again",
            )
        token, expiry = make_cli_token(sub, email, auth_time=signed_in_at)
        return {"status": "ok", "id_token": token, "email": email, "token_expiry": expiry}

    @router.post("/api/auth/cli-start")
    def cli_auth_start():
        try:
            code = pairing_table.start()
        except PairingError as e:
            raise HTTPException(status_code=e.status_code, detail=e.detail)
        return {
            "code": code,
            "expires_in": pairing_table.ttl_seconds,
            "url": f"https://beacon-ai.dev/cli-auth?code={code}",
        }

    @router.post("/api/auth/cli-approve")
    def cli_auth_approve(body: CliApproveRequest, user: dict = Depends(require_auth)):
        sub = user.get("sub", "")
        if not sub:
            raise HTTPException(status_code=400, detail="missing sub claim")
        try:
            return pairing_table.approve(body.code, sub=sub, email=user.get("email", ""))
        except PairingError as e:
            raise HTTPException(status_code=e.status_code, detail=e.detail)

    @router.get("/api/auth/cli-poll")
    def cli_auth_poll_get(code: str = ""):
        try:
            result = pairing_table.poll(code)
        except PairingError as e:
            raise HTTPException(status_code=e.status_code, detail=e.detail)
        if result["status"] != "approved":
            return {"status": "pending"}
        cli_token, token_expiry = make_cli_token(result["sub"], result["email"])
        return {
            "status": "approved",
            "email": result["email"],
            "id_token": cli_token,
            "token_expiry": token_expiry,
        }

    return router
