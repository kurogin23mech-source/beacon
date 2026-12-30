from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac as _hmac
import json
import logging
import os
import sys
import threading
import time
import uuid
from typing import List, Optional

import _libpath

from fastapi import FastAPI, HTTPException, Depends, Query, Request, WebSocket, WebSocketDisconnect, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response, JSONResponse

import approved_actions as approved_actions_mod
import core
import idempotency as _idem
import org as org_mod
import principal as principal_mod
import machine_key as machine_key_mod
import disclosure as disclosure_mod
import master_projection
import master_adapter
import master_binding
import work_model
import sales_entities
import dm_gate as dm_gate_mod
import dm_consent as dm_consent_mod
import decision_event as decision_event_mod
import envelope as envelope_mod
import invitations as invitations_mod
import phantom_done_evidence as phantom_done_mod
import store_router as db
import operations
import redis_client
import tick_scheduler
import deadline
import occupation
import tick_health as tick_health_mod
import bus_liveness
import working_target

_last_tick_at: str = ""
_last_tick_report: dict = {}
_server_start_at: "datetime.datetime | None" = None

app = FastAPI(title="Beacon API", version="0.1.0", debug=False,
              docs_url=None, redoc_url=None, openapi_url=None)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


_server_logger = logging.getLogger("beacon.server")


@app.exception_handler(Exception)
async def _unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    _server_logger.exception(
        "Unhandled exception: method=%s path=%s", request.method, request.url.path
    )
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
    )


_audit_logger = logging.getLogger("beacon.audit")
_audit_logger.setLevel(logging.INFO)

if not _audit_logger.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(message)s"))
    _audit_logger.addHandler(_handler)
_audit_logger.propagate = False

_AUDIT_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

import re
_AUDIT_PATHS = re.compile(r"^/api/(?:projects/[^/]+|admin/|treks(?:$|/))")


def _extract_project_id(path: str) -> str:
    m = re.match(r"^/api/projects/([^/]+)", path)
    return m.group(1) if m else ""


_RESOURCE_SINGULAR = {
    "members": "member",
    "documents": "document",
    "milestones": "milestone",
    "entries": "entry",
    "retros": "retro",
}


def _derive_action(method: str, path: str) -> str:
    if "/admin/users" in path:
        return f"admin.user.{method.lower()}"
    if "/admin/projects" in path:
        return f"admin.project.{method.lower()}"
    if path.startswith("/api/treks"):
        return f"trek.{method.lower()}"
    for plural, singular in _RESOURCE_SINGULAR.items():
        if f"/{plural}" in path:
            return f"{singular}.{method.lower()}"
    if "/log" in path:
        return "project.log"
    if "/summary" in path:
        return "project.summary"
    return f"project.{method.lower()}"


def _extract_resource(path: str) -> str:
    if "/admin/users" in path:
        return "admin.user"
    if "/admin/projects" in path:
        return "admin.project"
    if path.startswith("/api/treks"):
        return "trek"
    for resource in ("members", "documents", "milestones", "entries", "retros", "log", "summary"):
        if f"/{resource}" in path:
            return resource
    return "project"


class AuditLogMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.method not in _AUDIT_METHODS or not _AUDIT_PATHS.match(request.url.path):
            return await call_next(request)

        request_ip = request.headers.get(
            "x-forwarded-for",
            request.client.host if request.client else "",
        )
        request_ua = request.headers.get("user-agent", "")
        operations.set_audit_context(ip=request_ip, user_agent=request_ua)

        start = time.time()
        response: Response = await call_next(request)
        elapsed_ms = int((time.time() - start) * 1000)

        user_id = getattr(request.state, "audit_user_id", "")
        email = getattr(request.state, "audit_email", "")
        if email:
            operations.set_audit_context(email=email)
        path = request.url.path

        log_entry = {
            "severity": "INFO",
            "type": "audit",
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "action": _derive_action(request.method, path),
            "resource": _extract_resource(path),
            "method": request.method,
            "path": path,
            "status": response.status_code,
            "user_id": user_id,
            "email": email,
            "project_id": _extract_project_id(path),
            "ip": request.headers.get("x-forwarded-for", request.client.host if request.client else ""),
            "user_agent": request.headers.get("user-agent", ""),
            "elapsed_ms": elapsed_ms,
        }
        _audit_logger.info(json.dumps(log_entry))
        return response


app.add_middleware(AuditLogMiddleware)


_RATE_LIMIT_ENABLED = os.environ.get("BEACON_RATE_LIMIT", "1") != "0"
_RATE_LIMIT_WINDOW = int(os.environ.get("BEACON_RATE_LIMIT_WINDOW_S", "60"))
_RATE_LIMIT_USER = int(os.environ.get("BEACON_RATE_LIMIT_USER_PER_WINDOW", "1200"))
_RATE_LIMIT_IP = int(os.environ.get("BEACON_RATE_LIMIT_IP_PER_WINDOW", "600"))

_RATE_LIMIT_EXEMPT_PREFIXES = ("/api/version", "/health", "/ws/")


def _rate_limit_exempt(path: str) -> bool:
    return any(path.startswith(p) for p in _RATE_LIMIT_EXEMPT_PREFIXES)


def _rate_limit_identity(request: Request) -> tuple[str, str]:
    if _auth_enabled:
        auth = request.headers.get("authorization", "")
        if auth.startswith("Bearer "):
            try:
                claims = _verify_id_token(auth[len("Bearer "):])
                sub = str(claims.get("sub") or "")
                if sub:
                    return sub, "user"
            except Exception:
                pass
    xff = request.headers.get("x-forwarded-for", "")
    ip = (xff.split(",")[0].strip() if xff
          else (request.client.host if request.client else "unknown"))
    return ip, "ip"


class RateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if not _RATE_LIMIT_ENABLED or _rate_limit_exempt(request.url.path):
            return await call_next(request)
        ident, scope = _rate_limit_identity(request)
        limit = _RATE_LIMIT_USER if scope == "user" else _RATE_LIMIT_IP
        count = redis_client.incr_fixed_window(f"{scope}:{ident}", _RATE_LIMIT_WINDOW)
        if count is not None and count > limit:
            return JSONResponse(
                status_code=429,
                content={"detail": "Too Many Requests"},
                headers={"Retry-After": str(_RATE_LIMIT_WINDOW)},
            )
        return await call_next(request)


app.add_middleware(RateLimitMiddleware)


_REQUEST_TIMEOUT = float(os.environ.get("BEACON_REQUEST_TIMEOUT_S", "30"))


class RequestTimeoutMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, timeout: float = _REQUEST_TIMEOUT):
        super().__init__(app)
        self._timeout = timeout

    async def dispatch(self, request: Request, call_next):
        if self._timeout <= 0:
            return await call_next(request)
        try:
            return await asyncio.wait_for(
                call_next(request), timeout=self._timeout
            )
        except asyncio.TimeoutError:
            _server_logger.warning(
                "Request timed out after %.1fs: method=%s path=%s",
                self._timeout,
                request.method,
                request.url.path,
            )
            return JSONResponse(
                status_code=504,
                content={
                    "detail": f"Request timed out after {self._timeout:.1f}s"
                },
            )


app.add_middleware(RequestTimeoutMiddleware)


_bearer_scheme = HTTPBearer(auto_error=False)

_auth_enabled = os.environ.get("BEACON_API_AUTH", "1") != "0"

_local_dev_enabled = os.environ.get("BEACON_LOCAL_DEV", "0") == "1"


_CLI_TOKEN_PREFIX = "bcli."
_CLI_TOKEN_LIFETIME = 86400 * 30


def _make_cli_token(sub: str, email: str, *, auth_time: int | None = None) -> tuple[str, int]:
    now = int(time.time())
    expiry = now + _CLI_TOKEN_LIFETIME
    payload = json.dumps(
        {"sub": sub, "email": email, "exp": expiry,
         "auth_time": int(auth_time) if auth_time else now},
        separators=(",", ":"),
    )
    payload_b64 = base64.urlsafe_b64encode(payload.encode()).decode().rstrip("=")
    secret = os.environ.get("BEACON_CLI_TOKEN_SECRET", "dev-secret-CHANGE-ME")
    sig = _hmac.new(secret.encode(), payload_b64.encode(), hashlib.sha256).hexdigest()
    return f"{_CLI_TOKEN_PREFIX}{payload_b64}.{sig}", expiry


def _verify_cli_token(token: str) -> dict | None:
    if not token.startswith(_CLI_TOKEN_PREFIX):
        return None
    try:
        rest = token[len(_CLI_TOKEN_PREFIX):]
        payload_b64, sig = rest.rsplit(".", 1)
        secret = os.environ.get("BEACON_CLI_TOKEN_SECRET", "dev-secret-CHANGE-ME")
        expected = _hmac.new(secret.encode(), payload_b64.encode(), hashlib.sha256).hexdigest()
        if not _hmac.compare_digest(sig, expected):
            return None
        padding = (4 - len(payload_b64) % 4) % 4
        payload = json.loads(base64.urlsafe_b64decode(payload_b64 + "=" * padding))
        if payload.get("exp", 0) < time.time():
            return None
        return payload
    except Exception:
        return None


_AUTH_PROVIDER = os.environ.get("BEACON_AUTH_PROVIDER", "firebase").lower()

_cognito_jwks_client = None


def _get_cognito_jwks_client():
    global _cognito_jwks_client
    if _cognito_jwks_client is not None:
        return _cognito_jwks_client
    user_pool_id = os.environ.get("BEACON_COGNITO_USER_POOL_ID", "")
    if not user_pool_id:
        raise HTTPException(
            status_code=500,
            detail="BEACON_AUTH_PROVIDER=cognito but BEACON_COGNITO_USER_POOL_ID is unset",
        )
    region = os.environ.get("AWS_REGION", "ap-northeast-1")
    import jwt as _jwt
    jwks_url = (
        f"https://cognito-idp.{region}.amazonaws.com/{user_pool_id}/.well-known/jwks.json"
    )
    _cognito_jwks_client = _jwt.PyJWKClient(jwks_url)
    return _cognito_jwks_client


def _verify_cognito_token(token: str) -> dict:
    user_pool_id = os.environ.get("BEACON_COGNITO_USER_POOL_ID", "")
    client_id = os.environ.get("BEACON_COGNITO_CLIENT_ID", "")
    region = os.environ.get("AWS_REGION", "ap-northeast-1")
    if not user_pool_id:
        raise HTTPException(
            status_code=500,
            detail="BEACON_AUTH_PROVIDER=cognito but BEACON_COGNITO_USER_POOL_ID is unset",
        )
    issuer = f"https://cognito-idp.{region}.amazonaws.com/{user_pool_id}"

    import jwt as _jwt
    try:
        jwks_client = _get_cognito_jwks_client()
        signing_key = jwks_client.get_signing_key_from_jwt(token).key
        unverified = _jwt.decode(
            token,
            signing_key,
            algorithms=["RS256"],
            issuer=issuer,
            options={"verify_aud": False},
        )
        token_use = unverified.get("token_use")
        if token_use == "id":
            if client_id:
                claims = _jwt.decode(
                    token,
                    signing_key,
                    algorithms=["RS256"],
                    issuer=issuer,
                    audience=client_id,
                )
            else:
                claims = unverified
        elif token_use == "access":
            if client_id and unverified.get("client_id") != client_id:
                raise HTTPException(
                    status_code=401,
                    detail="Invalid token: client_id mismatch",
                )
            claims = unverified
        else:
            raise HTTPException(
                status_code=401,
                detail=f"Invalid token_use: {token_use!r}",
            )
        if "email" not in claims:
            claims["email"] = ""
        return claims
    except _jwt.PyJWTError as e:
        raise HTTPException(status_code=401, detail=f"Invalid token: {e}")


_GOOGLE_CERTS_TIMEOUT_S = float(os.environ.get("BEACON_GOOGLE_CERTS_TIMEOUT_S", "5"))
_GOOGLE_CERTS_TTL_S = float(os.environ.get("BEACON_GOOGLE_CERTS_TTL_S", "3600"))
_GOOGLE_CERTS_URL = "https://www.googleapis.com/oauth2/v1/certs"
_GOOGLE_VALID_ISSUERS = frozenset(
    {"accounts.google.com", "https://accounts.google.com"}
)
_google_certs_cache: dict = {"certs": None, "fetched_at": 0.0}
_google_certs_lock = threading.Lock()


def _google_certs_cache_valid(force: bool, now: float) -> bool:
    return (
        not force
        and _google_certs_cache["certs"] is not None
        and (now - _google_certs_cache["fetched_at"]) < _GOOGLE_CERTS_TTL_S
    )


def _fetch_google_certs(force: bool = False) -> dict:
    from google.auth.transport import requests as google_requests

    cache = _google_certs_cache
    if _google_certs_cache_valid(force, time.monotonic()):
        return cache["certs"]

    with _google_certs_lock:
        if _google_certs_cache_valid(force, time.monotonic()):
            return cache["certs"]

        request = google_requests.Request()
        try:
            response = request(
                _GOOGLE_CERTS_URL,
                method="GET",
                timeout=_GOOGLE_CERTS_TIMEOUT_S,
            )
        except Exception as e:
            if cache["certs"] is not None:
                return cache["certs"]
            raise HTTPException(
                status_code=503, detail=f"Could not fetch Google certs: {e}"
            )
        if response.status != 200:
            if cache["certs"] is not None:
                return cache["certs"]
            raise HTTPException(
                status_code=503,
                detail=f"Could not fetch Google certs: HTTP {response.status}",
            )
        certs = json.loads(response.data.decode("utf-8"))
        cache["certs"] = certs
        cache["fetched_at"] = time.monotonic()
        return certs


def _is_kid_mismatch_error(err: ValueError) -> bool:
    msg = str(err).lower()
    return "not found" in msg or "kid" in msg


def _decode_with_retry(token: str, fetch_fn) -> dict:
    from google.auth import jwt as google_jwt

    certs = fetch_fn(False)
    try:
        return google_jwt.decode(token, certs=certs, audience=None)
    except ValueError as e:
        if not _is_kid_mismatch_error(e):
            raise
        certs = fetch_fn(True)
        return google_jwt.decode(token, certs=certs, audience=None)


def _check_issuer(claims: dict, valid_issuers) -> None:
    if claims.get("iss") not in valid_issuers:
        raise HTTPException(status_code=401, detail="Invalid token: wrong issuer")


def _verify_google_id_token(token: str) -> dict:
    try:
        claims = _decode_with_retry(token, _fetch_google_certs)
    except ValueError as e:
        raise HTTPException(status_code=401, detail=f"Invalid token: {e}")
    _check_issuer(claims, _GOOGLE_VALID_ISSUERS)
    return claims


def _verify_id_token(token: str) -> dict:
    claims = _verify_cli_token(token)
    if claims:
        return claims
    if _AUTH_PROVIDER == "cognito":
        return _verify_cognito_token(token)
    return _verify_google_id_token(token)


def _verify_machine_key(raw: str) -> dict:
    parsed = machine_key_mod.parse_token(raw)
    if parsed is None:
        raise HTTPException(status_code=401, detail="Invalid machine key format")
    project_id, key_id, _secret = parsed
    try:
        record = db.get_machine_key(project_id, key_id)
    except Exception:
        record = None
    verified = machine_key_mod.verify_token(raw, record)
    if verified is None:
        raise HTTPException(status_code=401, detail="Invalid or revoked machine key")
    return {
        "sub": f"machine:{project_id}:{key_id}",
        "email": "",
        "machine": True,
        "machine_key_id": key_id,
        "project_id": project_id,
        "label": verified.get("label", ""),
    }


_ENSURED_PERSONAL_ORGS: set[str] = set()


def _ensure_personal_org(user_id: str, email: str = "") -> None:
    if not user_id or user_id in _ENSURED_PERSONAL_ORGS:
        return
    try:
        org_id = org_mod.personal_org_id(user_id)
        if db.get_org(org_id) is None:
            import datetime
            now = datetime.datetime.now(datetime.timezone.utc).isoformat()
            db.save_org(org_id, org_mod.build_personal_org(user_id, email, now=now))
        _ENSURED_PERSONAL_ORGS.add(user_id)
    except Exception:
        pass


def _build_request_principal(claims: dict, *, focus: str | None = None,
                             agent_kind: str = principal_mod.AGENT_CLIENT) -> dict:
    uid = claims.get("sub", "") if claims else ""
    org_id = org_mod.personal_org_id(uid) if uid else ""
    return principal_mod.make_principal(
        uid, org_id, agent_kind=agent_kind, focus=focus)


def _user_participation(user_id: str) -> set[str]:
    if not user_id:
        return set()
    try:
        projs = db.list_projects(user_id) or []
    except Exception:
        return set()
    ids: set[str] = set()
    for p in projs:
        pid = p.get("project_id") or p.get("id")
        if pid:
            ids.add(pid)
    return ids


def _effective_scope_for(principal: dict) -> set[str]:
    participation = _user_participation((principal or {}).get("user_id", ""))
    return principal_mod.client_effective_scope(principal or {}, participation)


async def require_auth(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer_scheme),
) -> dict:
    if not _auth_enabled:
        request.state.audit_user_id = "dev"
        request.state.audit_email = "dev@local"
        dev_claims = {"sub": "dev", "email": "dev@local"}
        request.state.principal = _build_request_principal(dev_claims)
        return dev_claims
    if credentials is None:
        raise HTTPException(status_code=401, detail="Authorization header required")
    raw_token = credentials.credentials
    if machine_key_mod.looks_like_machine_key(raw_token):
        machine_claims = _verify_machine_key(raw_token)
        project_id = machine_claims["project_id"]
        request.state.audit_user_id = machine_claims["sub"]
        request.state.audit_email = ""
        request.state.principal = principal_mod.make_principal(
            machine_claims["sub"], "",
            agent_kind=principal_mod.AGENT_BACKEND,
            declared_scope=[project_id],
            focus=project_id,
        )
        request.state.machine = {
            "project_id": project_id,
            "key_id": machine_claims["machine_key_id"],
            "label": machine_claims["label"],
        }
        return machine_claims
    claims = _verify_id_token(credentials.credentials)
    user_id = claims.get("sub", "")
    email = claims.get("email", "")
    if user_id:
        db.get_or_create_user(user_id, email)
        _ensure_personal_org(user_id, email)
    request.state.audit_user_id = user_id
    request.state.audit_email = email
    request.state.principal = _build_request_principal(claims)
    return claims


def _require_admin(user: dict) -> None:
    if not _auth_enabled:
        return
    user_data = db.get_user(user.get("sub", ""))
    if not user_data or user_data.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")


def _is_member(data: dict, uid: str) -> bool:
    if not uid:
        return False
    if data.get("owner") == uid:
        return True
    return any(m.get("user_id") == uid for m in data.get("members", []) or [])


def _get_role(data: dict, user: dict) -> str:
    if not _auth_enabled:
        return "owner"
    uid = user.get("sub", "")
    if data.get("owner") == uid:
        return "owner"
    for m in data.get("members", []):
        if m.get("user_id") == uid:
            return m.get("role", "viewer")
    return ""


def _require_project_role(
    project_id: str,
    user: dict | None,
    *,
    allowed: tuple[str, ...] = ("owner", "editor", "viewer"),
    hydrate_milestones: bool = True,
) -> tuple[dict, str]:
    try:
        if hydrate_milestones:
            data = operations.load_project_consistent(project_id)
        else:
            data = operations.load_project_meta_only(project_id)
    except LookupError:
        raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found")
    if not _auth_enabled or user is None:
        return data, ("owner" if not _auth_enabled else "")
    role = _get_role(data, user)
    if not role or role not in allowed:
        raise HTTPException(status_code=403, detail="Access denied")
    return data, role


def _load(project_id: str, user: dict | None = None) -> dict:
    if user is None:
        try:
            return operations.load_project_consistent(project_id)
        except LookupError:
            raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found")
    data, _role = _require_project_role(project_id, user)
    return data


def _load_meta_only(project_id: str, user: dict | None = None) -> dict:
    if user is None:
        try:
            return operations.load_project_meta_only(project_id)
        except LookupError:
            raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found")
    data, _role = _require_project_role(project_id, user, hydrate_milestones=False)
    return data


def _require_write(data: dict, user: dict) -> None:
    role = _get_role(data, user)
    if role not in ("owner", "editor"):
        raise HTTPException(status_code=403, detail="Write access required (editor or owner)")


def _require_owner(data: dict, user: dict) -> None:
    role = _get_role(data, user)
    if role != "owner":
        raise HTTPException(status_code=403, detail="Owner access required")


def _save(project_id: str, data: dict) -> None:
    org_mod.stamp_project_org(data)
    core.validate_project(data)
    db.save_project(project_id, data)


def _resolve_author(user: dict) -> dict:
    uid = (user.get("sub") or "").strip()
    email = (user.get("email") or "").strip()
    display_name = ""
    if uid:
        try:
            udata = db.get_user(uid)
            if udata:
                display_name = (udata.get("display_name") or "").strip()
                if not email:
                    email = (udata.get("email") or "").strip()
        except Exception:
            pass
    author: dict = {}
    if uid:
        author["user_id"] = uid
    if email:
        author["email"] = email
    if display_name:
        author["display_name"] = display_name
    return author


_BUS_DELIVERY_MODES = {"auto-execute", "propose-to-ai", "notify-user-only"}
_BUS_DELIVERY_DEFAULT = "propose-to-ai"


class _FirestoreNonceStore(envelope_mod.NonceStore):
    def check_and_record(self, project_id: str, nonce: str) -> bool:
        import datetime
        expires = (datetime.datetime.now(datetime.timezone.utc)
                   + datetime.timedelta(seconds=envelope_mod.NONCE_TTL_SECONDS))
        return db.check_and_record_bus_nonce(
            project_id, nonce,
            expires.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        )


def _envelope_nonce_store() -> envelope_mod.NonceStore:
    return _FirestoreNonceStore()


def _envelope_parent_lookup() -> envelope_mod.ParentLookup:
    return envelope_mod.FunctionParentLookup(db.find_bus_event)


class BusEventCreate(BaseModel):
    channel: str
    sender_session_id: str = ""
    payload: dict = {}
    delivery: str = _BUS_DELIVERY_DEFAULT
    envelope: Optional[dict] = None
    requested_action: Optional[str] = None
    context: str = ""
    rationale: str = ""
    client_event_id: str = ""
    is_retry: bool = False


def _session_is_live(s: dict, cutoff_iso: str) -> bool:
    if bool(s.get("shutdown", False)):
        return False
    la = s.get("last_active", "")
    return bool(la) and la >= cutoff_iso


def require_envelope_for_action(action_name: str):
    async def dep(
        project_id: str,
        request: Request,
        user: dict = Depends(require_auth),
    ):
        envelope_raw = request.headers.get("X-Beacon-Envelope")
        if not envelope_raw:
            raise HTTPException(
                status_code=403,
                detail={
                    "error": "envelope_required",
                    "reason": (
                        f"action '{action_name}' requires a verified envelope"
                    ),
                    "header": "X-Beacon-Envelope",
                },
            )
        try:
            try:
                envelope = json.loads(
                    base64.b64decode(envelope_raw).decode("utf-8")
                )
            except Exception:
                envelope = json.loads(envelope_raw)
        except Exception as exc:
            raise HTTPException(
                status_code=403,
                detail={
                    "error": "envelope_malformed",
                    "reason": str(exc),
                },
            )
        if not isinstance(envelope, dict):
            raise HTTPException(
                status_code=403,
                detail={
                    "error": "envelope_malformed",
                    "reason": "envelope must decode to a JSON object",
                },
            )
        verify_result = envelope_mod.verify(
            envelope,
            project_id=project_id,
            payload={"action": action_name},
            requested_action=action_name,
            nonce_store=_envelope_nonce_store(),
            parent_lookup=_envelope_parent_lookup(),
            sender_session_id=None,
        )
        if verify_result.rejection_reason is not None:
            raise HTTPException(
                status_code=403,
                detail={
                    "error": "envelope_verify_rejected",
                    "reason": verify_result.rejection_reason,
                    "steps": verify_result.steps,
                },
            )
        approved = envelope.get("actions_authorized") or []
        if not approved_actions_mod.matches(approved, action_name):
            raise HTTPException(
                status_code=403,
                detail={
                    "error": "envelope_action_not_authorized",
                    "reason": (
                        f"action '{action_name}' not in "
                        f"envelope.actions_authorized"
                    ),
                    "approved_actions": approved,
                },
            )
        return {"envelope": envelope, "verify_result": verify_result}

    return dep


def _load_org_for_member(org_id: str, user: dict) -> dict:
    doc = db.get_org(org_id)
    if doc is None:
        raise HTTPException(status_code=404, detail="org not found")
    if _auth_enabled and not org_mod.is_org_member(doc, user.get("sub", "")):
        raise HTTPException(status_code=404, detail="org not found")
    return doc


_POLL_HEALTH_MIN_WINDOW_S = 30
_POLL_HEALTH_DEFAULT_INTERVAL_MS = 2000
_POLL_HEALTH_INTERVAL_MULTIPLIER = 2

_ATTENTIVE_HEARTBEAT_MAX_AGE_S = int(
    os.environ.get("BEACON_ATTENTIVE_MAX_AGE_S", "300") or "300")

_STATE_DECL_GRACE_S = int(
    os.environ.get("BEACON_STATE_DECL_GRACE_S", "300") or "300")


def _heartbeat_is_fresh(last_heartbeat_at: str, now_dt) -> Optional[bool]:
    if not last_heartbeat_at:
        return None
    import datetime
    try:
        hb = datetime.datetime.fromisoformat(
            last_heartbeat_at.replace("Z", "+00:00"))
        if hb.tzinfo is None:
            hb = hb.replace(tzinfo=datetime.timezone.utc)
    except (ValueError, AttributeError):
        return None
    return (now_dt - hb).total_seconds() <= _ATTENTIVE_HEARTBEAT_MAX_AGE_S


def _compute_poll_health(session: dict, now_dt) -> dict:
    import datetime
    last_poll = session.get("last_poll_at", "")
    interval_ms = session.get("poll_interval_ms") or _POLL_HEALTH_DEFAULT_INTERVAL_MS
    shutdown = bool(session.get("shutdown", False))

    if not last_poll:
        return {
            "last_poll_at": "",
            "poll_interval_ms": None,
            "shutdown": False,
            "healthy": None,
            "age_seconds": None,
        }

    threshold = max(
        _POLL_HEALTH_MIN_WINDOW_S,
        (_POLL_HEALTH_INTERVAL_MULTIPLIER * int(interval_ms)) // 1000,
    )

    age_seconds: Optional[float] = None
    healthy = False
    try:
        parsed = datetime.datetime.fromisoformat(last_poll.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=datetime.timezone.utc)
        age_seconds = (now_dt - parsed).total_seconds()
        healthy = (not shutdown) and (age_seconds <= threshold)
    except (ValueError, TypeError):
        return {
            "last_poll_at": last_poll,
            "poll_interval_ms": int(interval_ms),
            "shutdown": shutdown,
            "healthy": None,
            "age_seconds": None,
        }

    return {
        "last_poll_at": last_poll,
        "poll_interval_ms": int(interval_ms),
        "shutdown": shutdown,
        "healthy": healthy,
        "age_seconds": round(age_seconds, 3) if age_seconds is not None else None,
    }


_DRAINING_SCAN_LIMIT = int(
    os.environ.get("BEACON_BUS_DRAINING_SCAN_LIMIT", "400") or "400")

_WS_ZOMBIE_POLL_AGE_S = int(
    os.environ.get("BEACON_WS_ZOMBIE_POLL_AGE_S", "1800") or "1800")

_WS_ZOMBIE_NO_HISTORY_AGE_S = int(
    os.environ.get("BEACON_WS_ZOMBIE_NO_HISTORY_AGE_S", "10800") or "10800")

_RUNNING_DECL_STALE_AGE_S = int(
    os.environ.get("BEACON_RUNNING_DECL_STALE_AGE_S", "1800") or "1800")

_FAIL_OPEN_THRESHOLDS = (
    ("BEACON_WS_ZOMBIE_POLL_AGE_S", _WS_ZOMBIE_POLL_AGE_S),
    ("BEACON_WS_ZOMBIE_NO_HISTORY_AGE_S", _WS_ZOMBIE_NO_HISTORY_AGE_S),
    ("BEACON_RUNNING_DECL_STALE_AGE_S", _RUNNING_DECL_STALE_AGE_S),
)
for _name, _val in _FAIL_OPEN_THRESHOLDS:
    if _val <= 0:
        print(
            f"WARNING: {_name}={_val} (<= 0) — zombie-WS liveness guard is DISABLED. "
            "A dead session that keeps pinging will stay live=true. "
            "Set a positive number of seconds to re-enable.",
            file=sys.stderr,
        )



def _oldest_unread_addressed_created_at(project_id: str, recipient_sid: str,
                                        now_dt) -> str:
    if not recipient_sid:
        return ""
    cursor = db.get_bus_cursor(project_id, recipient_sid) or {}
    since = str(cursor.get("last_seen_at", "") or "")
    batch = db.list_bus_events(
        project_id, since=since, channel="", limit=_DRAINING_SCAN_LIMIT) or []
    for e in batch:
        if not _bus_event_addressed_to(e, recipient_sid, ""):
            continue
        if bus_liveness.delivered_to_recipient(e, recipient_sid):
            continue
        return str(e.get("created_at") or "")
    return ""


def _stamp_session_liveness(session: dict, project_id: str,
                            now_dt) -> Optional[bool]:
    session["poll_health"] = _compute_poll_health(session, now_dt)
    session["bridge"] = bool(session.get("last_poll_at"))
    sid = session.get("session_id") or ""
    ws_live = redis_client.ws_session_live(project_id, sid) if sid else None
    session["ws_live"] = ws_live
    poll_healthy = session["poll_health"].get("healthy") is True
    live = (ws_live is True) or poll_healthy
    if live:
        _suppressed = bus_liveness.ws_only_liveness_suppression(
            ws_live=ws_live,
            poll_healthy=poll_healthy,
            has_poll_history=session["bridge"],
            evidence_ages_seconds=(
                session["poll_health"].get("age_seconds"),
                bus_liveness.iso_age_seconds(session.get("last_heartbeat_at"), now_dt),
                bus_liveness.iso_age_seconds(session.get("last_active"), now_dt),
            ),
            max_age_seconds=_WS_ZOMBIE_POLL_AGE_S,
            max_age_seconds_no_history=_WS_ZOMBIE_NO_HISTORY_AGE_S,
            session_age_seconds=bus_liveness.iso_age_seconds(
                session.get("created_at"), now_dt),
        )
        if _suppressed:
            live = False
            session["live_suppressed_reason"] = _suppressed
    session["live"] = live
    session["heartbeat_fresh"] = _heartbeat_is_fresh(
        str(session.get("last_heartbeat_at") or ""), now_dt)
    draining: Optional[bool] = None
    if session["live"] and os.environ.get("BEACON_BUS_NO_DRAINING_CHECK", "") != "1":
        try:
            oldest = _oldest_unread_addressed_created_at(project_id, sid, now_dt)
            draining = bus_liveness.derive_draining(
                oldest, now_dt, _ATTENTIVE_HEARTBEAT_MAX_AGE_S)
        except Exception:
            draining = None
    session["reachable"] = bus_liveness.is_reachable(session["live"], draining)

    declared_state = session.get("declared_state") or ""
    declared_at = session.get("declared_at") or ""
    state, state_origin = bus_liveness.derive_state_with_origin(
        declared_state, declared_at, session["live"], now_dt, _STATE_DECL_GRACE_S,
        running_stale_after_seconds=_RUNNING_DECL_STALE_AGE_S)
    session["state"] = state
    session["state_origin"] = state_origin
    if state == declared_state and declared_state:
        session["state_since"] = (session.get("state_since") or declared_at
                                  or session.get("last_poll_at") or "")
    else:
        session["state_since"] = (declared_at or session.get("last_poll_at")
                                  or session.get("last_active") or "")

    intent = session.get("intent") if isinstance(session.get("intent"), dict) else {}
    git = session.get("git") if isinstance(session.get("git"), dict) else {}
    focus = session.get("focus") if isinstance(session.get("focus"), dict) else {}
    actor = session.get("actor") if isinstance(session.get("actor"), dict) else {}
    session["working_target"] = working_target.derive_working_target(
        intent.get("working_target"),
        branch=str(git.get("branch") or ""),
        cwd=str(session.get("cwd") or ""),
        fork_json=None,
        focus_milestone=focus.get("milestone"),
        project={"kind": "project", "id": project_id,
                 "label": session.get("project_name") or project_id},
    )
    session["activity"] = working_target.derive_activity(
        intent.get("text"), head_subject=str(git.get("head_subject") or ""),
        state=state, state_detail=str(session.get("state_detail") or ""))
    session["activity_kind"] = working_target.derive_activity_kind(
        intent.get("text"), state=state)
    session["user_id"] = (actor.get("user_id") or actor.get("email") or "")
    return draining


def _classify_recipient_send_delivery(project_id: str, recipient_sid: str,
                                      now_dt) -> Optional[str]:
    if os.environ.get("BEACON_BUS_NO_DRAINING_CHECK", "") == "1":
        return None
    sessions = db.list_sessions(project_id) or []
    row = next((s for s in sessions
                if s.get("session_id") == recipient_sid), None)
    if row is None:
        return None
    draining = _stamp_session_liveness(row, project_id, now_dt)
    return bus_liveness.classify_send_delivery(row.get("live"), draining)


def _resolve_bus_event_user_ids(
    project_id: str,
    sender_session_id: str,
    payload: dict | None,
) -> tuple[str, str]:
    if not sender_session_id and not (isinstance(payload, dict) and payload.get("recipient_session_id")):
        return ("", "")
    recipient_sid = ""
    if isinstance(payload, dict):
        recipient_sid = str(payload.get("recipient_session_id") or "")
    sender_uid = ""
    receiver_uid = ""
    try:
        sessions = db.list_sessions(project_id)
    except Exception:
        return ("", "")
    for s in sessions:
        sid = s.get("session_id") or ""
        if sender_session_id and sid == sender_session_id:
            sender_uid = str(s.get("user_id") or "")
        if recipient_sid and sid == recipient_sid:
            receiver_uid = str(s.get("user_id") or "")
        if (not sender_session_id or sender_uid) and (
            not recipient_sid or receiver_uid
        ):
            break
    return (sender_uid, receiver_uid)


_DEDUP_LOOKBACK_MINUTES = 30
_DEDUP_LOOKBACK_LIMIT = 500


def _find_bus_event_by_client_id(
    project_id: str, client_event_id: str, channel: str = "",
) -> dict | None:
    if not client_event_id:
        return None
    _direct = getattr(db, "find_bus_event_by_client_id", None)
    if _direct is not None:
        try:
            return _direct(project_id, client_event_id, channel=channel)
        except Exception:
            return None
    import datetime as _dt
    _since = (_dt.datetime.now(_dt.timezone.utc)
              - _dt.timedelta(minutes=_DEDUP_LOOKBACK_MINUTES)
              ).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    try:
        recent = db.list_bus_events(project_id, since=_since, channel=channel,
                                    limit=_DEDUP_LOOKBACK_LIMIT)
    except Exception:
        return None
    for ev in recent:
        if str(ev.get("client_event_id") or "") == client_event_id:
            return ev
    return None


@app.post("/api/projects/{project_id}/bus")
async def post_bus_event(
    project_id: str,
    body: BusEventCreate,
    user: dict = Depends(require_auth),
):
    import datetime
    _load(project_id, user)
    requested_delivery = (
        body.delivery if body.delivery in _BUS_DELIVERY_MODES
        else _BUS_DELIVERY_DEFAULT
    )

    verify_result = envelope_mod.verify(
        body.envelope,
        project_id=project_id,
        payload=body.payload,
        requested_action=body.requested_action,
        nonce_store=_envelope_nonce_store(),
        parent_lookup=_envelope_parent_lookup(),
        sender_session_id=body.sender_session_id,
    )

    rejected = verify_result.rejection_reason is not None

    t5_payload_conforms = envelope_mod.validate_t5_payload(
        body.payload if isinstance(body.payload, dict) else {}
    ) is None
    effective_delivery = envelope_mod.decide_delivery(
        envelope=body.envelope,
        effective_tier=verify_result.effective_tier,
        requested_action=body.requested_action,
        requested_delivery=requested_delivery,
        t5_payload_conforms=t5_payload_conforms,
    )

    audit_record = {
        "received_at": datetime.datetime.now(datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%S.%fZ"
        ),
        "envelope": _envelope_audit_view(body.envelope),
        "verify": verify_result.to_audit_dict(),
        "requested_action": body.requested_action,
        "requested_delivery": requested_delivery,
        "effective_delivery": effective_delivery if not rejected else None,
        "sender_session_id": body.sender_session_id,
        "channel": body.channel,
        "rejected": rejected,
        "event_id": None,
    }

    if rejected:
        db.append_bus_audit(project_id, audit_record)
        raise HTTPException(
            status_code=403,
            detail={
                "error": "envelope_verify_rejected",
                "reason": verify_result.rejection_reason,
                "steps": verify_result.steps,
            },
        )

    if body.is_retry and not body.client_event_id:
        db.append_bus_audit(project_id, audit_record)
        raise HTTPException(
            status_code=422,
            detail={
                "error": "is_retry_requires_client_event_id",
                "reason": "is_retry=true was sent without client_event_id; "
                          "resend with the same client_event_id used on the "
                          "first attempt so the server can dedup.",
            },
        )

    if body.client_event_id and body.is_retry:
        _dup = _find_bus_event_by_client_id(
            project_id, body.client_event_id, channel=body.channel,
        )
        if _dup is not None:
            if (_dup.get("payload") or {}) != (body.payload or {}):
                db.append_bus_audit(project_id, audit_record)
                raise HTTPException(
                    status_code=409,
                    detail={
                        "error": "client_event_id_payload_mismatch",
                        "reason": "client_event_id was already used with a "
                                  "different payload; generate a new "
                                  "client_event_id per distinct logical send.",
                        "event_id": _dup.get("event_id"),
                    },
                )
            audit_record["idempotent_replay"] = {
                "client_event_id": body.client_event_id,
                "event_id": _dup.get("event_id"),
            }
            db.append_bus_audit(project_id, audit_record)
            return _idem.disclose(dict(_dup), no_op=True,
                                  legacy="idempotent_replay")

    sender_uid, receiver_uid = _resolve_bus_event_user_ids(
        project_id=project_id,
        sender_session_id=body.sender_session_id,
        payload=body.payload,
    )
    _auth_sub = str((user or {}).get("sub") or "")
    authoritative_sender_uid = (
        _auth_sub if (_auth_enabled and _auth_sub) else sender_uid
    )
    env_actions = (body.envelope or {}).get("actions_authorized") or []
    env_tier = (body.envelope or {}).get("tier", "") or ""
    env_issuer = (body.envelope or {}).get("issuer", "") or ""
    recipient_sid = ""
    if isinstance(body.payload, dict):
        recipient_sid = str(body.payload.get("recipient_session_id") or "")
    should_gate, gate_reason = dm_gate_mod.should_gate_dm_action(
        sender_user_id=authoritative_sender_uid,
        receiver_user_id=receiver_uid,
        actions_authorized=env_actions,
    )
    audit_record["dm_gate"] = {
        "should_gate": should_gate,
        "reason": gate_reason,
        "sender_user_id": authoritative_sender_uid,
        "receiver_user_id": receiver_uid,
    }
    if should_gate:
        effective_delivery = "propose-to-ai"
        audit_record["effective_delivery"] = effective_delivery

    consent_enforced = _is_sender_consent_enabled()
    consent_sender_uid = authoritative_sender_uid
    consent_allow = True
    consent_required = False
    consent_reason = "gate_disabled"
    if consent_enforced:
        consent_is_reply = bool((body.envelope or {}).get("in_reply_to")) or (
            env_tier == envelope_mod.TIER_T3
        )
        consent_operation_env = env_tier == envelope_mod.TIER_T2
        consent_required, consent_reason = dm_consent_mod.classify_send_consent(
            sender_user_id=consent_sender_uid,
            recipient_user_id=receiver_uid,
            channel=body.channel,
            is_reply=consent_is_reply,
            operation_envelope=consent_operation_env,
        )
        consent_allow = not consent_required
        if consent_required:
            consent_claim = (body.envelope or {}).get(dm_consent_mod.CONSENT_CLAIM_KEY)
            _decision = dm_consent_mod.evaluate_send(
                sender_user_id=consent_sender_uid,
                recipient_user_id=receiver_uid,
                recipient_session_id=recipient_sid,
                channel=body.channel,
                is_reply=consent_is_reply,
                operation_envelope=consent_operation_env,
                consent_claim=consent_claim,
            )
            consent_allow = _decision["allow"]
            consent_reason = _decision["reason"]
    audit_record["sender_consent"] = {
        "enforced": consent_enforced,
        "allow": consent_allow,
        "consent_required": consent_required,
        "reason": consent_reason,
        "sender_user_id": consent_sender_uid,
        "receiver_user_id": receiver_uid,
        "had_envelope": body.envelope is not None,
    }
    if consent_enforced and not consent_allow:
        db.append_bus_audit(project_id, audit_record)
        raise HTTPException(
            status_code=403,
            detail={
                "error": "sender_consent_required",
                "reason": consent_reason,
                "hint": (
                    "cross-user DM requires a human-confirmed recipient. "
                    "Send via /beacon-dm-send (which confirms the recipient "
                    "and issues the recipient_confirmed claim) instead of "
                    "posting the bus primitive directly. --no-envelope is not "
                    "permitted for cross-user DMs."
                ),
            },
        )

    data = {
        "channel": body.channel,
        "sender_session_id": body.sender_session_id,
        "payload": body.payload,
        "delivery": effective_delivery,
        "created_at": datetime.datetime.now(datetime.timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%S.%fZ"
        ),
    }
    if body.envelope is not None:
        data["envelope"] = body.envelope
    if body.requested_action is not None:
        data["requested_action"] = body.requested_action
    if body.client_event_id:
        data["client_event_id"] = body.client_event_id
    if should_gate:
        data["pending_approval"] = True

    if body.channel == "dm" and recipient_sid:
        try:
            _send_verdict = _classify_recipient_send_delivery(
                project_id, recipient_sid,
                datetime.datetime.now(datetime.timezone.utc))
        except Exception as _reach_exc:
            logging.getLogger(__name__).warning(
                "recipient reachability check failed for recipient=%s: %s",
                recipient_sid, _reach_exc)
            _send_verdict = None
        if _send_verdict == bus_liveness.SEND_WEDGED:
            data["recipient_wedged"] = True
            data["delivery_uncertain"] = True

    event_id = db.append_bus_event(project_id, data)
    audit_record["event_id"] = event_id
    db.append_bus_audit(project_id, audit_record)

    try:
        _dec = decision_event_mod.maybe_dm_send_record(
            channel=body.channel,
            payload=body.payload,
            sender_session_id=body.sender_session_id,
            sender_user_id=sender_uid or "",
            context=body.context or "",
            rationale=body.rationale or "",
            event_id=event_id,
            agent=env_issuer or None,
        )
        if _dec is not None:
            db.append_decision_event(project_id, _dec)
    except Exception as _dec_exc:
        logging.getLogger(__name__).warning(
            "append_decision_event failed for event_id=%s: %s",
            event_id, _dec_exc,
        )

    try:
        _ms_payload = body.payload or {}
        if (_ms_payload.get("kind") == "master_sync"
                and _ms_payload.get("entity") == "account"):
            _ms_sender = user.get("sub", "")
            _ms_sender_orgs = {
                (o.get("org_id") or o.get("id"))
                for o in (db.list_orgs_for_user(_ms_sender) or [])
            }
            _ms_sender_orgs.discard(None)
            _ms_sender_orgs.discard("")
            _ms_rec, _ms_reason = master_projection.apply_master_name_sync(
                master_adapter.get_master_adapter(),
                master_account_id=str(_ms_payload.get("master_account_id") or ""),
                new_name=str(_ms_payload.get("new_name") or ""),
                sender_org_ids=_ms_sender_orgs,
                now=data.get("created_at") or "",
            )
            if _ms_reason:
                logging.getLogger(__name__).info(
                    "master_sync drop event_id=%s reason=%s sender=%s",
                    event_id, _ms_reason, _ms_sender,
                )
            elif _ms_rec is not None:
                _fanout_master_name_to_projections(
                    master_account_id=str(_ms_payload.get("master_account_id") or ""),
                    new_name=str(_ms_payload.get("new_name") or ""),
                    master_org=str((_ms_rec or {}).get("org_id") or ""),
                )
    except Exception as _ms_exc:
        logging.getLogger(__name__).warning(
            "master_sync apply failed for event_id=%s: %s", event_id, _ms_exc,
        )

    if should_gate:
        try:
            db.put_bus_event_approval(
                project_id,
                event_id,
                approval_status="pending",
                sender_user_id=sender_uid or "",
                receiver_user_id=receiver_uid or "",
            )
        except Exception as _exc:
            logging.getLogger(__name__).warning(
                "put_bus_event_approval failed for event_id=%s: %s",
                event_id, _exc,
            )

    event = {"event_id": event_id, **data}
    await _fanout_bus_event(project_id, event)
    return event


def _fanout_master_name_to_projections(*, master_account_id: str, new_name: str,
                                       master_org: str) -> int:
    if not master_org or not master_account_id:
        return 0
    written = 0
    for _summ in (db.list_projects() or []):
        _pid = _summ.get("project_id") or _summ.get("id")
        if not _pid:
            continue
        _pdata = db.get_project(_pid)
        if not _pdata or org_mod.project_org_id(_pdata) != master_org:
            continue
        if master_projection.sync_master_name_into_projection(
                _pdata, master_account_id, new_name):
            db.save_project(_pid, _pdata)
            written += 1
    return written


def _envelope_audit_view(env: Optional[dict]) -> Optional[dict]:
    if env is None:
        return None
    keep = {"tier", "issuer", "scope", "actions_authorized", "data_class",
            "issued_at", "expires_at", "project_id", "nonce",
            "conversation_id", "in_reply_to", "chain_depth"}
    return {k: env.get(k) for k in keep if k in env}


class SystemTickRequest(BaseModel):
    pass






def _count_milestone_commits(project_doc: dict, ms_id: str) -> int:
    for ms in (project_doc or {}).get("milestones") or []:
        if (ms.get("id") or ms.get("entry_id")) == ms_id:
            return sum(
                1 for e in (ms.get("entries") or [])
                if (e or {}).get("type") == "commit"
            )
    return 0






_INJECTED_SCHEDULER_NOW = None


def _scheduler_now():
    import datetime as _dt
    if _INJECTED_SCHEDULER_NOW is not None:
        return _INJECTED_SCHEDULER_NOW
    return _dt.datetime.now(_dt.timezone.utc)


def _require_scheduler_key(request) -> None:
    provided = request.headers.get("X-Beacon-Scheduler-Key", "")
    expected = envelope_mod.scheduler_internal_key()
    if not provided or provided != expected:
        raise HTTPException(
            status_code=403,
            detail="scheduler tick requires X-Beacon-Scheduler-Key",
        )




def _run_system_tick(body) -> dict:
    now = _scheduler_now()
    now_iso = now.strftime("%Y-%m-%dT%H:%M:%S.%fZ")

    try:
        scheduled_fires = _fire_due_scheduled(now_iso)
    except Exception as _op_exc:
        _server_logger.error(
            "scheduled-fire tick error (operation firing skipped this tick): "
            "%s: %s", type(_op_exc).__name__, _op_exc)
        scheduled_fires = [{"error": f"{type(_op_exc).__name__}: {_op_exc}"}]

    global _last_tick_at, _last_tick_report
    _last_tick_at = now.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    _scheduled_by_source = tick_health_mod.summarize_scheduled_fires(
        scheduled_fires if isinstance(scheduled_fires, list) else [],
        SCHEDULED_SOURCE_NAMES,
    )
    _last_tick_report = {
        "scheduled_fires": len(scheduled_fires)
        if isinstance(scheduled_fires, list) else 0,
        "scheduled_sources": list(SCHEDULED_SOURCE_NAMES),
        "scheduled_by_source": _scheduled_by_source,
    }

    return {
        "now": now.strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        "scheduled_fires": scheduled_fires,
        "scheduled_sources": list(SCHEDULED_SOURCE_NAMES),
        "scheduled_by_source": _scheduled_by_source,
    }


@app.post("/api/system/tick")
def system_tick_endpoint(
    body: SystemTickRequest,
    request: Request,
):
    _require_scheduler_key(request)
    return _run_system_tick(body)


@app.post("/api/system/trek-scheduler/tick")
def trek_scheduler_tick_endpoint(
    body: SystemTickRequest,
    request: Request,
):
    return system_tick_endpoint(body, request)


@app.get("/api/system/tick-health")
def tick_health_endpoint():
    import datetime
    now = datetime.datetime.now(datetime.timezone.utc)
    uptime_seconds = None
    if _server_start_at is not None:
        uptime_seconds = (now - _server_start_at).total_seconds()
    health = tick_health_mod.evaluate_tick_health(
        _last_tick_at, now, uptime_seconds=uptime_seconds,
    )
    return {
        **health,
        "last_tick_report": _last_tick_report,
        "scheduled_sources": list(SCHEDULED_SOURCE_NAMES),
    }


def _find_operation_spec_doc(project: dict, op_id: str) -> str:
    for doc in (project.get("documents", []) or []):
        if not isinstance(doc, dict):
            continue
        if doc.get("operation") == op_id and doc.get("scope") == "spec":
            return doc.get("doc_id", "") or doc.get("id", "") or ""
    return ""


def _operation_schedule_descriptor(op: dict) -> dict:
    meta = op.get("meta") or {}
    return {
        "enabled": op.get("status") == "open" and tick_scheduler.truthy(meta.get("server_tick")),
        "cadence_minutes": meta.get("cadence_minutes"),
        "last_fired_at": meta.get("last_fired_at"),
    }


def _fire_operation(pid: str, project: dict, op: dict, now_iso: str) -> dict:
    op_id = op.get("id", "")
    envelope = None
    try:
        envs = db.list_operation_envelopes(pid, op_id=op_id, status="active")
        if envs:
            envelope = (envs[0] or {}).get("envelope")
    except Exception:
        envelope = None
    _blockers, _ = tick_scheduler.firing_blockers(
        status=op.get("status", ""),
        server_tick=(op.get("meta") or {}).get("server_tick"),
        envelope_state=(tick_scheduler.ENVELOPE_PRESENT if envelope
                        else tick_scheduler.ENVELOPE_ABSENT))
    if _blockers:
        return {"project_id": pid, "op_id": op_id, "fired": False,
                "skipped": "; ".join(_blockers),
                "blockers": _blockers}
    meta = op.get("meta") or {}
    recipient = meta.get("claimer_session_id") or meta.get("open_by") or ""
    execute_skill = (meta.get("execute_skill") or "beacon-operation-execute").strip() \
        or "beacon-operation-execute"
    payload = {
        "op_id": op_id,
        "log_source": op.get("log_source", op_id),
        "spec_doc_id": _find_operation_spec_doc(project, op_id),
        "trigger_name": f"operation_check_{op_id}",
        "execute_skill": execute_skill,
        "message": f"{op_id} の定期チェック (server tick)。"
                   f"/{execute_skill} で実行してください。",
        "created_at": now_iso,
    }
    if recipient:
        payload["recipient_session_id"] = recipient
    bus_data = {
        "channel": "operation-trigger",
        "sender_session_id": "",
        "payload": payload,
        "envelope": envelope,
        "delivery": "auto-execute",
        "created_at": now_iso,
    }
    try:
        db.append_bus_event(pid, bus_data)
    except Exception as exc:
        return {"project_id": pid, "op_id": op_id, "fired": False,
                "error": f"append_bus_event: {type(exc).__name__}"}
    return {"project_id": pid, "op_id": op_id, "fired": True,
            "recipient": recipient or "(broadcast)"}


def _deadline_reminder_candidates(project: dict):
    for cand in occupation.iter_deadline_candidates(project):
        yield cand


def _load_deadline_scope(pid: str, report: list) -> dict | None:
    project = db.get_project_deadline_scope(pid)
    if project is not None \
            and operations.get_schema_version(project) != operations.SCHEMA_V1_LEGACY \
            and "milestones" not in project:
        msg = (f"schema-blind read (schema_version="
               f"{project.get('schema_version')}): the document is row-split but "
               f"its Target collections are missing, so no deadline can be seen "
               f"and no reminder can fire")
        report.append({"project_id": pid, "error": msg})
        _server_logger.error("deadline reminder %s for project %s. ms-185 e-7066.",
                             msg, pid)
    return project


def _fire_due_deadlines(pid: str, now_iso: str, report: list) -> None:
    project = _load_deadline_scope(pid, report)
    if not project:
        return
    today = now_iso[:10]
    stamped: list = []
    for cand in _deadline_reminder_candidates(project):
        item, kind, label, recipient = (
            cand["item"], cand["kind"], cand["label"], cand["recipient"])
        st = deadline.work_item_temporal_status(item, today)
        if st not in (deadline.TRANSITION_DUE, deadline.TRANSITION_OVERDUE):
            continue
        if item.get(deadline.REMINDED_FOR_KEY) == deadline.deadline_of(item):
            continue
        dl = deadline.deadline_of(item)
        if not recipient:
            report.append({"project_id": pid, "kind": kind, "label": label,
                           "deadline": dl, "fired": False,
                           "skipped": "no claimer session"})
            continue
        overdue = st == deadline.TRANSITION_OVERDUE
        head = "⏰ 締切超過" if overdue else "⏰ 本日締切"
        state = "を過ぎています" if overdue else "は本日が締切です"
        payload = {
            "kind": "deadline-reminder",
            "work_kind": kind,
            "label": label,
            "deadline": dl,
            "temporal": st,
            "recipient_session_id": recipient,
            "message": (f"{head}: {label} の締切 {dl} {state} ({kind})。"
                        f"済んだら完了、延ばすなら期日変更、やめたら取消で盤面から"
                        f"外してください。"),
            "created_at": now_iso,
        }
        bus_data = {
            "channel": "dm",
            "sender_session_id": "",
            "payload": payload,
            "delivery": "propose-to-ai",
            "created_at": now_iso,
        }
        try:
            db.append_bus_event(pid, bus_data)
        except Exception as exc:
            report.append({"project_id": pid, "kind": kind, "label": label,
                           "fired": False,
                           "error": f"append_bus_event: {type(exc).__name__}"})
            continue
        stamped.append({"target_id": cand["target_id"],
                        "item_id": item.get("id", ""),
                        "deadline": dl})
        report.append({"project_id": pid, "kind": kind, "label": label,
                       "deadline": dl, "fired": True, "recipient": recipient})
    if stamped:
        _persist_deadline_reminder_marks(pid, stamped, now_iso, report)


def _persist_deadline_reminder_marks(pid: str, marks: list, now_iso: str,
                                     report: list) -> None:
    try:
        applied = db.save_deadline_reminder_marks(pid, marks, now_iso)
    except Exception as exc:
        report.append({"project_id": pid, "error":
                       f"deadline mark persist: {type(exc).__name__}: {exc}"})
        return
    if applied != len(marks):
        report.append({"project_id": pid, "error":
                       f"deadline dedup marks: wanted {len(marks)}, "
                       f"stamped {applied} (reminders may repeat)"})


def _fire_source_operations(pid: str, now_iso: str, report: list) -> None:
    project = db.get_project(pid)
    if not project:
        return
    changed = False
    for op in (project.get("operations", []) or []):
        if not tick_scheduler.is_due(_operation_schedule_descriptor(op), now_iso):
            continue
        _op_meta = op.setdefault("meta", {})
        if tick_scheduler.failure_backoff_active(_op_meta, now_iso):
            continue
        result = _fire_operation(pid, project, op, now_iso)
        report.append(result)
        if result.get("fired"):
            _op_meta["last_fired_at"] = now_iso
            tick_scheduler.clear_failure(_op_meta)
            changed = True
        else:
            result["consecutive_failures"] = tick_scheduler.record_failure(
                _op_meta, now_iso)
            changed = True
    if changed:
        try:
            db.save_project(pid, project)
        except Exception as exc:
            report.append({"project_id": pid,
                           "error": f"save_project: {type(exc).__name__}"})


SCHEDULED_SOURCES = (
    ("operation", _fire_source_operations),
    ("deadline", _fire_due_deadlines),
)
SCHEDULED_SOURCE_NAMES = tuple(name for name, _ in SCHEDULED_SOURCES)


def _fire_due_scheduled(now_iso: str) -> list:
    report: list = []
    pids = None
    _narrow = getattr(db, "list_tick_candidate_project_ids", None)
    if _narrow is not None:
        try:
            pids = [str(x) for x in (_narrow() or [])]
        except Exception:
            pids = None
    if pids is None:
        try:
            projects = db.list_all_projects()
        except Exception as exc:
            return [{"error": f"list_all_projects: {type(exc).__name__}: {exc}"}]
        pids = [(p.get("project_id") or p.get("id") or "")
                for p in (projects or [])]
    for pid in pids:
        if not pid:
            continue
        for _source_name, _fire_source in SCHEDULED_SOURCES:
            _before = len(report)
            try:
                _fire_source(pid, now_iso, report)
            except Exception as exc:
                report.append({"project_id": pid,
                               "error": f"{_source_name}: {type(exc).__name__}: {exc}"})
            for _entry in report[_before:]:
                _entry.setdefault("source", _source_name)
    return report


from routers_projects import make_bus_gate_router as _make_bus_gate_router

app.include_router(
    _make_bus_gate_router(
        require_auth,
        _load=lambda *a, **k: _load(*a, **k),
        _load_meta_only=lambda *a, **k: _load_meta_only(*a, **k),
        _require_project_role=lambda *a, **k: _require_project_role(*a, **k),
    )
)


_DM_CHANNELS = {"dm"}


def _bus_event_addressed_to(event: dict, recipient_id: str,
                            recipient_user_id: str = "") -> bool:
    sender = str(event.get("sender_session_id") or "")
    if sender and sender == recipient_id:
        return False
    channel = event.get("channel") or ""
    payload = event.get("payload") or {}
    if not isinstance(payload, dict):
        return channel not in _DM_CHANNELS
    intended_sid = str(payload.get("recipient_session_id") or "")
    if intended_sid:
        return intended_sid == recipient_id
    intended_uid = str(payload.get("recipient_user_id") or "")
    if intended_uid:
        return bool(recipient_user_id) and intended_uid == recipient_user_id
    return channel not in _DM_CHANNELS


_PAYLOAD_REDACTED = {"redacted": True, "reason": "dm_payload_visibility"}


def _redact_dm_payload(event: dict) -> dict:
    if not isinstance(event, dict):
        return event
    redacted = dict(event)
    redacted["payload"] = dict(_PAYLOAD_REDACTED)
    return redacted


def _caller_can_see_dm_payload(
    event: dict,
    caller_uid: str,
    sender_uid: str,
    receiver_uid: str,
) -> bool:
    if not caller_uid:
        return True
    if sender_uid and caller_uid == sender_uid:
        return True
    if receiver_uid and caller_uid == receiver_uid:
        return True
    return False


_ATTRIBUTION_FIELDS = (
    ("sender_session_id", "sender_identity"),
    ("delivered_by", "delivered_by_identity"),
    ("opened_by", "opened_by_identity"),
)


def _session_identity(session_row: dict) -> dict:
    actor = session_row.get("actor") if isinstance(session_row.get("actor"), dict) else {}
    agent = session_row.get("agent") if isinstance(session_row.get("agent"), dict) else {}
    identity: dict = {}
    email = str(actor.get("email") or "").strip()
    if email:
        identity["email"] = email
    machine = str(actor.get("machine") or agent.get("machine_id") or "").strip()
    if machine:
        identity["machine"] = machine
    agent_kind = str(actor.get("agent_kind") or agent.get("kind") or "").strip()
    if agent_kind:
        identity["agent_kind"] = agent_kind
    cwd = str(session_row.get("cwd") or "").strip()
    if cwd:
        identity["cwd"] = cwd
    return identity


def _attach_dm_attribution(event: dict, sid_to_identity: dict) -> dict:
    if not isinstance(event, dict):
        return event
    out = dict(event)
    for src_field, id_field in _ATTRIBUTION_FIELDS:
        sid = str(event.get(src_field) or "")
        identity = sid_to_identity.get(sid) if sid else None
        if identity:
            out[id_field] = identity
    payload = event.get("payload") if isinstance(event.get("payload"), dict) else {}
    recipient_sid = str(payload.get("recipient_session_id") or "")
    recipient_identity = sid_to_identity.get(recipient_sid) if recipient_sid else None
    if recipient_identity:
        out["recipient_identity"] = recipient_identity
    return out


def _apply_dm_payload_visibility(
    project_id: str,
    events: list[dict],
    caller_uid: str,
) -> list[dict]:
    if not events:
        return events
    if not _auth_enabled:
        return events
    has_dm = any((e.get("channel") or "") in _DM_CHANNELS for e in events)
    if not has_dm:
        return events
    try:
        sessions = db.list_sessions(project_id)
    except Exception:
        return [
            _redact_dm_payload(e)
            if (e.get("channel") or "") in _DM_CHANNELS
            else e
            for e in events
        ]
    sid_to_uid = {
        str(s.get("session_id") or ""): str(s.get("user_id") or "")
        for s in sessions
        if s.get("session_id")
    }
    sid_to_identity = {
        str(s.get("session_id") or ""): _session_identity(s)
        for s in sessions
        if s.get("session_id")
    }

    empty_sids = [
        (sid, str((s.get("actor") or {}).get("email") or ""))
        for s in sessions
        for sid in (str(s.get("session_id") or ""),)
        if sid and not sid_to_uid.get(sid) and (s.get("actor") or {}).get("email")
    ]
    if empty_sids:
        try:
            project_doc = db.get_project(project_id) or {}
        except Exception:
            project_doc = {}
        members = project_doc.get("members") or []
        email_to_uid: dict[str, str] = {}
        for m in members:
            if not isinstance(m, dict):
                continue
            m_email = str(m.get("email") or "").strip().lower()
            m_uid = str(m.get("user_id") or "")
            if m_email and m_uid:
                email_to_uid[m_email] = m_uid
        owner_email = str(project_doc.get("owner_email") or "").strip().lower()
        owner_uid = str(project_doc.get("owner") or "")
        if owner_email and owner_uid:
            email_to_uid.setdefault(owner_email, owner_uid)
        for sid, actor_email in empty_sids:
            fallback = email_to_uid.get(actor_email.strip().lower())
            if fallback:
                sid_to_uid[sid] = fallback

    out: list[dict] = []
    for ev in events:
        channel = ev.get("channel") or ""
        if channel not in _DM_CHANNELS:
            out.append(ev)
            continue
        sender_sid = str(ev.get("sender_session_id") or "")
        payload = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
        recipient_sid = str(payload.get("recipient_session_id") or "")
        recipient_uid_from_payload = str(payload.get("recipient_user_id") or "")
        sender_uid = sid_to_uid.get(sender_sid, "")
        receiver_uid = sid_to_uid.get(recipient_sid, "")
        can_see = _caller_can_see_dm_payload(
            ev, caller_uid, sender_uid, receiver_uid
        )
        if (not can_see and recipient_uid_from_payload
                and caller_uid == recipient_uid_from_payload):
            can_see = True
        if can_see:
            out.append(_attach_dm_attribution(ev, sid_to_identity))
        else:
            out.append(_redact_dm_payload(ev))
    return out


def _caller_uid(user: dict | None) -> str:
    if not user:
        return ""
    return str(user.get("sub") or "")


_ws_connections: dict[str, set[WebSocket]] = {}
_watchers: dict[str, object] = {}
_event_loop: asyncio.AbstractEventLoop | None = None

_WS_IDLE_TIMEOUT_SECONDS = 90

_WS_MAX_CONNS_PER_SESSION = 8
_ws_session_conns: dict[tuple[str, str], set[str]] = {}


@app.on_event("startup")
async def _capture_event_loop():
    global _event_loop, _server_start_at
    _event_loop = asyncio.get_event_loop()
    import datetime as _dt
    _server_start_at = _dt.datetime.now(_dt.timezone.utc)


@app.on_event("startup")
async def _ensure_mysql_schema():
    if os.environ.get("BEACON_STORE_BACKEND", "firestore").lower() != "mysql":
        return
    try:
        import mysql_client
        created = mysql_client.create_mysql_tables()
        _server_logger.info(
            "[startup] mysql schema ensured (%s table(s) created)", created)
    except Exception as e:
        _server_logger.error("[startup] create_mysql_tables failed: %s", e)


@app.on_event("startup")
async def _verify_envelope_secret_configured():
    if _auth_enabled and envelope_mod.is_using_dev_fallback():
        msg = (
            "BEACON_ENVELOPE_SECRET not configured for production "
            "(BEACON_API_AUTH=1 but envelope signing would use the dev "
            "fallback secret visible in the public repo). Set "
            "BEACON_ENVELOPE_SECRET to a random 32+ byte value in the "
            "Cloud Run service env before deploying — e.g. "
            "`gcloud run services update beacon-api-prod "
            "--update-env-vars BEACON_ENVELOPE_SECRET=<random>`."
        )
        _server_logger.error(msg)
        raise RuntimeError(msg)
    if envelope_mod.is_using_dev_fallback():
        _server_logger.info(
            "envelope signing using dev fallback secret "
            "(BEACON_API_AUTH=0 — local dev / test posture)"
        )


@app.on_event("startup")
async def _verify_scheduler_key_configured():
    if _auth_enabled and envelope_mod.is_using_dev_scheduler_key():
        msg = (
            "BEACON_SCHEDULER_INTERNAL_KEY not configured for production "
            "(BEACON_API_AUTH=1 but the scheduler tick / mint endpoints would "
            "accept the dev fallback key visible in the public repo). Set "
            "BEACON_SCHEDULER_INTERNAL_KEY to a random 32+ byte value in "
            "/etc/beacon/app.env before deploying — e.g. "
            "`BEACON_SCHEDULER_INTERNAL_KEY=$(openssl rand -hex 32)` — and "
            "restart beacon-api. See docs/DEPLOY_VPS.md『定期ティック』."
        )
        _server_logger.error(msg)
        raise RuntimeError(msg)
    if envelope_mod.is_using_dev_scheduler_key():
        _server_logger.info(
            "scheduler tick key using dev fallback "
            "(BEACON_API_AUTH=0 — local dev / test posture)"
        )


def _is_sender_consent_enabled() -> bool:
    return os.environ.get("BEACON_SENDER_CONSENT_ENABLED") == "1"


@app.on_event("startup")
async def _verify_sender_consent_configured():
    if _is_sender_consent_enabled():
        return
    if not _auth_enabled:
        _server_logger.info(
            "sender-consent enforcement inactive "
            "(BEACON_API_AUTH=0 — local dev / test posture); set "
            "BEACON_SENDER_CONSENT_ENABLED=1 before deploying to production"
        )
        return
    if os.environ.get("BEACON_SENDER_CONSENT_ALLOW_DISABLED") == "1":
        _server_logger.warning(
            "sender-consent enforcement is DISABLED in a production posture "
            "(BEACON_API_AUTH=1, BEACON_SENDER_CONSENT_ENABLED != 1) — allowed "
            "only because BEACON_SENDER_CONSENT_ALLOW_DISABLED=1 was set "
            "explicitly. Cross-user DM 误送信 is NOT structurally blocked while "
            "this holds. Remove the opt-out and set BEACON_SENDER_CONSENT_ENABLED=1 "
            "as soon as the phased rollout allows."
        )
        return
    msg = (
        "BEACON_SENDER_CONSENT_ENABLED not set for production "
        "(BEACON_API_AUTH=1 but the cross-user DM sender-consent gate would be "
        "OFF, so 误送信 to another user is not structurally blocked). Set "
        "BEACON_SENDER_CONSENT_ENABLED=1 in /etc/beacon/app.env and restart "
        "beacon-api. If a phased rollout genuinely needs it OFF, acknowledge "
        "explicitly with BEACON_SENDER_CONSENT_ALLOW_DISABLED=1. See "
        "docs/DEPLOY_VPS.md『送信 consent』and ms-158 e-6208."
    )
    _server_logger.error(msg)
    raise RuntimeError(msg)


def _hydrate_v2_milestones(project_id: str, data: dict) -> dict:
    if os.environ.get("BEACON_STORE_BACKEND", "firestore").lower() != "firestore":
        return data
    if data.get("schema_version") != 2:
        return data
    try:
        ms_ref = (
            db.get_db()
            .collection(db.COLLECTION)
            .document(project_id)
            .collection("milestones")
            .stream()
        )
        milestones = [snap.to_dict() for snap in ms_ref]
        return {**data, "milestones": milestones}
    except Exception as exc:
        _server_logger.warning(
            "milestone hydration failed for project=%s: %s", project_id, exc
        )
        return data


def _enrich_project_active_only(
    data: dict, *, drop_done_entries: bool = True
) -> dict:
    enriched = {**data}
    milestones = []
    for ms in data.get("milestones", []):
        if ms.get("status") == "done":
            continue
        entries = ms.get("entries", []) or []
        total, done = core.count_task_status(entries)
        kept_entries = entries
        if drop_done_entries:
            kept_entries = [
                e for e in entries if e.get("status") != "done"
            ]
        milestones.append({
            **ms,
            "entries": core.entries_to_json(kept_entries),
            "total_tasks": total,
            "done_tasks": done,
        })
    enriched["milestones"] = milestones
    enriched.update(sales_entities.payload_funnels(data))
    return enriched


async def _broadcast(project_id: str, data: dict | None = None):
    clients = _ws_connections.get(project_id, set()).copy()
    if not clients:
        return
    msg = {"type": "project_changed"}
    for ws in clients:
        try:
            await ws.send_json(msg)
        except Exception:
            _ws_connections.get(project_id, set()).discard(ws)


def _apply_op_and_broadcast(project_id: str, op, *,
                            op_name: str = "project.update",
                            actor: str = "",
                            reason: str = "",
                            project_file: Optional[str] = None):
    result = operations.apply_operation(
        project_id, op,
        op_name=op_name,
        actor=actor,
        reason=reason,
        project_file=project_file,
    )
    _broadcast_project_after_write(project_id)
    return result


def _broadcast_project_after_write(project_id: str) -> None:
    if not _ws_connections.get(project_id):
        return
    if _event_loop is None:
        return
    try:
        asyncio.run_coroutine_threadsafe(
            _broadcast(project_id), _event_loop
        )
    except Exception:
        return


async def _deliver_bus_signal_local(project_id: str, event_id):
    clients = _ws_connections.get(project_id, set()).copy()
    if not clients:
        return
    msg = {"type": "bus_event", "event_id": event_id}
    for ws in clients:
        try:
            await ws.send_json(msg)
        except Exception:
            _ws_connections.get(project_id, set()).discard(ws)


async def _broadcast_bus_event(project_id: str, event: dict):
    await _deliver_bus_signal_local(project_id, event.get("event_id"))


async def _fanout_bus_event(project_id: str, event: dict):
    event_id = event.get("event_id")
    await _deliver_bus_signal_local(project_id, event_id)
    redis_client.publish_ws_push(project_id, event_id)


def _dispatch_ws_push_message(message) -> bool:
    if message.get("type") != "message":
        return False
    try:
        data = json.loads(message.get("data") or "{}")
    except Exception:
        return False
    pid = data.get("project_id")
    event_id = data.get("event_id")
    if not pid:
        return False
    if _event_loop is not None and _ws_connections.get(pid):
        try:
            asyncio.run_coroutine_threadsafe(
                _deliver_bus_signal_local(pid, event_id), _event_loop
            )
            return True
        except Exception:
            return False
    return False


def _run_ws_push_subscriber():
    if redis_client._redis is None:
        _server_logger.info(
            "ws push subscriber disabled (redis-py not installed) — "
            "poll backstop covers delivery"
        )
        return
    _WS_SUB_RETRY_S = 5
    while True:
        pubsub = redis_client.ws_push_subscription()
        if pubsub is None:
            time.sleep(_WS_SUB_RETRY_S)
            continue
        _server_logger.info("ws push subscriber connected")
        try:
            for message in pubsub.listen():
                _dispatch_ws_push_message(message)
        except Exception as exc:
            _server_logger.warning(
                "ws push subscriber loop errored (%s) — re-subscribing after %ss",
                exc, _WS_SUB_RETRY_S,
            )
            try:
                pubsub.close()
            except Exception:
                pass
            time.sleep(_WS_SUB_RETRY_S)


_ws_subscriber_started = False


@app.on_event("startup")
async def _start_ws_push_subscriber():
    global _ws_subscriber_started
    if _ws_subscriber_started:
        return
    _ws_subscriber_started = True

    import threading

    threading.Thread(
        target=_run_ws_push_subscriber,
        name="ws-push-subscriber",
        daemon=True,
    ).start()


async def _broadcast_document_change(project_id: str, payload: dict):
    clients = _ws_connections.get(project_id, set()).copy()
    if not clients:
        return
    msg = {"type": "document_change", "data": payload}
    for ws in clients:
        try:
            await ws.send_json(msg)
        except Exception:
            _ws_connections.get(project_id, set()).discard(ws)


def _on_snapshot(project_id: str, doc_snapshot, changes, read_time):
    for doc in doc_snapshot:
        data = doc.to_dict()
        if _event_loop and _ws_connections.get(project_id):
            hydrated = _hydrate_v2_milestones(project_id, data)
            asyncio.run_coroutine_threadsafe(
                _broadcast(project_id, hydrated), _event_loop
            )


def _start_watcher(project_id: str):
    return


def _stop_watcher(project_id: str):
    return


@app.websocket("/ws/projects/{project_id}")
async def ws_project(websocket: WebSocket, project_id: str):
    token = websocket.query_params.get("token")
    claims: dict | None = None
    if _auth_enabled:
        if not token:
            await websocket.close(code=4401, reason="token_missing")
            return
        try:
            claims = _verify_id_token(token)
        except HTTPException:
            await websocket.close(code=4403, reason="token_expired_or_invalid")
            return

    try:
        raw, _role = _require_project_role(project_id, claims)
    except HTTPException as exc:
        if exc.status_code == 404:
            await websocket.close(code=4404, reason="project_not_found")
        else:
            await websocket.close(code=4403, reason="forbidden")
        return

    conn_id = uuid.uuid4().hex
    session_id = websocket.query_params.get("session_id") or ""
    _registry_enabled = bool(session_id)

    if _registry_enabled:
        _sess_key = (project_id, session_id)
        _sess_conns = _ws_session_conns.setdefault(_sess_key, set())
        _sess_conns.add(conn_id)
        if len(_sess_conns) > _WS_MAX_CONNS_PER_SESSION:
            _sess_conns.discard(conn_id)
            if not _sess_conns:
                _ws_session_conns.pop(_sess_key, None)
            await websocket.close(code=4429, reason="too_many_connections")
            return

    try:
        await websocket.accept()
        if project_id not in _ws_connections:
            _ws_connections[project_id] = set()
        _ws_connections[project_id].add(websocket)

        if _registry_enabled:
            redis_client.ws_register(project_id, session_id, conn_id)

        await websocket.send_json({
            "type": "ws_ready",
            "project_id": project_id,
        })

        _start_watcher(project_id)

        while True:
            try:
                msg = await asyncio.wait_for(
                    websocket.receive_text(), timeout=_WS_IDLE_TIMEOUT_SECONDS
                )
            except asyncio.TimeoutError:
                try:
                    await websocket.close(code=1001)
                except Exception:
                    pass
                break
            if msg == "ping":
                if _registry_enabled:
                    redis_client.ws_refresh(project_id, session_id, conn_id)
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        pass
    finally:
        _ws_connections.get(project_id, set()).discard(websocket)
        _stop_watcher(project_id)
        if _registry_enabled:
            redis_client.ws_unregister(project_id, session_id, conn_id)
            _sess_key = (project_id, session_id)
            _sess_set = _ws_session_conns.get(_sess_key)
            if _sess_set is not None:
                _sess_set.discard(conn_id)
                if not _sess_set:
                    _ws_session_conns.pop(_sess_key, None)


_PROD_READINESS_CHECKS = [
    {
        "env_var": "BEACON_OAUTH_CLIENT_ID",
        "applies": lambda env, provider: env == "prod" and provider == "firebase",
        "detail": (
            "BEACON_OAUTH_CLIENT_ID is unset in a firebase-provider production "
            "deploy — the Web UI login button would be dead. Set it in "
            "/etc/beacon/app.env (see deploy/app.env.example for the required env "
            "and docs/DEPLOY_VPS.md for the value) and redeploy."
        ),
    },
]


def evaluate_prod_readiness(env: str, provider: str, environ) -> list:
    failures = []
    for check in _PROD_READINESS_CHECKS:
        if not check["applies"](env, provider):
            continue
        if not str(environ.get(check["env_var"], "")).strip():
            failures.append(check["detail"])
    return failures


@app.get("/health")
def health():
    _beacon_version = "unknown"
    try:
        from beacon_cli._version import __version__ as _beacon_version
    except Exception:
        try:
            from commands import __version__ as _beacon_version
        except Exception:
            pass
    _env = os.environ.get("BEACON_ENV", "dev")
    _provider = os.environ.get("BEACON_AUTH_PROVIDER", "firebase").lower()
    _failures = evaluate_prod_readiness(_env, _provider, os.environ)
    if _failures:
        raise HTTPException(
            status_code=503,
            detail="degraded: " + "; ".join(_failures),
        )
    resp = {
        "status": "ok",
        "env": _env,
        "version": _beacon_version,
    }
    try:
        if os.environ.get("BEACON_STORE_BACKEND", "").lower() == "mysql":
            import mysql_client as _mysql_client
            resp["db"] = _mysql_client.connection_stats()
    except Exception:
        pass
    return resp

from routers_version import make_router as _make_version_router

app.include_router(_make_version_router())

from routers_me import make_router as _make_me_router

app.include_router(
    _make_me_router(
        require_auth,
        stamp_session_liveness=_stamp_session_liveness,
        session_is_live=_session_is_live,
        is_member=_is_member,
        load_project=_load,
    )
)

from routers_orgs import make_router as _make_orgs_router

app.include_router(
    _make_orgs_router(
        require_auth,
        is_auth_enabled=lambda: _auth_enabled,
        load_org_for_member=_load_org_for_member,
    )
)

from routers_admin import make_router as _make_admin_router

app.include_router(
    _make_admin_router(
        require_auth,
        require_admin=_require_admin,
        apply_op_and_broadcast=_apply_op_and_broadcast,
    )
)

from routers_auth import make_router as _make_auth_router
import cli_pairing as _cli_pairing

app.include_router(
    _make_auth_router(
        require_auth,
        make_cli_token=_make_cli_token,
        get_local_dev_enabled=lambda: _local_dev_enabled,
        get_auth_provider=lambda: _AUTH_PROVIDER,
        pairing_table=_cli_pairing.PairingTable(_cli_pairing.StorePersistence(db)),
    )
)

from routers_treks import make_router as _make_treks_router

app.include_router(
    _make_treks_router(
        require_auth,
        _require_admin=_require_admin,
        is_auth_enabled=lambda: _auth_enabled,
    )
)

from routers_projects import make_router as _make_projects_router

app.include_router(
    _make_projects_router(
        require_auth,
        _load=_load,
        _load_meta_only=_load_meta_only,
        _require_project_role=_require_project_role,
        _require_write=_require_write,
        _require_owner=_require_owner,
        _apply_op_and_broadcast=_apply_op_and_broadcast,
        _resolve_author=_resolve_author,
        _save=_save,
        _broadcast_project_after_write=_broadcast_project_after_write,
        _broadcast_document_change=_broadcast_document_change,
        require_envelope_for_action=require_envelope_for_action,
        is_auth_enabled=lambda: _auth_enabled,
    )
)

from routers_projects import make_collab_router as _make_collab_router

app.include_router(
    _make_collab_router(
        require_auth,
        _load=lambda *a, **k: _load(*a, **k),
        _load_meta_only=lambda *a, **k: _load_meta_only(*a, **k),
        _require_project_role=lambda *a, **k: _require_project_role(*a, **k),
        _require_write=lambda *a, **k: _require_write(*a, **k),
        _save=lambda *a, **k: _save(*a, **k),
        _apply_op_and_broadcast=lambda *a, **k: _apply_op_and_broadcast(*a, **k),
        _load_org_for_member=lambda *a, **k: _load_org_for_member(*a, **k),
        _session_is_live=lambda *a, **k: _session_is_live(*a, **k),
        _stamp_session_liveness=lambda *a, **k: _stamp_session_liveness(*a, **k),
        is_auth_enabled=lambda: _auth_enabled,
    )
)

from routers_projects import make_bus_delivery_router as _make_bus_delivery_router

app.include_router(
    _make_bus_delivery_router(
        require_auth,
        _load=lambda *a, **k: _load(*a, **k),
        _load_meta_only=lambda *a, **k: _load_meta_only(*a, **k),
        _apply_dm_payload_visibility=lambda *a, **k: _apply_dm_payload_visibility(*a, **k),
        _caller_uid=lambda *a, **k: _caller_uid(*a, **k),
        _bus_event_addressed_to=lambda *a, **k: _bus_event_addressed_to(*a, **k),
    )
)

from trailnode import make_router as _make_trailnode_router
from trailnode_orgs import make_router as _make_trailnode_orgs_router

app.include_router(_make_trailnode_orgs_router(require_auth))
app.include_router(_make_trailnode_router(require_auth))


from pathlib import Path
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, HTMLResponse

_static_dir = Path(__file__).parent / "static"

if _static_dir.exists():
    _GIS_HEADERS = {
        "Cross-Origin-Opener-Policy": "same-origin-allow-popups",
    }

    @app.get("/")
    def serve_index():
        return FileResponse(
            _static_dir / "index.html",
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate",
                **_GIS_HEADERS,
            },
        )

    @app.get("/privacy")
    @app.get("/privacy.html")
    def privacy_policy():
        return FileResponse(_static_dir / "privacy.html", headers=_GIS_HEADERS)

    @app.get("/terms")
    @app.get("/terms.html")
    def terms_of_service():
        return FileResponse(_static_dir / "terms.html", headers=_GIS_HEADERS)

    @app.get("/admin")
    def serve_admin():
        return FileResponse(_static_dir / "admin.html", headers=_GIS_HEADERS)

    @app.get("/cli-auth")
    def serve_cli_auth():
        return FileResponse(_static_dir / "cli-auth.html", headers=_GIS_HEADERS)

    @app.get("/join/{token}")
    def serve_join_landing(token: str):
        return FileResponse(_static_dir / "join.html", headers=_GIS_HEADERS)

    app.mount("/static", StaticFiles(directory=str(_static_dir)), name="static")
