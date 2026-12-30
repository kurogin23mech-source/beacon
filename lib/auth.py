from __future__ import annotations

import json
import os
import sys
import time
import urllib.request
import urllib.error
import webbrowser
from pathlib import Path

from api_client import _get_ssl_context

_BUNDLED_FIREBASE_CONFIG_PATH = Path(__file__).parent / "firebase_config.json"

LOGIN_WAIT_SECONDS = 300

SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
]


def _active_profile():
    import profile as _profile
    return _profile.resolve_active_profile()


def _credentials_path() -> Path:
    return _active_profile().credentials_path


def _firebase_config_path() -> Path | None:
    profile_fc = _active_profile().firebase_config_path
    if profile_fc is not None and profile_fc.exists():
        return profile_fc
    if _BUNDLED_FIREBASE_CONFIG_PATH.exists():
        return _BUNDLED_FIREBASE_CONFIG_PATH
    return None


def _ensure_deps():
    try:
        import google.auth
        import google.oauth2.credentials
    except ImportError:
        print("Error: Auth dependencies not installed.")
        print("Run: pip install google-auth google-auth-oauthlib google-cloud-firestore")
        sys.exit(1)


def _get_api_url() -> str:
    return _active_profile().api_url


def _load_firebase_config() -> dict:
    fc_path = _firebase_config_path()
    if fc_path is None:
        print("Error: Firebase config not found in the active profile or bundled with the package.")
        print("Use 'beacon auth login --web' for web-mediated login (no config file needed).")
        sys.exit(1)
    with open(fc_path, "r", encoding="utf-8") as f:
        return json.load(f)


def login():
    if os.environ.get("BEACON_AUTH_DEV") == "1":
        login_dev()
        return

    api_url = _get_api_url()
    try:
        with urllib.request.urlopen(
            f"{api_url}/api/auth/config", timeout=10, context=_get_ssl_context()
        ) as r:
            server_auth = json.loads(r.read())
    except Exception:
        server_auth = {}

    if server_auth.get("provider") == "cognito":
        login_cognito(server_auth)
        return

    use_web = "--web" in sys.argv or _firebase_config_path() is None

    if use_web:
        login_web()
        return

    _ensure_deps()
    os.environ["OAUTHLIB_RELAX_TOKEN_SCOPE"] = "1"
    from google_auth_oauthlib.flow import InstalledAppFlow

    config = _load_firebase_config()
    flow = InstalledAppFlow.from_client_config(config, scopes=SCOPES)

    print("Opening browser for Google sign-in...")
    credentials = flow.run_local_server(port=0)

    cred_path = _credentials_path()
    cred_path.parent.mkdir(parents=True, exist_ok=True)
    creds_data = {
        "token": credentials.token,
        "refresh_token": credentials.refresh_token,
        "token_uri": credentials.token_uri,
        "client_id": credentials.client_id,
        "client_secret": credentials.client_secret,
        "scopes": list(credentials.scopes or SCOPES),
    }
    with open(cred_path, "w", encoding="utf-8") as f:
        json.dump(creds_data, f, indent=2)

    email = _get_user_email(credentials)
    print(f"Logged in as: {email}")
    print(f"Credentials saved to: {cred_path}")


def login_web():
    api_url = _get_api_url()

    print("Requesting pairing code...")
    try:
        req = urllib.request.Request(f"{api_url}/api/auth/cli-start", method="POST",
                                     data=b"", headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10, context=_get_ssl_context()) as resp:
            data = json.loads(resp.read())
    except Exception as e:
        print(f"Error: Could not reach server at {api_url}: {e}")
        sys.exit(1)

    code = data["code"]
    url = data["url"]

    print(f"\nYour pairing code: {code}")
    print(f"Opening: {url}")
    print("Sign in with Google and enter the code to authorize this CLI.\n")
    webbrowser.open(url)

    print("Waiting for approval", end="", flush=True)
    unknown_polls = 0
    seen_pending = False
    deadline = time.time() + LOGIN_WAIT_SECONDS
    while time.time() < deadline:
        time.sleep(3)
        print(".", end="", flush=True)
        try:
            poll_url = f"{api_url}/api/auth/cli-poll?code={code}"
            with urllib.request.urlopen(
                poll_url, timeout=10, context=_get_ssl_context()
            ) as resp:
                result = json.loads(resp.read())
            if result.get("status") == "pending":
                seen_pending = True
            if result.get("status") == "approved":
                print(" approved!")
                cred_path = _credentials_path()
                cred_path.parent.mkdir(parents=True, exist_ok=True)
                id_token = result.get("id_token", "")
                creds_data: dict = {
                    "token": id_token,
                    "email": result.get("email", ""),
                    "web_auth": True,
                }
                if result.get("token_expiry"):
                    creds_data["token_expiry"] = result["token_expiry"]
                    creds_data["token_type"] = "beacon_cli"
                elif id_token:
                    creds_data["token_expiry"] = _decode_jwt_expiry(id_token)
                if result.get("refresh_token"):
                    creds_data["refresh_token"] = result["refresh_token"]
                with open(cred_path, "w", encoding="utf-8") as f:
                    json.dump(creds_data, f, indent=2)
                print(f"Logged in as: {result.get('email', '?')}")
                print(f"Credentials saved to: {cred_path}")
                return
        except urllib.error.HTTPError as e:
            if e.code == 410:
                print("\nCode expired. Run 'beacon auth login' again.")
                sys.exit(1)
            if e.code == 409:
                print("\nThis login code was already used, but the credentials "
                      "did not reach this terminal.")
                print("  `beacon auth login` をもう一度実行してください。")
                sys.exit(1)
            if e.code == 404:
                unknown_polls += 1
                continue
        except Exception:
            pass

    if unknown_polls and not seen_pending:
        print("\nInvalid code (a server instance never recognised it).")
        print("  発行したコードを、どのインスタンスも知らないまま締め切りを"
              "迎えました。")
        print("  `beacon auth login` をやり直してください。続くなら、サーバーが"
              "コードの保存先")
        print("  (server/cli_pairing.py が使う store_router) を読めていない"
              "疑いがあります。")
        sys.exit(1)
    print("\nTimeout. Run 'beacon auth login' again.")
    sys.exit(1)


def _git_user_email() -> str:
    import subprocess
    try:
        out = subprocess.run(
            ["git", "config", "user.email"],
            capture_output=True, text=True, timeout=5,
        )
        return (out.stdout or "").strip()
    except Exception:
        return ""


def login_dev() -> None:
    api_url = _get_api_url()
    email = os.environ.get("BEACON_DEV_EMAIL", "").strip() or _git_user_email()
    if not email:
        print("Error: dev login にはメールアドレスが必要です。")
        print("  `beacon auth login --dev --email you@example.com` のように渡すか、")
        print("  `git config user.email` を設定してください。")
        sys.exit(1)
    name = os.environ.get("BEACON_DEV_NAME", "").strip()

    payload: dict = {"email": email}
    if name:
        payload["name"] = name
    try:
        req = urllib.request.Request(
            f"{api_url}/api/auth/dev-login",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10, context=_get_ssl_context()) as resp:
            result = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        if e.code == 404:
            print(f"Error: {api_url} は dev login 非対応です。")
            print("  サーバが BEACON_LOCAL_DEV=1 で起動しているか確認してください")
            print("  (本番サーバは dev login を常に 404 にします)。")
        else:
            body = ""
            try:
                body = e.read().decode("utf-8")[:300]
            except Exception:
                pass
            print(f"Error: dev login に失敗しました (HTTP {e.code}): {body}")
        sys.exit(1)
    except Exception as e:
        print(f"Error: {api_url} に接続できません: {e}")
        sys.exit(1)

    id_token = result.get("id_token", "")
    if not id_token:
        print(f"Error: サーバ応答にトークンが含まれていません: {result}")
        sys.exit(1)

    cred_path = _credentials_path()
    cred_path.parent.mkdir(parents=True, exist_ok=True)
    creds_data: dict = {
        "token": id_token,
        "email": result.get("email", email),
        "web_auth": True,
        "token_type": "beacon_cli",
    }
    if result.get("token_expiry"):
        creds_data["token_expiry"] = result["token_expiry"]
    with open(cred_path, "w", encoding="utf-8") as f:
        json.dump(creds_data, f, indent=2)

    print(f"Logged in (dev) as: {creds_data['email']}")
    print(f"Server: {api_url}")
    print(f"Credentials saved to: {cred_path}")


def login_cognito(server_config: dict) -> None:
    import http.server
    import socket
    import threading
    import urllib.parse

    client_id = server_config.get("client_id", "")
    cognito_domain = server_config.get("cognito_domain", "")
    if not client_id or not cognito_domain:
        print(
            "Error: Server returned cognito provider but missing "
            "client_id / cognito_domain. Check Lambda env vars "
            "(BEACON_COGNITO_CLIENT_ID / BEACON_COGNITO_HOSTED_UI_DOMAIN)."
        )
        sys.exit(1)

    candidate_ports = [5173, 8080]
    port = None
    for p in candidate_ports:
        try:
            test = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            test.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            test.bind(("127.0.0.1", p))
            test.close()
            port = p
            break
        except OSError:
            continue
    if port is None:
        print(
            f"Error: All callback ports {candidate_ports} are in use. "
            "Stop processes listening on these ports and retry "
            "(or add another port to Cognito's callback_urls)."
        )
        sys.exit(1)
    redirect_uri = f"http://localhost:{port}/"

    received = {"code": None, "error": None}

    class _CognitoCallbackHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            params = urllib.parse.parse_qs(parsed.query)
            if "code" in params:
                received["code"] = params["code"][0]
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(
                    b"<!doctype html><html><head><title>Beacon login</title></head>"
                    b"<body style='font-family:sans-serif;padding:2em;text-align:center'>"
                    b"<h1>\xe2\x9c\x93 Login successful</h1>"
                    b"<p>You can close this tab and return to the terminal.</p>"
                    b"</body></html>"
                )
            elif "error" in params:
                err = params.get("error_description", params.get("error", ["unknown"]))[0]
                received["error"] = err
                self.send_response(400)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.end_headers()
                self.wfile.write(err.encode("utf-8"))
            else:
                self.send_response(404)
                self.end_headers()

        def log_message(self, fmt, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", port), _CognitoCallbackHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    login_url = (
        f"https://{cognito_domain}/login?"
        f"client_id={urllib.parse.quote(client_id)}"
        f"&response_type=code"
        f"&scope={urllib.parse.quote('openid email profile')}"
        f"&redirect_uri={urllib.parse.quote(redirect_uri)}"
    )
    print("Opening browser for Cognito sign-in...")
    print(f"If the browser does not open, visit:\n  {login_url}\n")
    webbrowser.open(login_url)
    print(f"Waiting for callback on {redirect_uri} (5 min timeout)...")

    timeout_sec = LOGIN_WAIT_SECONDS
    start = time.time()
    try:
        while received["code"] is None and received["error"] is None:
            if time.time() - start > timeout_sec:
                print("Error: Login timed out (5 minutes).")
                sys.exit(1)
            time.sleep(0.5)
    finally:
        server.shutdown()
        server.server_close()

    if received["error"]:
        print(f"Error: Cognito returned an error: {received['error']}")
        sys.exit(1)

    code = received["code"]

    token_url = f"https://{cognito_domain}/oauth2/token"
    token_body = urllib.parse.urlencode({
        "grant_type": "authorization_code",
        "client_id": client_id,
        "code": code,
        "redirect_uri": redirect_uri,
    }).encode("utf-8")
    req = urllib.request.Request(
        token_url,
        data=token_body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15, context=_get_ssl_context()) as resp:
            tokens = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        err_body = e.read().decode("utf-8", errors="replace")
        print(f"Error: token exchange failed (HTTP {e.code}): {err_body}")
        sys.exit(1)

    id_token = tokens.get("id_token", "")
    if not id_token:
        print(f"Error: token response missing id_token: {tokens}")
        sys.exit(1)

    issued_at = int(time.time())
    expires_in = int(tokens.get("expires_in", 86400))
    creds_data = {
        "provider": "cognito",
        "token": id_token,
        "id_token": id_token,
        "access_token": tokens.get("access_token", ""),
        "refresh_token": tokens.get("refresh_token", ""),
        "token_type": "cognito_id_token",
        "expires_in": expires_in,
        "issued_at": issued_at,
        "token_expiry": issued_at + expires_in,
        "web_auth": True,
        "email": _decode_jwt_email(id_token),
        "cognito_domain": cognito_domain,
        "client_id": client_id,
    }
    cred_path = _credentials_path()
    cred_path.parent.mkdir(parents=True, exist_ok=True)
    with open(cred_path, "w", encoding="utf-8") as f:
        json.dump(creds_data, f, indent=2)
    try:
        cred_path.chmod(0o600)
    except OSError:
        pass
    print(f"Logged in as: {creds_data['email'] or '<unknown email>'}")
    print(f"Credentials saved to: {cred_path}")


def _decode_jwt_email(token: str) -> str:
    import base64
    try:
        payload_b64 = token.split(".")[1]
        payload_b64 += "=" * ((4 - len(payload_b64) % 4) % 4)
        payload = json.loads(base64.urlsafe_b64decode(payload_b64))
        return payload.get("email", "")
    except Exception:
        return ""


def logout():
    cred_path = _credentials_path()
    if cred_path.exists():
        cred_path.unlink()
        print("Logged out. Credentials removed.")
    else:
        print("Not logged in.")


def status():
    creds = load_credentials()
    if creds is None:
        print("Not logged in. Run: beacon auth login")
        return

    if isinstance(creds, dict) and creds.get("web_auth"):
        print(f"Logged in as: {creds.get('email', '?')} (web auth)")
        return

    email = _get_user_email(creds)
    if email:
        print(f"Logged in as: {email}")
    else:
        print("Logged in (could not retrieve email).")


def _decode_jwt_expiry(token: str) -> int:
    try:
        import base64
        parts = token.split(".")
        if len(parts) < 2:
            return 0
        payload_b64 = parts[1] + "=" * (4 - len(parts[1]) % 4)
        payload = json.loads(base64.urlsafe_b64decode(payload_b64))
        return int(payload.get("exp", 0))
    except Exception:
        return 0


def _refresh_web_auth_token(creds_data: dict) -> dict | None:
    refresh_token = creds_data.get("refresh_token")
    if not refresh_token:
        return None

    api_key = _get_firebase_api_key_from_token(creds_data.get("token", ""))
    if not api_key:
        return None

    url = f"https://securetoken.googleapis.com/v1/token?key={api_key}"
    body = json.dumps({
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
    }).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10, context=_get_ssl_context()) as resp:
            result = json.loads(resp.read())
    except Exception:
        return None

    new_id_token = result.get("id_token", "")
    if not new_id_token:
        return None

    updated = dict(creds_data)
    updated["token"] = new_id_token
    updated["token_expiry"] = _decode_jwt_expiry(new_id_token)
    if result.get("refresh_token"):
        updated["refresh_token"] = result["refresh_token"]

    _save_credentials(updated)
    return updated


def _get_firebase_api_key_from_token(token: str) -> str | None:
    fc_path = _firebase_config_path()
    if fc_path is not None:
        try:
            with open(fc_path, "r", encoding="utf-8") as f:
                config = json.load(f)
            web = config.get("web", config)
            return web.get("apiKey") or web.get("api_key")
        except Exception:
            pass
    return None


_RENEW_WINDOW_SECONDS = 7 * 86400
_RENEW_RETRY_SECONDS = 3600
_RENEW_TIMEOUT_SECONDS = 5


def _save_credentials(creds_data: dict) -> bool:
    try:
        cred_path = _credentials_path()
        cred_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = cred_path.with_name(f"{cred_path.name}.{os.getpid()}.tmp")
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(creds_data, f, indent=2)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, cred_path)
        return True
    except OSError:
        return False


def _renew_failure_reason(exc: Exception) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        detail = ""
        try:
            detail = str(json.loads(exc.read() or b"{}").get("detail") or "")
        except Exception:
            detail = ""
        suffix = f": {detail}" if detail else ""
        if exc.code in (401, 403):
            return f"サーバーが延長を断りました (HTTP {exc.code}{suffix})"
        return f"サーバーがエラーを返しました (HTTP {exc.code}{suffix})"
    if isinstance(exc, (urllib.error.URLError, OSError)):
        return "サーバーに届きませんでした"
    return "サーバーの応答を読めませんでした"


def _maybe_renew_cli_token(creds_data: dict, now: int) -> dict:
    if creds_data.get("token_type") != "beacon_cli":
        return creds_data
    try:
        expiry = int(creds_data.get("token_expiry") or 0)
        last_attempt = int(creds_data.get("renew_attempted_at") or 0)
    except (TypeError, ValueError):
        return creds_data
    if not expiry or expiry - now > _RENEW_WINDOW_SECONDS:
        return creds_data
    if now - last_attempt < _RENEW_RETRY_SECONDS:
        return creds_data

    updated = dict(creds_data)
    updated["renew_attempted_at"] = now
    failure = ""
    try:
        req = urllib.request.Request(
            f"{_get_api_url()}/api/auth/exchange-cli-token",
            method="POST",
            data=b"",
            headers={
                "Authorization": f"Bearer {creds_data.get('token', '')}",
                "Content-Type": "application/json",
            },
        )
        with urllib.request.urlopen(
            req, timeout=_RENEW_TIMEOUT_SECONDS, context=_get_ssl_context()
        ) as resp:
            result = json.loads(resp.read())
        new_token = result.get("id_token") or ""
        new_expiry = int(result.get("token_expiry") or 0)
        if new_token.startswith("bcli.") and new_expiry > expiry:
            updated["token"] = new_token
            updated["token_expiry"] = new_expiry
            updated.pop("renew_attempted_at", None)
            updated.pop("last_renew_error", None)
            if result.get("email"):
                updated["email"] = result["email"]
        else:
            failure = "サーバーの応答に新しいログインが入っていませんでした"
    except Exception as exc:
        failure = _renew_failure_reason(exc)

    if failure:
        updated["last_renew_error"] = failure
        days_left = max(0, (expiry - now) // 86400)
        print(
            f"注意: ログインの自動延長に失敗しました ({failure})。"
            f"このままだと約 {days_left} 日でログインが切れます。"
            f"`beacon auth login` で入り直すと 30 日分に戻ります。",
            file=sys.stderr,
        )
    if not _save_credentials(updated) and not failure:
        print(
            "注意: ログインを延長しましたが、認証情報ファイルに保存できませんでした "
            f"({_credentials_path()})。書き込みの権限を確かめてください。",
            file=sys.stderr,
        )
    return updated


def load_credentials():
    cred_path = _credentials_path()
    if not cred_path.exists():
        return None

    with open(cred_path, "r", encoding="utf-8") as f:
        creds_data = json.load(f)

    if creds_data.get("web_auth"):
        expiry = creds_data.get("token_expiry") or _decode_jwt_expiry(
            creds_data.get("token", "")
        )
        now = int(time.time())
        if expiry and now >= expiry - 60:
            if creds_data.get("token_type") == "beacon_cli":
                print(
                    "Error: セッションが期限切れです。`beacon auth login` を実行してください。\n"
                    "       (Session expired. Run: beacon auth login)"
                )
                return None
            if creds_data.get("token_type") == "cognito_id_token":
                print(
                    "Error: Cognito セッションが期限切れです (24h)。"
                    "`beacon auth login` で再ログインしてください。\n"
                    "       (Cognito session expired. Run: beacon auth login)"
                )
                return None
            refreshed = _refresh_web_auth_token(creds_data)
            if refreshed:
                return refreshed
            print(
                "Error: トークンが期限切れです。`beacon auth login` を実行してください。\n"
                "       (Token expired. Run: beacon auth login)"
            )
            return None
        return _maybe_renew_cli_token(creds_data, now)

    _ensure_deps()
    import google.oauth2.credentials
    import google.auth.transport.requests

    credentials = google.oauth2.credentials.Credentials(
        token=creds_data.get("token"),
        refresh_token=creds_data.get("refresh_token"),
        token_uri=creds_data.get("token_uri"),
        client_id=creds_data.get("client_id"),
        client_secret=creds_data.get("client_secret"),
        scopes=creds_data.get("scopes"),
    )

    if credentials.refresh_token:
        try:
            credentials.refresh(google.auth.transport.requests.Request())
            creds_data["token"] = credentials.token
            if credentials.id_token:
                creds_data["id_token"] = credentials.id_token
            with open(cred_path, "w", encoding="utf-8") as f:
                json.dump(creds_data, f, indent=2)
        except Exception as e:
            print(f"Warning: Could not refresh token: {e}")
            print("Run: beacon auth login")
            return None

    return credentials


def _get_user_email(credentials) -> str | None:
    try:
        import google.auth.transport.requests

        if credentials.expired and credentials.refresh_token:
            credentials.refresh(google.auth.transport.requests.Request())

        session = google.auth.transport.requests.AuthorizedSession(credentials)
        resp = session.get("https://www.googleapis.com/oauth2/v3/userinfo")
        if resp.status_code == 200:
            return resp.json().get("email")
    except Exception:
        pass
    return None
