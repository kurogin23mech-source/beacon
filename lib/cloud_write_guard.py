from __future__ import annotations

import contextlib
import os
import urllib.parse

class ProdWriteBlocked(RuntimeError):
    pass


_PROD_HOSTS = frozenset({"beacon-ai.dev", "www.beacon-ai.dev"})
_PROD_HOST_SUFFIXES = (".beacon-ai.dev",)


def is_test_context() -> bool:
    if os.environ.get("BEACON_TEST_MODE") == "1":
        return True
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return True
    return False


def is_prod_api_url(url: str) -> bool:
    if not url:
        return False
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    if not host:
        return False
    if host in _PROD_HOSTS:
        return True
    return any(host.endswith(sfx) for sfx in _PROD_HOST_SUFFIXES)


_PROD_TEST_WRITE_HATCH = "BEACON_ALLOW_PROD_TEST_WRITE"

_HATCH_SCOPED_GUARDS = {
    "guard_prod_project_write": "project",
    "guard_prod_bus_write": "bus",
    "guard_prod_decision_write": "decision",
    "guard_prod_write": "writes",
    "guard_prod_read": "read",
}


def _hatch_scope() -> str:
    labels = list(dict.fromkeys(_HATCH_SCOPED_GUARDS.values()))
    if len(labels) == 1:
        return labels[0]
    return ", ".join(labels[:-1]) + " AND " + labels[-1]


def _isolation_options_note() -> str:
    return ("use the ``fake_cloud_config`` fixture (it points BEACON_PROJECT_FILE at a "
            "tmp cloud.json so _get_cloud_config_path resolves non-prod in EVERY "
            "module), force local mode with the ``isolated_project`` fixture (a tmp "
            ".beacon with no cloud.json, so _is_cloud_mode() is False), or give the "
            "ApiClient a local/sandbox base_url")


def _hatch_note() -> str:
    return (f"set {_PROD_TEST_WRITE_HATCH}=1 (this shared hatch unlocks ALL "
            f"prod test access — {_hatch_scope()} — for the process)")


def _prod_test_write_blocked(base_url: str) -> bool:
    if not is_test_context():
        return False
    if not is_prod_api_url(base_url):
        return False
    if os.environ.get(_PROD_TEST_WRITE_HATCH) == "1":
        return False
    return True


def prod_test_write_blocked(base_url: str) -> bool:
    return _prod_test_write_blocked(base_url)


def guard_prod_project_write(base_url: str) -> None:
    if not _prod_test_write_blocked(base_url):
        return
    raise ProdWriteBlocked(
        "cloud_write_guard: refusing to write a project to the production "
        f"cloud ({base_url}) from a test context. Tests must use local mode "
        "or a sandbox/staging cloud. If this test genuinely must hit prod, "
        f"{_hatch_note()} AND wrap "
        "creation in cloud_write_guard.disposable_project(...) so a crash "
        "can't leak it."
    )


def guard_prod_bus_write(base_url: str) -> None:
    if not _prod_test_write_blocked(base_url):
        return
    raise ProdWriteBlocked(
        "cloud_write_guard: refusing to post a bus event to the production "
        f"cloud ({base_url}) from a test context. Fake cloud mode the canonical "
        f"way: {_isolation_options_note()}. Unlike a prod project write, a bus "
        "write has no disposable_project teardown counterpart (bus events are "
        "server-side, not leaked directory residue). If this test genuinely must "
        f"hit the prod bus, {_hatch_note()}."
    )


def guard_prod_decision_write(base_url: str) -> None:
    if not _prod_test_write_blocked(base_url):
        return
    raise ProdWriteBlocked(
        "cloud_write_guard: refusing to append a decision to the production "
        f"cloud ({base_url}) from a test context. The decision stream is "
        "append-only — a test row cannot be deleted afterwards. Fake cloud mode "
        f"the canonical way: {_isolation_options_note()}. If this test genuinely must write to "
        f"the live stream, {_hatch_note()}; there is no teardown that can "
        "remove the row afterwards."
    )

def guard_prod_write(base_url: str, *, method: str = "", path: str = "") -> None:
    if not _prod_test_write_blocked(base_url):
        return
    where = f" ({method.upper()} {path})" if (method or path) else ""
    raise ProdWriteBlocked(
        f"cloud_write_guard: refusing a write{where} to the production cloud "
        f"({base_url}) from a test context. Fake cloud mode the canonical way: "
        f"{_isolation_options_note()}. If this test genuinely must write to the "
        f"live cloud, {_hatch_note()} — and prefer `disposable_project` so the "
        "residue is cleaned up even if the test raises."
    )


def guard_prod_read(base_url: str) -> None:
    if not _prod_test_write_blocked(base_url):
        return
    raise ProdWriteBlocked(
        "cloud_write_guard: refusing to READ from the production cloud "
        f"({base_url}) from a test context. A test whose result depends on live "
        "production state is not reproducible — it passes or fails for reasons "
        "unrelated to the change under test. Point the test at fixture data "
        "instead: stub the reader (``monkeypatch.setattr(commands_shared, "
        f"'load_project', ...)``), or {_isolation_options_note()}. "
        "If this test genuinely must read prod, "
        f"{_hatch_note()}."
    )


def _default_cleanup(client, project_id: str) -> None:
    try:
        env = client.issue_bus_envelope(
            project_id, tier="T1", actions_authorized=["project.archive"],
        )
        client.archive_project(project_id, env)
    except Exception as e:
        import sys as _sys
        print(f"cloud_write_guard: cleanup of {project_id} FAILED ({e}). "
              f"手動で archive してください: beacon project cleanup --confirm",
              file=_sys.stderr)


@contextlib.contextmanager
def disposable_project(
    client,
    project_id: str,
    name: str,
    objective: str = "",
    *,
    cleanup=None,
):
    client.create_project(project_id, name, objective)
    try:
        yield project_id
    finally:
        (cleanup or _default_cleanup)(client, project_id)
