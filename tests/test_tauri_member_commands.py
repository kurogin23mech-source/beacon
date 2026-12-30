from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC_TAURI = ROOT / "desktop" / "src-tauri" / "src"
LIB_RS = SRC_TAURI / "lib.rs"
MEMBER_RS = SRC_TAURI / "member.rs"
CLOUD_HTTP_RS = SRC_TAURI / "cloud_http.rs"
LAYER_JS = ROOT / "desktop" / "layer.js"
DIST_HTML = ROOT / "desktop" / "dist" / "index.html"
WEB_HTML = ROOT / "server" / "static" / "index.html"


def test_member_rs_exists():
    assert MEMBER_RS.is_file(), (
        f"{MEMBER_RS} missing — Rust member bindings not created"
    )


def test_cloud_http_rs_exists():
    assert CLOUD_HTTP_RS.is_file(), (
        f"{CLOUD_HTTP_RS} missing — shared HTTP plumbing not extracted"
    )


REQUIRED_COMMANDS = [
    "cloud_list_members",
    "cloud_invite_member",
    "cloud_change_member_role",
    "cloud_remove_member",
    "cloud_create_invitation",
    "cloud_list_invitations",
    "cloud_cancel_invitation",
    "cloud_preview_invitation",
    "cloud_accept_invitation",
    "cloud_logout",
]


@pytest.fixture(scope="module")
def lib_rs_text() -> str:
    return LIB_RS.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def member_rs_text() -> str:
    return MEMBER_RS.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def layer_js_text() -> str:
    return LAYER_JS.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def dist_html_text() -> str:
    return DIST_HTML.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def web_html_text() -> str:
    return WEB_HTML.read_text(encoding="utf-8")


def _extract_invoke_handler_block(lib_rs: str) -> str:
    m = re.search(
        r"\.invoke_handler\(tauri::generate_handler!\[(.*?)\]\)",
        lib_rs,
        re.DOTALL,
    )
    assert m, "invoke_handler!(tauri::generate_handler![..]) block not found in lib.rs"
    return m.group(1)


@pytest.mark.parametrize("cmd", REQUIRED_COMMANDS)
def test_command_registered_in_invoke_handler(lib_rs_text, cmd):
    block = _extract_invoke_handler_block(lib_rs_text)
    assert (
        re.search(rf"(^|[\s,]){cmd}\b", block) is not None
        or re.search(rf"member::{cmd}\b", block) is not None
    ), (
        f"{cmd} not registered in tauri::generate_handler!. "
        f"SHARED layer.js will get 'command not found' at runtime."
    )


@pytest.mark.parametrize("cmd", REQUIRED_COMMANDS)
def test_command_has_tauri_macro(member_rs_text, cmd):
    pattern = rf"#\[tauri::command\]\s*pub fn\s+{cmd}\b"
    assert re.search(pattern, member_rs_text) is not None, (
        f"{cmd} missing #[tauri::command] + pub fn signature in member.rs"
    )


JS_INVOKE_SHAPE = [
    ("cloud_list_members", ["projectId"]),
    ("cloud_invite_member", ["projectId", "args"]),
    ("cloud_change_member_role", ["projectId", "args"]),
    ("cloud_remove_member", ["projectId", "args"]),
    ("cloud_create_invitation", ["projectId", "args"]),
    ("cloud_list_invitations", ["projectId"]),
    ("cloud_cancel_invitation", ["projectId", "args"]),
    ("cloud_preview_invitation", ["args"]),
    ("cloud_accept_invitation", ["args"]),
]


@pytest.mark.parametrize("cmd,keys", JS_INVOKE_SHAPE)
def test_layer_js_passes_expected_invoke_args(layer_js_text, cmd, keys):
    m = re.search(
        rf"invoke\(\s*['\"]" + re.escape(cmd) + r"['\"]\s*,\s*\{([^}]+)\}",
        layer_js_text,
    )
    assert m, f"layer.js does not invoke {cmd}"
    arg_block = m.group(1)
    for k in keys:
        assert re.search(rf"\b{k}\s*:", arg_block) is not None, (
            f"invoke('{cmd}', ...) missing arg `{k}` in layer.js: {arg_block!r}"
        )


def test_cloud_logout_invoked_in_layer(layer_js_text):
    assert "invoke('cloud_logout')" in layer_js_text, (
        "Sign-out path must call cloud_logout in layer.js"
    )


SHARED_INVITATION_TOKENS = [
    "createInvitation",
    "listInvitations",
    "cancelInvitation",
    "previewInvitation",
    "acceptInvitation",
    "_settingsInviteMember",
    "_settingsLoadInvitationList",
    "_settingsCancelInvitation",
    "settings-invite-url-box",
    "settings-invitation-list",
    "settings-copy-invite-url",
    "renderName",
]


@pytest.mark.parametrize("token", SHARED_INVITATION_TOKENS)
def test_dist_has_shared_invitation_token(dist_html_text, token):
    assert token in dist_html_text, (
        f"desktop/dist/index.html missing SHARED invitation token {token!r}. "
        f"Re-run `python3 desktop/build.py` after editing server/static/index.html."
    )


@pytest.mark.parametrize("token", SHARED_INVITATION_TOKENS)
def test_web_keeps_shared_invitation_token(web_html_text, token):
    assert token in web_html_text, (
        f"server/static/index.html missing {token!r} — SHARED source of truth lost"
    )


def test_dist_has_admin_and_signout_buttons(dist_html_text):
    assert 'data-action="goto-admin"' in dist_html_text
    assert 'data-action="logout"' in dist_html_text
    assert "beacon auth logout` from the terminal" not in dist_html_text, (
        "Old CLI-hint stub still in dist; PLATFORM.accountMenuItemsHTML "
        "should now render the Admin + Sign out buttons."
    )


def test_dist_has_tauri_logout_handler(dist_html_text):
    assert "invoke('cloud_logout')" in dist_html_text
    assert "Tauri-specific account-menu intercepts" in dist_html_text


LEGACY_STUB = "Member management is Web-only in this build"


def test_layer_js_no_member_throw_stub(layer_js_text):
    assert LEGACY_STUB not in layer_js_text, (
        "desktop/layer.js still throws the 'Web-only' stub for member ops; "
        "those branches must now invoke the Rust cloud_* commands."
    )


def test_dist_no_member_throw_stub(dist_html_text):
    assert LEGACY_STUB not in dist_html_text, (
        "desktop/dist/index.html still ships the 'Web-only' stub; re-run "
        "`python3 desktop/build.py` after updating desktop/layer.js."
    )


def test_member_rs_uses_shared_cloud_http(member_rs_text):
    assert "use crate::cloud_http::" in member_rs_text, (
        "member.rs should import HTTP helpers from cloud_http to keep a single "
        "auth/refresh code path."
    )
    assert "ureq::" not in member_rs_text, (
        "member.rs should not call ureq directly — go through cloud_http."
    )
