#!/usr/bin/env python3
"""Shared CLI helpers for the beacon command modules (ms-127 e-4316).

This module holds the leaf helpers that every ``cmd_*`` family module depends
on. It grows as the god-module split proceeds; each promoted group is delimited
by a ``# --- ... ---`` / ``# ms-127 ...`` section comment. Currently:
  - project load/save, session/commit-source resolvers, changelog appender,
    write-gate helpers (e-4316);
  - cloud mode / config / API client / token / bus project-id resolution /
    persistence-poisoning (bus-origin) write defense / session-notes path
    (e-4317-foundation);
  - cross-family identity / cloud-project helpers — ``_project_id_for_ops`` /
    ``_read_credentials_for_identity`` / ``_resolve_creator_identity`` /
    ``_rename_local_project_json_for_cloud_cutover`` (e-4318-foundation).
Helpers were extracted verbatim from ``commands.py`` so the per-family
``cmd_<family>`` modules can ``from commands_shared import ...`` a single, stable
dependency without pulling in the whole ``commands.py``.

Dependency direction (ms-127 SPEC 方針4 = 循環 import を構造で防ぐ):
  commands_shared  →  core / store / work_model   (downward, leaf domain modules)
  commands.py      →  commands_shared              (upward)
  cmd_<family>.py  →  commands_shared              (upward)
``commands_shared`` MUST NOT import ``commands`` or any ``cmd_<family>`` module,
so the dependency graph stays one-directional and no cycle can form.
"""

import contextlib
import hashlib
import io
import json
import subprocess
import logging
import os
import re
import sys
import time
from typing import Callable, Optional, Tuple

from store import get_store
import core
import work_model  # ms-109 e-3559: 職種非依存の Target 正準ラベルアクセサ
import occupation  # ms-108 e-3269: 職種 ⊃ target-class 包含ゲート (_gate_target_class)
import terminal_gate as _terminal_gate  # ms-166 e-6893: 終端遷移の監査エントリ関門
import transition_approval as _ta  # ms-127 e-4849 (milestone split)
import idempotency as _idem

# ---------------------------------------------------------------------------
# Store helpers
# ---------------------------------------------------------------------------

def get_project_file():
    return os.environ.get("BEACON_PROJECT_FILE", ".beacon/project.json")


def _resolve_session_id() -> str:
    """Get the current beacon session_id, or "" if it can't be resolved.

    Returns "" on any failure so that commit/PR recording never fails just
    because session.py is misbehaving (corrupt session.json, missing .beacon/,
    test sandboxes that don't run the heartbeat). The empty string is
    the documented "no session" sentinel in core.log_commit / core.pr_add —
    those entries simply won't appear in session-log aggregation queries.

    ms-95 e-2419: bridge claim を優先する resolve_active_session_id を使う
    (= e-1331 / e-1460 で確立された "MCP bridge が listen 中の cwd では bridge
    の session_id を CLI sender にも採用する" 原則)。 これで beacon bus send で
    送った DM への reply (= recipient = parent sender) が bridge listen sid に
    一致し、 PE → LPS → PE の双方向 push が成立する。 旧実装は get_session_id を
    直叩きしていたため bridge claim を skip し、 CLI mint sid と bridge listen
    sid が乖離して reply silent failure を引き起こしていた。
    """
    try:
        import session as _session
        return _session.resolve_active_session_id()
    except Exception:
        return ""


def _resolve_commit_source() -> str:
    """Detect the source axis for a commit being recorded (ms-79 / e-1817).

    Returns one of:
      - ``"auto-op"`` when the commit is happening inside a Beacon
        Operation envelope auto-execute context (= ms-60). The detection
        keys off env vars set by the operation runner; specifically:
          * ``BEACON_OPERATION_ENVELOPE_ID``  (= active envelope token)
          * ``BEACON_OPERATION_AUTO_EXECUTE`` set to ``"1"``
      - ``""`` (empty) for the default human dialog case. The empty
        string is the documented "untagged = human" sentinel — older
        commits without the field stay as-is and continue to count as
        human in retro_query's source breakdown.

    Kept env-var-driven on purpose: the Operation runner can set the
    flag without log_commit needing to know about envelope internals,
    and tests can drive it deterministically by exporting one env var.
    """
    if os.environ.get("BEACON_OPERATION_AUTO_EXECUTE", "") == "1":
        return "auto-op"
    if os.environ.get("BEACON_OPERATION_ENVELOPE_ID", "").strip():
        return "auto-op"
    return ""


def _user_home():
    """Resolve the user home directory, honoring an explicit HOME override.

    os.path.expanduser('~') on Windows keys off USERPROFILE/HOMEDRIVE+HOMEPATH
    and ignores HOME, which breaks env-overridden contexts (tests, sandboxes)
    and any setup where HOME != USERPROFILE. Prefer HOME when it resolves to a
    real absolute directory (so a leftover msys-style '/c/...' value can't send
    writes to a bogus path); otherwise fall back to expanduser. (ms-44 e-844)
    """
    home = os.environ.get("HOME")
    if home and os.path.isabs(home) and os.path.isdir(home):
        return home
    return os.path.expanduser("~")


def load_project():
    store = get_store()
    data = store.load_project()
    core.validate_project(data)
    return data


def load_project_unsafe():
    """Load project data WITHOUT running validate_project.

    Reserved for recovery flows (`beacon doctor`, `beacon milestone purge`)
    that must keep working when the data already violates invariants —
    e.g. duplicate IDs from a hand-edit (Issue #14). All other code paths
    must continue to use load_project() so corruption is surfaced early.
    """
    store = get_store()
    return store.load_project()


# ---------------------------------------------------------------------------
# Worked-target attribution (ms-164) — the ONE CLI-context resolver every
# forward-record write (note / push / deploy / incident) routes through, so a
# record is attributed to the Target(s) the session actually advanced and can be
# reached from the root AND each child Target.
# ---------------------------------------------------------------------------

def _read_fork_target_ms_id() -> str:
    """Return ``.beacon/fork.json``'s ``target_ms_id`` (the Target a fork worktree
    exists to advance), or "" when there is no fork / it is malformed / the field
    is empty (ms-164).

    The single CLI-context fork-hint reader — resolves ``.beacon/`` from
    ``get_project_file()``'s dirname, the same way every other beacon helper does.
    ``cmd_log`` and the worked-target resolver below both read the fork hint through
    here so the "where is the fork target" knowledge lives in ONE place (the
    session-log aggregator has its own ``_read_fork_target_id(beacon_dir)`` because
    it is handed an explicit dir, not the CLI's project-file env)."""
    try:
        fork_path = os.path.join(
            os.path.dirname(get_project_file()), "fork.json")
        if not os.path.exists(fork_path):
            return ""
        with open(fork_path, "r", encoding="utf-8") as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return ""
    if not isinstance(rec, dict):
        return ""
    target = rec.get("target_ms_id")
    return target.strip() if isinstance(target, str) else ""


def resolve_worked_target_ids(data, *, entry_target_ids=None) -> list:
    """Resolve the worked-Target id set (multi) for a record written from THIS CLI
    context, routing through the single rule ``occupation.resolve_worked_targets``
    (ms-164 SPEC 方針3 / 実装順序1).

    ``entry_target_ids`` = the Targets a commit-group landed on; ``[]`` (default)
    for point-in-time records (note / incident) that carry no commit set — those
    resolve to the fork Target (in a fork worktree) or the active Target(s). Returns
    the de-duplicated id list (possibly empty when there is no fork / active Target,
    i.e. the record stays project-wide).

    Callers routed through here today: ``note`` and ``push`` records. NOT yet:
    ``deploy`` (``cmd_deploy`` still uses its own milestone-scan commit→target
    mapping — its generalisation is e-5946, a KNOWN GAP, because deploy also carries
    milestone-completion semantics that this id-only resolver does not model).

    Returns ONLY the id list. A caller that also needs ``target_source`` (e.g. to
    write it onto a record, as ``session_log.aggregate_session`` does) should call
    ``occupation.resolve_worked_targets`` DIRECTLY and read both fields, rather than
    this thin wrapper."""
    return occupation.resolve_worked_targets(
        data,
        entry_target_ids=entry_target_ids or [],
        fork_target_id=_read_fork_target_ms_id(),
    )["target_ids"]


def _local_date(iso_str: str) -> str:
    """Convert a UTC ISO8601 timestamp (e.g. '2026-05-24T23:30:00Z') to the
    operator's local YYYY-MM-DD. Empty/invalid input passes through (best-effort)."""
    import datetime as _dt
    if not iso_str:
        return ""
    try:
        s = iso_str.replace("Z", "+00:00")
        dt = _dt.datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=_dt.timezone.utc)
        return dt.astimezone().strftime("%Y-%m-%d")
    except (ValueError, TypeError):
        return iso_str[:10]


def _append_changelog(op: dict) -> None:
    """Append an operation entry to .beacon/changelog.jsonl."""
    import json as _json
    import datetime as _dt
    beacon_dir = os.path.dirname(get_project_file()) or ".beacon"
    changelog_path = os.path.join(beacon_dir, "changelog.jsonl")
    entry = {
        "ts": _dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        **op,
    }
    try:
        with open(changelog_path, "a", encoding="utf-8") as f:
            f.write(_json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass  # changelog is best-effort; never block operations


#: Re-export so existing readers of ``commands_shared._ACKNOWLEDGED_REASON`` keep
#: working. The sentinel is DECLARED in ``terminal_gate`` (ms-166 e-6893) because
#: the gate itself moved down to the stamping layer and the sentinel is the value
#: that gate produces — two declarations of the same string would let the CLI's
#: waiver text drift from what lands in ``meta.done_reason``.
_ACKNOWLEDGED_REASON = _terminal_gate.ACKNOWLEDGED_REASON


def _require_reason_or_skip(verb: str) -> str:
    """CLI adapter over ``terminal_gate.require_audit`` — env in, exit 1 out.

    ms-120 e-3906 (option B): the old design accepted ``--reason ""`` as a
    silent waiver, but an empty string is ambiguous at read time (deliberate
    waiver vs. an AI padding the flag to pass the gate) — and a warning never
    stops an AI that reads exit 0 as success. So the gate admits exactly two
    unambiguous states, and rejects the ambiguous empty:

    - Non-empty ``BEACON_REASON`` (``--reason "..."``) → accept, return it.
    - ``BEACON_ACKNOWLEDGE=1`` (``--acknowledge``) → accept, return a sentinel
      recording a *deliberate* no-reason. The intent is explicit, not inferred
      from an empty string.
    - Neither, or an empty ``BEACON_REASON`` → refuse with exit 1 and a
      recoverable message (原則 3) naming both valid paths.
    - BOTH (``--reason "..." --acknowledge``) → refuse (ms-166 e-6895). The old
      implementation read ``BEACON_ACKNOWLEDGE`` FIRST, so passing both threw the
      written reason away unread and recorded only the waiver boilerplate, with
      exit code 0 — the writer could not tell. An AI pads both flags "to be
      safe", so this was easy to hit.

    THIS FUNCTION NO LONGER OWNS THE RULE (ms-166 e-6893). It reads the env form
    the bash frontend passes and turns a refusal into ``exit 1``; the rule lives
    in ``terminal_gate.require_audit``, which the stamping layer
    (``work_model.mark_done`` / ``work_base.stamp_cancel``) also calls. That is
    why a handler calling this and a handler forgetting to now obey the same
    requirement: the second one raises from the stamp instead of silently writing
    a terminal state with an empty ``why``.

    Args:
        verb: Human-facing verb for the error message (e.g. ``"task done"``).

    Returns:
        The reason string, or the acknowledgment sentinel.
    """
    try:
        return _terminal_gate.require_audit_from_env(verb)
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)


# ms-81 e-1916: forcing function — warn (don't block) when a write targets
# a milestone whose status doesn't authorise writes per the state-machine
# CORE doc DqIvAVzDprcq6hsq0AuF §1 + §6.
#
# Per the SPEC (warning-based, not block), this emits a stderr warning that
# names the offending status and the recommended remediation, and:
#   - on an interactive tty, prompts [y/N] to let the operator decide;
#   - on a non-interactive run (no tty — Skill / hook / dispatch path),
#     proceeds after logging the warning (= 努力義務, the operator can act
#     on the audit trail later);
#   - if BEACON_BYPASS_STATUS_GATE=1, skips the prompt entirely (= explicit
#     opt-out for bulk migrations / hook bypass scenarios).
_WRITE_AUTHORISED_STATUSES = {"in_progress", "active", "observing"}


def _check_ms_status_for_write(ms: dict, op_desc: str) -> bool:
    """Return True if the write may proceed (status authorised or operator
    consented to override); False only when an interactive operator declines.
    """
    status = ms.get("status", "todo")
    if status in _WRITE_AUTHORISED_STATUSES:
        return True

    if os.environ.get("BEACON_BYPASS_STATUS_GATE", "") == "1":
        return True

    title = work_model.target_label(ms)
    ms_id = ms.get("id", "")
    print(
        f"\n[ms-81 status gate] write to a {status} milestone\n"
        f"   target:      [{ms_id}] {title}\n"
        f"   status:      {status} (writes are discouraged — see CORE doc "
        f"DqIvAVzDprcq6hsq0AuF §1)\n"
        f"   operation:   {op_desc}\n"
        f"   suggestion:  transition to active via `beacon milestone start "
        f"{ms_id}` or to observing via `beacon milestone observe {ms_id} "
        f"--reason \"...\"` first.\n"
        f"   bypass:      set BEACON_BYPASS_STATUS_GATE=1 to silence this gate "
        f"(opt-out for hooks / bulk ops).",
        file=sys.stderr,
    )

    if not sys.stdin.isatty():
        # Non-interactive: proceed after logging the warning. The forcing
        # function is the visible warning + audit trail, not a block.
        print(
            f"   (non-interactive stdin — proceeding; the warning above is "
            f"the forcing function)",
            file=sys.stderr,
        )
        return True

    try:
        response = input("   Proceed anyway? [y/N]: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print("\n   declined (no input)", file=sys.stderr)
        return False
    return response in ("y", "yes")


def save_project(data, op=None):
    core.validate_project(data)
    store = get_store()
    try:
        store.save_project(data)
    except RuntimeError as e:
        # Lost-update guard tripped (cloud mode only): the cloud changed since
        # we loaded it. Surface a clear message instead of a traceback so the
        # user knows to re-run rather than silently losing a concurrent edit.
        from store_api import ConflictError
        if isinstance(e, ConflictError):
            print(f"Error: {e}", file=sys.stderr)
            sys.exit(1)
        raise
    if op:
        _append_changelog(op)
    # ms-166 e-6599: 純粋なデータ層 seam (sales_entities.settle_gate 等) が積んだ
    # decision を、保存が成功した **後で** 書き出す。ここが唯一の flush 点なので、
    # verb ごとの溶接コードは要らない (= 新しい判断 seam を足しても cmd 層は無改造)。
    # 保存前に例外が出た経路はそもそもここへ来ないので、保存されていない判断が
    # decision として残ることは構造的に無い。
    import decision_outbox
    decision_outbox.flush(data)


def verify_cloud_write_persisted(predicate, *, what: str, reader=None) -> None:
    """After a cloud write, confirm it ACTUALLY landed (ms-166 e-6036).

    A cloud write can return 2xx yet not persist under transient server load (observed
    2026-09-03: ``beacon milestone add`` printed "Added milestone" but neither the cloud
    document nor the local mirror had it; a plain re-run fixed it — a silent write). The
    server PUT returns only ``{"status":"ok"}`` and MUTATES the body it stores (auto-sets
    ``owner`` / links accounts), so a generic whole-document hash-compare would
    false-positive. Instead the CALLER — which knows what it just wrote — passes a
    ``predicate(fresh) -> bool`` checked against a FRESH cloud read.

    ``reader`` is the fresh-read source (a 0-arg callable). Default ``load_project`` (a
    genuine GET / WS-truth in cloud mode) verifies a project-document write (milestone /
    task / target). A caller whose write lands in a DIFFERENT cloud store passes its own
    reader — e.g. ``doc add`` passes ``get_store().list_documents`` so its predicate checks
    the new doc_id, since documents are a separate collection not inside the project doc.

    Adopters so far (the two verbs implicated in the 2026-09-03 incident): ``milestone add``
    and ``doc add``. Rolling this out to every cloud mutating verb (task / target / …) is a
    deliberate follow-up (ms-166 SPEC「可能なら task/doc/target 系横断」) — the helper is the
    single place that rollout routes through, not per-verb re-implementations.

    local mode is a no-op: the local write is synchronous and the store already raises on
    failure, so there is nothing async to verify. Cloud read errors are NOT swallowed — an
    unverifiable write must not read as success (that is the very silent-non-function this
    closes), so we exit non-zero with a retry hint.

    Raises ``SystemExit(1)`` (with a retry hint) when the read-back does not reflect the
    write; returns None on success."""
    if not _is_cloud_mode():
        return
    read = reader or load_project
    try:
        fresh = read()
    except SystemExit:
        raise
    except Exception as e:
        print(f"Error: {what} を書き込みましたが、cloud 読み戻しで反映を検証できませんでした "
              f"({e})。成功と断定できないため、反映を確認して再実行してください。",
              file=sys.stderr)
        sys.exit(1)
    if not predicate(fresh):
        print(f"Error: {what} は成功を返しましたが cloud 読み戻しに現れません — "
              f"transient な書き込み失敗の可能性があります。再実行してください "
              f"(ms-166 e-6036: 書き込み系の silent 失敗検知)。", file=sys.stderr)
        sys.exit(1)


def save_project_unsafe(data, op=None):
    """Save project data WITHOUT validate_project.

    Reserved for the recovery flow where a single purge cannot make the
    project entirely clean (e.g. 3 duplicates of the same ms-id — the
    first purge leaves 2 dups, still invalid). Callers MUST run
    `beacon doctor` afterwards to confirm cleanup.
    """
    store = get_store()
    store.save_project(data)
    if op:
        _append_changelog(op)


# ---------------------------------------------------------------------------

# ms-127 e-4317-foundation: cross-family shared helpers promoted from commands.py

#

# These are the leaf helpers every cmd_<family> module needs (cloud config /

# API client / token / cloud-mode detection / bus project-id resolution /

# persistence-poisoning defense / session-notes path).

# Moved verbatim so family modules can `from commands_shared import ...`

# instead of importing commands.py (which would form a cycle — SPEC 方針4).

# ---------------------------------------------------------------------------

# --- cloud mode / config / api url / token / api client ---

def _is_cloud_mode():
    """Check if we're in cloud mode (single source of truth: cloud.json existence).

    e-1861 (ms-61): The legacy ``config.json["mode"] == "cloud"`` dual-source
    check was removed because it created a silent drift window: a sub-agent
    could overwrite ``.beacon/config.json`` to ``{"mode": "local"}`` and the
    CLI would suddenly read the stale local ``project.json`` instead of cloud,
    causing apparent user data loss (2026-06-15 incident).

    Beacon is always invoked from Claude Code, which requires internet, so
    "local mode" has no production use case. ``.beacon/cloud.json`` existence
    is now the single, structurally protected source of truth. ``BEACON_CLOUD=1``
    still forces cloud for test harnesses that mock ``cloud.json`` indirectly.

    Any ``mode`` field still sitting in legacy ``config.json`` is ignored
    (graceful — we never error, we just stop reading it). ``beacon doctor``
    surfaces the legacy field as a non-fatal migration warning.
    """
    if os.environ.get("BEACON_CLOUD") == "1":
        return True
    beacon_dir = os.path.dirname(get_project_file()) or ".beacon"
    cloud_path = os.path.join(beacon_dir, "cloud.json")
    return os.path.exists(cloud_path)

def _resolve_active_api_url() -> str:
    """Return the api_url of the active profile (ms-64 / e-1458).

    Replaces the previous ``os.environ.get("BEACON_API_URL", DEFAULT_API_URL)``
    + ``config.get("api_url", DEFAULT_API_URL)`` chain that was duplicated at
    11+ sites in this module. The profile resolver already implements the full
    precedence chain (env > cwd cloud.json > profile.json > default), so all
    sites now go through it and a single point of truth handles the precedence
    rules.

    The active profile is determined by (in order): ``--profile`` CLI arg
    (exported as ``BEACON_PROFILE`` by ``bin/beacon`` top-level), then
    ``BEACON_PROFILE`` env, then cwd ``.beacon/cloud.json`` ``profile`` field,
    then the ``default`` profile.
    """
    try:
        import profile as _profile  # type: ignore[import-not-found]
        return _profile.resolve_active_profile().api_url
    except Exception:
        # Best-effort fallback: legacy chain. Keeps CLI usable if profile.py
        # itself is unimportable for any reason (e.g. partial install).
        # NOTE (e-4775): this branch fires precisely when ``import profile``
        # failed, so we cannot borrow ``profile.DEFAULT_API_URL`` here, and we
        # must NOT recurse into ``_resolve_active_api_url()`` — that self-call
        # infinite-looped and crashed the whole CLI in partial-install / sandbox
        # environments. Mirror profile.DEFAULT_API_URL as a bare literal.
        #
        # Precedence MUST match profile._resolve_api_url (its docstring order:
        # env BEACON_API_URL > cwd cloud.json.api_url > default). Independent AX
        # review of PR #691 caught that an earlier form here seeded api_url from
        # env and then let cloud.json OVERRIDE it — inverting the chain so a
        # developer who set BEACON_API_URL would be silently pointed at
        # cloud.json's url in the fallback path. Return env first when present.
        env_url = os.environ.get("BEACON_API_URL")
        if env_url:
            return env_url
        api_url = "https://beacon-ai.dev"
        config_path = _get_cloud_config_path()
        if os.path.exists(config_path):
            try:
                with open(config_path, "r", encoding="utf-8") as f:
                    api_url = json.load(f).get("api_url", api_url)
            except Exception:
                pass
        return api_url

def _get_cloud_config_path():
    beacon_dir = os.path.dirname(get_project_file()) or ".beacon"
    return os.path.join(beacon_dir, "cloud.json")

def _extract_token(creds) -> str:
    """Extract bearer token from credentials (handles both object and dict forms)."""
    if isinstance(creds, dict):
        return creds.get("token", "") or creds.get("id_token", "")
    return (creds.id_token or creds.token) if creds else ""

def _get_api_client():
    """Create an ApiClient from cloud.json config and auth credentials.

    The ApiClient receives a TokenProvider callable instead of a static token,
    so tokens are refreshed on every API call. This prevents long-lived CLI
    sessions from failing after the initial token expires.
    """
    from auth import load_credentials
    creds = load_credentials()
    if creds is None:
        print("Not logged in. Run: beacon auth login")
        sys.exit(1)

    config_path = _get_cloud_config_path()
    if not os.path.exists(config_path):
        print("No cloud.json found. Run 'beacon cloud upload-initial' first.")
        sys.exit(1)

    with open(config_path, "r", encoding="utf-8") as f:
        config = json.load(f)

    api_url = _resolve_active_api_url()

    # Use a TokenProvider callable so each request picks up a fresh token.
    # load_credentials() refreshes OAuth tokens automatically; web_auth tokens
    # will be refreshed once _refresh_web_auth_token() support is wired in.
    def _token_provider() -> str:
        from auth import load_credentials as _load
        _creds = _load()
        return _extract_token(_creds) if _creds else ""

    from api_client import ApiClient
    return ApiClient(api_url, _token_provider), config

# --- bus project-id resolution ---

def _resolve_bus_project_id(config: dict) -> str:
    """Return the project_id the bus call should target.

    Resolution order (ms-54 e-1151):
      1. ``BEACON_BUS_PROJECT_ID`` env var — set by the dispatcher when
         the user passed ``--project <id>``. This lets a Beacon session
         post into / read from another project's bus (e.g. Mac Beacon
         session DMs a TrailNode session) without flipping cwd.
      2. ``config["project_id"]`` — the default, derived from
         ``.beacon/cloud.json`` of the current project.

    ms-97 / e-2694 dogfood fix: when an override is supplied via
    ``--project`` (= env var), pass it through
    :func:`lib.project_ref.resolve_project_ref` against the cloud
    project list so short names (= ``life-plan-simulator``) expand to
    full suffix'd ids (= ``life-plan-simulator-68c5df``). The session
    registry, DM fanout, and recipient lookups all key off the full
    id — short-name input silently misses every record. Best-effort:
    if the api client / list call is unavailable (= local-mode tests,
    offline), passthrough preserves the legacy behaviour.
    """
    override = os.environ.get("BEACON_BUS_PROJECT_ID", "").strip()
    if override:
        return _canonicalize_project_ref(override) or override
    return config.get("project_id", "")


def _canonicalize_project_ref(ref: str) -> str:
    """Best-effort short-name → full project_id expansion.

    Wraps :func:`lib.project_ref.resolve_project_ref` with a cloud-only
    lister (= ``api_client.list_projects``) and swallows transport
    errors so a network blip in the resolver never blocks the underlying
    send / fanout. Returns the resolved id, or the input unchanged when
    resolution can't run.
    """
    if not ref:
        return ref
    try:
        from project_ref import resolve_project_ref as _resolve
    except ImportError:
        from lib.project_ref import resolve_project_ref as _resolve
    lister = None
    if _is_cloud_mode():
        try:
            client, _config = _get_api_client()

            def _list() -> list:
                try:
                    return client.list_projects() or []
                except Exception:  # noqa: BLE001 — degrade to passthrough
                    return []

            lister = _list
        except Exception:  # noqa: BLE001
            lister = None
    try:
        return _resolve(ref, db_or_lister=lister)
    except ValueError:
        # Ambiguous — surface the input unchanged. The downstream call
        # (= /bus send) will hit a clearer error path
        # (= "project not found" or rejection at the server) instead of
        # the resolver hijacking error reporting.
        return ref

# --- persistence-poisoning (bus-origin) write defense (ms-54 e-1293) ---

PERSISTENCE_POISONING_AUDIT_FILE = "persistence_poisoning_audit.jsonl"

_BUS_ORIGIN_REFUSAL_MESSAGE = (
    "Error: writes from bus-origin payloads are not allowed "
    "(persistence poisoning defense)"
)


def _is_bus_origin_input() -> bool:
    """Return True iff the current invocation is marked as bus-derived.

    Read from ``BEACON_BUS_ORIGIN``. Truthy values are ``"1"`` and ``"true"``
    (case-insensitive). Everything else is treated as not-set so a
    misconfigured caller fails closed (i.e. allows the write) only when the
    flag is absent — never on a typo'd truthy value.
    """
    raw = os.environ.get("BEACON_BUS_ORIGIN", "").strip().lower()
    return raw in ("1", "true", "yes")


def _persistence_poisoning_audit_path() -> str:
    """Local jsonl path for refused bus-origin persistence attempts."""
    beacon_dir = os.path.dirname(get_project_file()) or ".beacon"
    return os.path.join(beacon_dir, PERSISTENCE_POISONING_AUDIT_FILE)


def _record_persistence_poisoning_refusal(handler: str, details: dict) -> None:
    """Append a refusal audit record to the local jsonl audit log.

    Best-effort: any IO error is swallowed (we still refuse the write — the
    audit log is forensic context, not the gate). The record schema is
    intentionally small and human-readable so an operator can grep for
    ``handler=note_add`` to see the trail.
    """
    import datetime
    try:
        record = {
            "ts": datetime.datetime.now(datetime.timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%S.%fZ"
            ),
            "handler": handler,
            "verdict": "refused",
            "reason": "bus_origin_persistence_blocked",
            "session_id": _resolve_session_id(),
            "details": details,
        }
        path = _persistence_poisoning_audit_path()
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError:
        # Audit logging is best-effort; never let it mask the refusal itself.
        pass


def _refuse_if_bus_origin(handler: str, details: dict) -> bool:
    """Refuse the current persistence call if marked bus-origin.

    Returns True iff the call was refused (caller should ``sys.exit(1)``
    immediately). When True, an audit record is written and the refusal
    message is printed to stderr.

    Handlers (``cmd_note_add``, ``cmd_doc_add``, ``cmd_doc_update``,
    ``cmd_session_end``) MUST call this BEFORE any persistence side effect.
    """
    if not _is_bus_origin_input():
        return False
    _record_persistence_poisoning_refusal(handler, details)
    print(_BUS_ORIGIN_REFUSAL_MESSAGE, file=sys.stderr)
    return True

# --- session-notes path (shared by note family + session rescue) ---

def _get_notes_path():
    beacon_dir = os.path.dirname(get_project_file()) or ".beacon"
    return os.path.join(beacon_dir, "session_notes.jsonl")


# ---------------------------------------------------------------------------

# ms-127 e-4318-foundation: cross-family identity / cloud-project helpers

# promoted from commands.py so cmd_org (org+member family) and other callers

# (deploy / cloud / bus) depend on commands_shared, not commands.py. (The trek
# family was one of them until ms-185 removed it.)

# ---------------------------------------------------------------------------

def _project_id_for_ops() -> str:
    """Return the project_id used by apply_operation for this CLI invocation.

    Local mode: project_id is irrelevant beyond changelog labeling, so we
    use the project's `name` field. Cloud mode: requires the cloud.json
    project_id which the API layer normally supplies — here we read
    .beacon/cloud.json if present, else fall back to project name.
    """
    try:
        data = load_project()
    except Exception:
        return ""
    project_file = get_project_file()
    beacon_dir = os.path.dirname(project_file) or ".beacon"
    cloud_json = os.path.join(beacon_dir, "cloud.json")
    if os.path.exists(cloud_json):
        try:
            with open(cloud_json, "r", encoding="utf-8") as f:
                return json.load(f).get("project_id", "") or data.get("name", "")
        except (OSError, json.JSONDecodeError):
            pass
    return data.get("name", "")


def _read_credentials_for_identity() -> tuple[str, str]:
    """Read (user_id, email) from the active-profile credentials.json (ms-61 / e-2132).

    Returns ``("", "")`` if no credentials file exists, the file is malformed,
    or no usable fields are present. Never raises — this is a best-effort
    fallback for ``_resolve_creator_identity``; the caller still treats
    missing email as a hard error if env is also empty.

    Implementation:
      * Resolves the credentials path via ``profile.resolve_active_profile()``
        so cwd ``cloud.json.profile`` and ``BEACON_PROFILE`` are honored.
      * Falls back to legacy ``~/.beacon/credentials.json`` if the per-profile
        path doesn't exist yet (= pre-migration installs).
      * ``user_id`` is decoded from the JWT ``sub`` claim (= Google sub, e.g.
        Cognito/Cloud Identity uid). The token is split as ``bcli.<payload>.<sig>``
        or stdlib JWT ``<header>.<payload>.<sig>``; we read the middle segment.
      * ``email`` is read from the top-level ``email`` field directly.

    Why this exists:
      ms-84 dogfood (2026-06-19) で観測された病理: fork session で
      ``BEACON_USER_EMAIL`` 設定漏れ → ``beacon trek create / join / dm send``
      が hard error。 credentials.json には email がある (= login 済) のに
      env を要求するため、 fork 経路で identity 漏れる導線が温存されていた。
      本 helper で auto-read 経路を足し、 env override は最優先のまま
      (= test / CI / multi-account 用)。
    """
    import base64
    import json as _json
    try:
        import profile as _profile
        cred_path = _profile.resolve_active_profile().credentials_path
    except Exception:
        cred_path = None

    candidates = []
    if cred_path is not None:
        candidates.append(cred_path)
    # Legacy singleton location (= pre-profile installs). Honor BEACON_HOME
    # so tests / multi-account flows can isolate it the same way the profile
    # module does (= profile._beacon_home contract).
    beacon_home = os.environ.get("BEACON_HOME") or os.path.expanduser("~/.beacon")
    candidates.append(os.path.join(beacon_home, "credentials.json"))

    for path in candidates:
        try:
            if not os.path.exists(path):
                continue
            with open(path, "r", encoding="utf-8") as f:
                data = _json.load(f)
        except Exception:
            continue

        email = (data.get("email") or "").strip()
        token = (data.get("token") or "").strip()

        # Decode token payload to recover sub (= user_id). Two formats
        # supported:
        #   * ``bcli.<payload_b64>.<sig_hex>`` — Beacon CLI long-lived token
        #     (= 2 segments after the "bcli." prefix, payload is segment[0])
        #   * ``<header>.<payload>.<sig>`` — standard 3-segment JWT (= Cognito
        #     id_token, Google id_token; payload is segment[1])
        user_id = ""
        if token:
            tok = token
            is_bcli = False
            if tok.startswith("bcli."):
                tok = tok[5:]
                is_bcli = True
            segments = tok.split(".")
            payload_b64 = ""
            if is_bcli and len(segments) >= 1:
                payload_b64 = segments[0]
            elif len(segments) >= 2:
                payload_b64 = segments[1]
            if payload_b64:
                # Re-pad base64 (JWT strips '='); urlsafe alphabet.
                padding = "=" * (-len(payload_b64) % 4)
                try:
                    payload_bytes = base64.urlsafe_b64decode(
                        payload_b64 + padding
                    )
                    payload = _json.loads(payload_bytes.decode("utf-8"))
                    user_id = str(payload.get("sub") or "").strip()
                except Exception:
                    user_id = ""

        if email or user_id:
            return user_id, email
    return "", ""


def _resolve_creator_identity() -> tuple[str, str, str]:
    """Return (user_id, email, session_id) for the calling user.

    ms-127 e-4318: promoted to commands_shared because this is a cross-family
    identity resolver — the caller may be an org command (cmd_org_create /
    cmd_org_list), a trek command, or a bus command. (The name predates the
    promotion; it resolves the acting user's identity, not a trek-specific one.)

    Resolution order (ms-61 / e-2132):
      1. Env vars (``BEACON_USER_ID`` / ``BEACON_USER_EMAIL`` / ``BEACON_SESSION_ID``)
         — highest precedence so tests, CI, multi-account flows override freely.
      2. ``credentials.json`` of the active profile (= login 済セッションは
         自動継承)。 email と user_id のうち env で埋まらなかったものだけ
         credentials から補う。 env と credentials の値が共存している場合は
         **env が勝つ**。
      3. ``whoami`` for ``user_id`` only — final fallback so dev-mode runs
         without login still produce a non-empty user_id (= just the OS user).

    Email と session_id は credentials 経路でも埋まらなければ呼び出し側で
    hard error にする (= ``BEACON_USER_EMAIL`` 要求 など)。 fabricating
    silently は member/leader 記録を破壊するので構造的に避ける。
    """
    user_id = os.environ.get("BEACON_USER_ID", "").strip()
    email = os.environ.get("BEACON_USER_EMAIL", "").strip()
    session_id = os.environ.get("BEACON_SESSION_ID", "").strip()

    # ms-61 / e-2132 — credentials.json fallback for env-missing case.
    if not email or not user_id:
        cred_user_id, cred_email = _read_credentials_for_identity()
        if not email:
            email = cred_email
        if not user_id:
            user_id = cred_user_id

    if not user_id:
        try:
            import getpass
            user_id = getpass.getuser()
        except Exception:
            user_id = ""
    return user_id, email, session_id


def _rename_local_project_json_for_cloud_cutover(project_file: str) -> Optional[str]:
    """Rename ``.beacon/project.json`` to ``.before-cloud-YYYYMMDD`` (ms-84 Phase 3).

    Idempotent insurance for the local→cloud migration: after upload-initial
    succeeds the local file becomes the silent-drift source from the moment
    of cloud cut-over (any later cloud write will not propagate to disk).
    Renaming it to a dated suffix:

      - hides it from ``beacon-find-root`` style markers (cloud.json now
        carries that role; see ``bin/beacon-find-root``);
      - keeps a one-shot recovery copy on disk (= we never ``rm``);
      - encodes the cut-over date so multiple runs (re-uploads, sandbox
        tests) do not collide.

    No-op when the source file is missing (= already cut over or never
    existed for a from-scratch cloud project). Returns the destination
    path on rename, ``None`` otherwise. Failures are logged to stderr
    but do not raise — the cut-over should not be blocked by a stat /
    rename hiccup, the user can rename manually post-hoc.
    """
    if not os.path.exists(project_file):
        return None
    import datetime as _dt
    stamp = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%d")
    base_dir = os.path.dirname(project_file) or ".beacon"
    base_name = os.path.basename(project_file)
    dest = os.path.join(base_dir, f"{base_name}.before-cloud-{stamp}")
    # If the destination already exists (= re-run on the same day), append
    # a short suffix to keep the rename idempotent without overwriting the
    # earlier recovery copy. Never delete an existing backup.
    if os.path.exists(dest):
        suffix = 1
        while os.path.exists(f"{dest}.{suffix}"):
            suffix += 1
        dest = f"{dest}.{suffix}"
    try:
        os.rename(project_file, dest)
    except OSError as exc:
        print(
            f"Warning: failed to rename {project_file} → {dest}: {exc}\n"
            f"  The cloud cut-over succeeded but the local cache is still on disk.\n"
            f"  Rename it manually to prevent drift confusion.",
            file=sys.stderr,
        )
        return None
    _append_changelog({
        "op": "cloud_cutover_rename",
        "from": project_file,
        "to": dest,
    })
    return dest


# ---------------------------------------------------------------------------
# ms-127 e-4319-foundation: cross-family untriaged-gate / dup-report / author
# helpers promoted from commands.py (used by task+entry family AND milestone /
# operation / sales). cmd_task depends on commands_shared, not commands.py.
# ---------------------------------------------------------------------------


_HUMAN_UNTRIAGED_REFUSED_MSG = (
    "Priority is required. '--untriaged' is a machine-only sentinel (issue "
    "import / review-derived / roadmap / dispatch); a human session cannot use "
    "it to defer the judgement. Choose one of: highest, high, medium, low, "
    "lowest (highest = 大目的への寄与が最大 / lowest = 最小). "
    "(If this IS an automated / AI caller running at a terminal, declare it "
    "with BEACON_SESSION_KIND=ai, or run non-interactively.)"
)


def _caller_is_human_for_untriaged() -> bool:
    """Is the --untriaged caller a human (who must be refused the bypass)?

    ms-126 philosophy fix (2026-07-29, independent review): the earlier gate
    refused the bypass only when a session opted into BEACON_SESSION_KIND=human.
    But nothing sets that flag by default, so an undeclared human at an
    interactive terminal — the exact actor the mandatory-priority forcing
    function targets — was classified as a machine and slipped straight through
    (default-OPEN hole). The --untriaged bypass is a *machine* capability (a
    machine legitimately can't judge priority); a human must pick a severity.

    So refuse the bypass by default for anything interactive, and require a
    machine to be *identifiable*:
      * explicit BEACON_SESSION_KIND=human        → human (refuse).
      * explicit non-human kind (ai / machine / …) → machine (allow; covers an
        AI that happens to run inside a PTY).
      * unset → infer from the terminal: an interactive stdin (a person typing)
        is a human (refuse); a non-interactive stdin (AI tool / pipe / CI) is a
        machine (allow).

    The polarity is deliberately opposite the ms-119 merge / approve bans (there
    an undeclared session is treated as AI to deny a privileged *human* action);
    here an undeclared *interactive* session is treated as human to deny a
    privileged *machine* bypass. That is why this does NOT reuse
    ``_session_kind_is_human`` (whose "unset = AI" default is correct for those
    bans but would re-open this hole).
    """
    kind = (os.environ.get("BEACON_SESSION_KIND", "") or "").strip().lower()
    if kind == "human":
        return True
    if kind:
        return False
    # Unset: a person typing at an interactive terminal has a tty on stdin;
    # an AI tool / pipe / CI does not. No tty (or an unreadable stdin) = not a
    # person typing = machine, so the bypass is allowed.
    try:
        return bool(sys.stdin) and sys.stdin.isatty()
    except Exception:
        return False


def _human_untriaged_bypass_refused() -> bool:
    """True when a human is trying to use the untriaged escape hatch.

    Returns True iff BOTH: the process asked for untriaged
    (BEACON_ALLOW_UNTRIAGED=1, set by the `--untriaged` flag or a manual export)
    AND the caller resolves to a human (see ``_caller_is_human_for_untriaged``:
    explicit BEACON_SESSION_KIND=human, or an undeclared *interactive* terminal).
    In that case the caller MUST be forced back onto the priority forcing
    function. Machine / AI sessions (non-interactive, or explicitly declared
    non-human) are unaffected.
    """
    allow_untriaged = os.environ.get("BEACON_ALLOW_UNTRIAGED", "") == "1"
    return allow_untriaged and _caller_is_human_for_untriaged()


def _print_residual_dups(dup_report: dict) -> None:
    """Shared tail for *_purge commands: report duplicates still present."""
    remaining: list[str] = []
    for category, dupes in dup_report.items():
        for did, n in dupes.items():
            remaining.append(f"{category[:-1]} '{did}' x{n}")
    print("  Note: residual duplicates remain — " + ", ".join(remaining))
    print("  Run `beacon doctor` to inspect and purge the next one.")


def _resolve_current_author(data: Optional[dict] = None) -> dict:
    """Return ``{"user_id", "email", "display_name"}`` for the current operator.

    ms-43 / e-2281 — mirror of the server-side ``_resolve_author`` contract
    (server/app.py L538) on the CLI side so MS / task / Operation creates
    initiated from the local CLI also stamp ``meta.author`` with the
    *human* identity rather than leaving the field absent and falling
    back to the ``"claude"`` literal in ``created_by``.

    Resolution order (= env > credentials.json > project members[]):

      1. ``BEACON_USER_ID`` / ``BEACON_USER_EMAIL`` / ``BEACON_DISPLAY_NAME``
         env vars take precedence — tests / CI / multi-account flows
         override freely without touching credentials.json.
      2. ``credentials.json`` of the active profile (= login 済セッションは
         自動継承) supplies user_id (= JWT sub claim) and email when env
         is empty. Reuses ``_read_credentials_for_identity`` so the JWT
         parsing path stays in one place.
      3. ``display_name`` is not in credentials.json. As a best-effort
         fallback, scan ``data["members"][]`` for a member whose id /
         user_id / email matches the caller and lift the member's
         ``display_name`` (or ``name``) field. Empty when no match.

    Empty fields are dropped via ``core._clean_author`` so the on-disk
    shape stays exactly ``{user_id, email, display_name}`` minus the
    empties. Unauthenticated / no-credentials local mode returns ``{}``
    — the caller passes ``author=None`` (or this empty dict, same effect)
    and the create proceeds without a ``meta.author`` field, which the
    Web UI then renders via the legacy ``created_by`` fallback.

    Best-effort: any exception in member lookup is swallowed so the
    create path never fails due to display_name resolution.
    """
    user_id = (os.environ.get("BEACON_USER_ID") or "").strip()
    email = (os.environ.get("BEACON_USER_EMAIL") or "").strip()
    display_name = (os.environ.get("BEACON_DISPLAY_NAME") or "").strip()

    # credentials.json fallback for env-missing case (ms-61 / e-2132 parity).
    if not email or not user_id:
        try:
            cred_user_id, cred_email = _read_credentials_for_identity()
            if not email:
                email = cred_email
            if not user_id:
                user_id = cred_user_id
        except Exception:
            pass

    # display_name fallback via project members[] (ms-78 e-1807 shape).
    if not display_name and isinstance(data, dict):
        try:
            members = data.get("members")
            if isinstance(members, list):
                for m in members:
                    if not isinstance(m, dict):
                        continue
                    m_uid = (m.get("user_id") or m.get("id") or "").strip()
                    m_email = (m.get("email") or "").strip()
                    if user_id and m_uid == user_id:
                        display_name = (m.get("display_name") or m.get("name")
                                        or "").strip()
                        break
                    if email and m_email and m_email == email:
                        display_name = (m.get("display_name") or m.get("name")
                                        or "").strip()
                        break
        except Exception:
            pass

    return core._clean_author({
        "user_id": user_id,
        "email": email,
        "display_name": display_name,
    })


# ---------------------------------------------------------------------------
# ms-127 e-4798: review / spec / gate leaf helpers promoted from commands.py.
# Shared foundation (triggers dir, review-due nudge firing, target-class gate,
# session-kind, SPEC lookup) used by many command families. The operation
# family (cmd_operation.py) is the immediate new consumer; milestone / target
# handlers in commands.py also call them (via re-export). review_spine /
# datetime are imported locally inside the functions, matching this file's
# leaf-only module-import discipline.
# ---------------------------------------------------------------------------

def _get_triggers_dir():
    project_dir = os.path.dirname(get_project_file())
    return os.path.join(project_dir, "triggers")


#: SPEC doc が target に紐づくときの field 名 —— **target の種類ごとに違う**。
#: milestone は ``milestone``、operation は ``operation``、data 定義 (descriptor)
#: target-class は職種中立の ``target`` を使う。
_SPEC_LINK_FIELDS = {"milestone": "milestone", "operation": "operation"}
_SPEC_LINK_FIELD_DESCRIPTOR = "target"


def _spec_doc_for_target(target_id: str, kind: "Optional[str]") -> Optional[dict]:
    """Return the first spec-scoped document attached to a target, or None.

    Single source of truth for the "spec doc attached to a target" scan (ms-119 —
    maintainability finding §2): ``_spec_exists_for_ms`` / ``_spec_exists_for_op``
    / ``_spec_exists_for_descriptor_target`` all delegate here so the scan rule
    (scope=="spec" + the right link field, transport failure swallowed) lives in
    exactly one place.

    ``kind`` decides **which field** carries the link:

    * ``"milestone"`` → ``milestone`` / ``"operation"`` → ``operation``
    * anything else (= a data 定義 descriptor target-class name such as
      ``release`` / ``contract``) → the profession-neutral ``target``
    * ``None`` → try all three, for the callers that genuinely cannot know the
      kind (only the id, which does not say whether ``rel-1`` is a descriptor
      target or a milestone).

    **なぜ kind ごとに分かれるか** (ms-119 e-7438 / 独立 AX レビュー 最終周 misleading):
    初版は ``"milestone" if kind == "milestone" else "operation"`` の 2 値だけを
    知っていた。descriptor target の has_spec 判定は別関数
    (``_spec_exists_for_descriptor_target``) が **汎用 ``target`` field** で答えて
    いたので、「SPEC が在る」と判定された descriptor target の doc を、この関数は
    ``operation`` field で探して **必ず見つけられなかった**。その結果、思想レビューの
    呼び出しを組み立てる経路 (``_fire_review_due_trigger``) が descriptor target では
    **100% 決定的に** placeholder 入りの fallback 文へ落ち、hook と Skill が
    「message には必ずそのまま実行できる呼び出しが入っている」と断定していたのが
    偽になっていた。**同じ問い (SPEC は在るか) に 2 つの関数が別の規約で答えていた**
    のが真因なので、規約をここへ畳んで両方の呼び出し元を委譲させた (hook の文面に
    「descriptor では fallback になることがあります」と書き足す形は、原因を隠した
    まま新しい descriptor kind が増えるたびに同じ穴を開ける)。

    Best-effort: transport failure → None (StoreApi rounds cloud transport
    failure to []).
    """
    if not target_id:
        return None
    if kind is None:
        fields = (_SPEC_LINK_FIELDS["milestone"], _SPEC_LINK_FIELDS["operation"],
                  _SPEC_LINK_FIELD_DESCRIPTOR)
    else:
        fields = (_SPEC_LINK_FIELDS.get(kind, _SPEC_LINK_FIELD_DESCRIPTOR),)
    try:
        docs = get_store().list_documents()
    except Exception:
        return None
    for doc in docs:
        if doc.get("scope") != "spec":
            continue
        if any(doc.get(f) == target_id for f in fields):
            return doc
    return None


def _spec_exists_for_op(op_id: str) -> bool:
    """True if any spec-scoped document is attached to op_id (delegates to the
    single-source scan _spec_doc_for_target)."""
    return _spec_doc_for_target(op_id, "operation") is not None


def _fire_review_due_trigger(target_id: str, target_kind: str, old_state: str,
                             new_state: str, *, target_title: str = "",
                             has_spec: bool = False, gated: bool = False,
                             is_completion: "Optional[bool]" = None) -> None:
    """Fire a 'review-due' trigger for a target lifecycle transition
    (ms-119 / e-3911 — the review firing spine).

    Beacon owns the target lifecycle, so a phase transition / close is a
    trigger GitHub cannot emit. On a completion-claim transition this surfaces
    the bound review(s) (see review_spine.review_bindings_for_transition):
    the 目的達成 nudge (only when the transition bypassed the approval gate) and
    the 思想 advisory (only when the target has a SPEC 原典). Empty bindings =
    no file written (routine / reversible transitions fire nothing).

    ``is_completion`` (ms-119 / e-4087):
      * ``None`` (default) — a BUILT-IN milestone / operation transition: whether
        it is a completion claim is decided by the transition_approval truth
        table (review_bindings_for_transition).
      * ``True`` — a data-defined (descriptor) target reaching done / a terminal
        phase. Its KIND is a descriptor class name the built-in truth table does
        not know, but the 節目 is the same completion claim, so bind the reviews
        directly (review_bindings_for_completion).
      * ``False`` — a descriptor transition that is NOT a completion (early phase
        advance): fire nothing.

    Advisory only — never blocks the transition. The blocking mechanism for
    目的達成 is the approval entry from e-3912, not this trigger.
    """
    import review_spine
    if is_completion is None:
        bindings = review_spine.review_bindings_for_transition(
            target_kind, old_state, new_state, has_spec=has_spec, gated=gated)
    elif is_completion:
        bindings = review_spine.review_bindings_for_completion(
            has_spec=has_spec, gated=gated)
    else:
        bindings = []
    if not bindings:
        return
    triggers_dir = _get_triggers_dir()
    os.makedirs(triggers_dir, exist_ok=True)
    # **呼び出しを綴る前に、その呼び出しが通るかを確かめる** (ms-119 e-7438 /
    # 独立 AX レビュー)。`--target` を取る経路 (思想の whole-target 収集・目的達成の
    # 証拠生成) はどちらも `core._find_approval_target` で target を引くので、
    # **それが引けない種類 (data 定義 descriptor target-class 等) では実行が rc=1
    # になる**。hook と Skill は「穴の無い /beacon-review-run の行はそのまま
    # コピーして実行してよい」と言うので、穴を開けずに綴れるのは実行できる行だけ。
    #
    # 判定は **実行側と同じ関数に訊く** (支持する種類の表をここに写すと、実行側が
    # 対応を広げたときに片方だけ古くなる)。ループの前で 1 回だけ計算し、
    # **message が綴る全種別がこれを共有する** —— 初版は思想分岐の中だけで確かめて
    # いたので、同じ message の目的達成行は穴なしで綴られたまま実行は落ちた
    # (独立 AX レビュー 収束周。契約を書いた側が 2 行のうち 1 行しか守っていなかった)。
    addressable = True
    try:
        core._find_approval_target(load_project(), target_id)
    except BaseException:
        addressable = False
    parts = []
    for b in bindings:
        if b["review"] == review_spine.REVIEW_ATTAINMENT:
            # ms-119 e-4005: the 目的達成 review auto-fires at the close 節目 and
            # points at the INDEPENDENT evidence generation (a context-zero judge
            # verifies the SPEC against real code); the human owns the verdict.
            if not addressable:
                # 承認の経路が引けない種類の target (data 定義 descriptor 等)。
                # `--type attainment --target <id>` は実行すると rc=1 になるので、
                # **穴の無い行として綴らない** (綴ると「そのままコピーして実行して
                # よい」の契約を破る)。
                parts.append(
                    f"目的達成レビュー: {target_id} は目的達成レビューの承認経路が"
                    f"引けない種類の target なので、`/beacon-review-run --type "
                    f"attainment --target <この種類に対応したら使えます>` は今は"
                    f"実行できません (完了主張の記録は残っています)。")
            elif b.get("gated"):
                parts.append(
                    f"目的達成レビュー (target が目的を果たしたか、証拠は独立 judge・"
                    f"verdict は人間): {target_id} の完了は承認待ちです。"
                    f"`/beacon-review-run --type attainment --target {target_id}` で"
                    f"文脈ゼロの独立 judge に SPEC × 実コードを検証させ証拠を作り、"
                    f"人間が `beacon target approve` で確定してください。")
            else:
                parts.append(
                    f"目的達成レビュー (target が目的を果たしたか、証拠は独立 judge・"
                    f"verdict は人間): 完了主張がゲートを経ずに適用されました。"
                    f"`/beacon-review-run --type attainment --target {target_id}` で"
                    f"独立 judge に振り返り証拠を作らせ、次からは `beacon milestone done "
                    f"{target_id} --review` でゲート経由に。")
        elif b["review"] == review_spine.REVIEW_PHILOSOPHY:
            # ms-119 e-7438: **ここが思想レビューの呼び出しを綴る唯一の場所**。
            # 発火時点でこの関数は target_id も (binding が立つ前提である) SPEC
            # doc も知っているので、**そのままコピーして実行できる完全な呼び出し**
            # を組み立てる。
            #
            # 以前は `--origin-doc <spec-doc-id>` だけを綴っていた。原典は埋まって
            # いない placeholder、artifact 源 (--pr / --diff-ref / --target) は
            # 一言も無い —— つまり **この message のとおりに実行すると必ず rc=1**
            # だった (2026-11-11 実測: "pass --pr <n> or --diff-ref ... or
            # --target ... to collect the artifact")。節目から思想レビューを撃つ
            # 入口は hook / この message / Skill の 3 つで、3 つすべてが落ちる
            # 呼び出しを指示していたので、**kernel のコードを読んで自分で組み立て
            # た場合だけ実行できる**状態だった (独立思想レビュー medium)。
            #
            # close 節目は 1 変更ではなく target 全体を見るので artifact 源は
            # `--target` (whole-target、e-4196)。SPEC doc の解決は
            # `_spec_doc_for_target` (走査規則の唯一の持ち主) に委ねる。
            spec_doc = _spec_doc_for_target(target_id, target_kind)
            doc_id = (spec_doc or {}).get("doc_id", "")
            # **呼び出しを綴る前に、その呼び出しが通るかを確かめる** (ms-119 e-7438 /
            # 独立 AX レビュー 最終周)。`--target` で whole-target artifact を集める
            # 経路は `core._find_approval_target` で target を引くので、**それが
            # 引けない種類 (data 定義 descriptor target-class 等) では、原典が
            # 解決できても実行は rc=1 になる**。「そのまま実行できる」と断定する
            # 文面を出す条件は「原典が在る」だけでは足りない。
            #
            # 判定は **collector と同じ関数に訊く** (支持する種類の表をここに写すと、
            # collector が対応を広げたときに片方だけ古くなる)。
            if doc_id and addressable:
                parts.append(
                    f"思想レビュー (実装が原典 = SPEC / vision の精神通りか、助言・非 "
                    f"blocking): `/beacon-review-run --type philosophy --origin-doc "
                    f"{doc_id} --target {target_id}` で文脈ゼロの独立 judge に SPEC を"
                    f"渡し {target_id} の実装 drift を確認してください。")
            elif not doc_id:
                # 原典 doc を解決できなかった (= cloud 不通など)。**placeholder を
                # 綴って「実行できる呼び出し」を名乗らない** — 何が足りないかと、
                # それをどう埋めるかだけを言う。
                parts.append(
                    f"思想レビュー (実装が原典 = SPEC / vision の精神通りか、助言・非 "
                    f"blocking): {target_id} の SPEC doc を解決できなかったため完全な"
                    f"呼び出しを組み立てられません。`beacon doc list --scope spec` で"
                    f"原典の doc-id を確認し、`/beacon-review-run --type philosophy "
                    f"--origin-doc <その doc-id> --target {target_id}` を実行して"
                    f"ください。")
            else:
                # 原典は在るが、この target は `--target` で差分を集められない
                # (whole-target collector が引けない種類)。原典 doc-id は分かって
                # いるので伝えるが、**「そのまま実行できる」とは言わない** — 代わりに
                # artifact 源を自分で選ぶ必要があることを言う。
                parts.append(
                    f"思想レビュー (実装が原典 = SPEC / vision の精神通りか、助言・非 "
                    f"blocking): 原典は {doc_id} ですが、{target_id} は `--target` で"
                    f"差分を集められない種類の target なので、そのまま実行できる"
                    f"呼び出しを組み立てられません。artifact 源を自分で選んで "
                    f"`/beacon-review-run --type philosophy --origin-doc {doc_id} "
                    f"--diff-ref <base...head>` のように実行してください "
                    f"(whole-target 収集の対応種類を広げるのは別の作業)。")
    import datetime
    trigger_data = {
        "name": f"review-due-{target_id}",
        "kind": "review-due",
        "target_id": target_id,
        "target_kind": target_kind,
        "old_state": old_state,
        "new_state": new_state,
        "bindings": [b["review"] for b in bindings],
        "gated": gated,
        "message": f"{target_id} \"{target_title}\" が {old_state} -> {new_state} "
                   f"(完了主張) に遷移しました。節目のレビュー: " + " / ".join(parts),
        "created_at": datetime.datetime.now().isoformat(),
    }
    trigger_path = os.path.join(triggers_dir, f"review-due-{target_id}.json")
    with open(trigger_path, "w", encoding="utf-8") as f:
        json.dump(trigger_data, f, ensure_ascii=False)
        f.write("\n")


def _stdin_is_a_terminal() -> bool:
    """標準入力が端末 (人が打っている) か。読めなければ False。"""
    try:
        return bool(sys.stdin) and sys.stdin.isatty()
    except Exception:
        return False


def _ai_runtime_marker_present() -> bool:
    """AI エージェントの実行環境が立てる目印があるか (Claude Code の ``CLAUDECODE``)。"""
    return bool((os.environ.get("CLAUDECODE", "") or "").strip())


def _human_claim_corroborated() -> bool:
    """「人間のセッション」という申告に **申告以外の材料** があるか (ms-119 e-7442)。

    ``BEACON_SESSION_KIND=human`` は呼び出したプロセス自身の環境変数で、AI が自分で
    立てられる。立てて承認すると、記録上は人間の承認と区別が付かなかった
    (2026-11-11 の独立思想レビュー / 目的達成 judge が実証)。

    申告に加えて 2 つを見る:
      * 標準入力が端末か (AI のツール実行やパイプには端末が無い)
      * AI エージェントの実行環境の目印 (``CLAUDECODE``) が **無い** か

    **これは偽造できない裏付けではない** (PR #856 独立 AX が実測)。擬似端末を張り
    (``script``)、目印の環境変数を消せば満たせる。手元のプロセスが持つ材料だけでは、
    偽造できない「人間の証明」は原理的に作れない。この判定が保証するのは
    **「何もしていない AI の申告は、人間の判断と同形では残らない」** ところまでで、
    人間の判断として残すには擬似端末と目印の消去を **意図して** 行う必要がある
    (= 偽装が偶然ではなく意図になる)。

    これは **関門ではない** (端末の無い人間の打ち方 —— Claude Code の ``!`` 経由
    など —— を止めないため、関門は従来どおり申告で開く)。記録の帰属を決める材料。
    """
    return (_session_kind_is_human() and _stdin_is_a_terminal()
            and not _ai_runtime_marker_present())


def human_session_signal() -> str:
    """申告で人間として通ったときの監査記録の signal (ms-119 e-7442)。

    申告以外の材料が揃えば ``human-session``、申告だけなら ``human-session-unverified``。
    後者は「人間が端末以外から打った」と「AI が環境変数を立てた」のどちらとも
    区別できない、という事実をそのまま記録に残す (人間の承認と同形にしない)。
    """
    return "human-session" if _human_claim_corroborated() else "human-session-unverified"


def human_claim_provenance() -> dict:
    """記録に載せる「人間の申告の材料」(ms-119 e-7442)。**1 回だけ測って** 返す。

    signal と、その判定に使った材料を同じ測定から組む。記録ごとに別々に測ると、
    signal=human-session なのに stdin_tty=false のような食い違った記録が作れる
    (PR #856 独立保守性)。
    """
    tty = _stdin_is_a_terminal()
    marker = _ai_runtime_marker_present()
    corroborated = _session_kind_is_human() and tty and not marker
    return {"signal": "human-session" if corroborated else "human-session-unverified",
            "stdin_tty": tty, "ai_runtime_marker": marker}


def _session_kind_is_human() -> bool:
    """True when the calling session declares itself human-driven.

    Default (unset ``BEACON_SESSION_KIND``) is treated as AI for safety, the
    same convention as the PR merge ban (see ``_ai_session_merge_ban_active``).

    ⚠ Divergent twin: ``_caller_is_human_for_untriaged`` (near the top of this
    module) answers the same "is the caller human?" question with the OPPOSITE
    default for an undeclared session — there an undeclared *interactive*
    terminal is treated as human (to deny a privileged *machine* bypass), the
    reverse of this "unset = AI" default (which denies a privileged *human*
    action). Do NOT reuse this helper for the untriaged forcing-function gate,
    and if you change this default, re-check that twin — the two polarities are
    intentional and live far apart (ms-126 philosophy fix).
    """
    return (os.environ.get("BEACON_SESSION_KIND", "") or "").strip().lower() == "human"


def _ai_session_direct_completion_ban_active() -> bool:
    """ms-119 / e-4008 — refuse an AI session's gate-bypassing direct completion.

    The 目的達成 approval gate (e-3912) was *opt-in*: `beacon milestone done`
    (and `beacon operation close`) applied the completion immediately and only
    left an advisory nudge, so the blocking review was skippable by just not
    passing ``--review``. The independent attainment review flagged this
    (AC2 gap(a)): "構造発火・非迂回" cannot hold while the default completion
    path bypasses the gate.

    This makes the gate non-bypassable *for AI sessions*: a direct completion
    (no ``--review``) is refused unless an explicit human signal is present.
    Humans still own the straight-line path (they own the verdict); the AI must
    route through the gate (``--review`` → human ``beacon target approve``).

      * ``BEACON_TARGET_COMPLETE_USER_OVERRIDE=1`` — user explicit opt-in for a
        one-off straight completion.
      * ``BEACON_SESSION_KIND=human`` — non-AI session (straight terminal use).

    Returns True if the ban fires. The ``--review`` gated path never reaches
    this check (it is the sanctioned route), so it is unaffected.
    """
    if os.environ.get("BEACON_TARGET_COMPLETE_USER_OVERRIDE", "") == "1":
        return False
    return not _session_kind_is_human()


def _self_close_ban_refuse(target_id: str, action: str, retry_cmd: str) -> None:
    """Print the Scope-B anti-self-close refusal for a target-class that carries
    the lightweight structural gate (acquisition / descriptor, ms-142 T3 / e-5158)
    and exit non-zero. Single source for the two verbs so the "Paths forward" text
    cannot drift between them (T3 maintainability review §6). Names the concrete
    RETRY invocation so a context-zero agent can act directly from the error, not
    just learn which env var exists (T3 AX review, principle 3).

    ``action`` is the human phrase for what is refused ("marking X done" /
    "closing X"); ``retry_cmd`` is the original command to re-run under a signal.
    Callers guard with ``_ai_session_direct_completion_ban_active()`` before
    calling this (it always exits)."""
    print(
        f"Error: {action} directly from an AI session is refused "
        "(ms-142 T3 anti-self-close gate — completion needs a human signal).\n"
        "  Paths forward (= one of these):\n"
        f"    1. BEACON_TARGET_COMPLETE_USER_OVERRIDE=1 {retry_cmd}\n"
        "       (explicit one-off user opt-in for this completion)\n"
        "    2. BEACON_SESSION_KIND=human — declare the session human-driven, "
        "then re-run.",
        file=sys.stderr,
    )
    sys.exit(2)


def _gate_target_class(data: dict, kind: str) -> None:
    """Enforce profession ⊃ target-class containment before creating a target
    (ms-115 e-3785). Prints the guidance-rich block message and exits non-zero
    when the project's profession does not own ``kind`` — so a wrong-profession
    create fails structurally instead of producing an invisible ghost target."""
    try:
        occupation.assert_target_class_owned(data, kind)
    except occupation.TargetClassProfessionError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


# ---------------------------------------------------------------------------
# ms-127 e-4803: bus budget / recipient / identity leaf helpers promoted from
# commands.py. Shared foundation used by both the bus family (cmd_bus.py) and a
# few commands.py callers (cmd_acquisition_attack_list_send /
# _check_recipient_live_health; _arm_for_trek was a third until ms-185 e-7070
# removed it with lib/cmd_trek.py). The 6 identity/swap/budget-path helpers below
# are pulled in transitively by _resolve_recipient_live / _read_bus_budget /
# _write_bus_budget, so they must live here too (a commands_shared resident
# cannot reach back into cmd_bus without forming a cycle). importlib is a local
# import inside _resolve_recipient_live, matching the leaf-only discipline.
# ---------------------------------------------------------------------------

def _get_bus_budget_path() -> str:
    """Resolve .beacon/bus-budget.json under the current project root.

    ``BEACON_BUS_BUDGET_PATH`` overrides the location, exactly as
    ``BEACON_BUS_SENT_LOG_PATH`` does for the sibling send-guard file below
    (ms-141 e-4965). ms-166 e-6621: without an override the only way to keep a
    test off the real repo ``.beacon/`` was for that test to set
    ``BEACON_PROJECT_FILE`` itself, so every code path that grants budget had to
    be isolated by hand at every call site. The case that forced this (all three
    actors are since gone — ms-185 removed the Trek CLI — but the shape is the
    reason the override exists): ``cmd_trek_join`` reached ``_arm_for_trek``,
    which wrote an unconditional 20-turn grant, and tests/test_trek_cli_cloud.py
    drove it with no isolation — leaving a ``trek_id: tk-fake01`` budget in the
    developer's working copy that made the NEXT run treat sends as autonomous and
    refuse them (bus tests failing by the dozen, locally only; CI starts from a
    clean checkout and stayed green).

    An override plus one autouse fixture closes the whole class, including code
    paths added later, instead of asking each new test to remember."""
    override = os.environ.get("BEACON_BUS_BUDGET_PATH", "").strip()
    if override:
        return override
    beacon_dir = os.path.dirname(get_project_file()) or ".beacon"
    return os.path.join(beacon_dir, "bus-budget.json")


def _read_bus_budget() -> Optional[dict]:
    path = _get_bus_budget_path()
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        # Treat a corrupted budget file as "no budget granted" — the gate
        # is fail-closed: sends refused until a human re-grants.
        return None


def _write_bus_budget(data: dict) -> None:
    path = _get_bus_budget_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# ms-141 / e-4965: client-side recent-send guard for idempotent DM sends.
#
# The server only dedups on client_event_id when is_retry=true (app.py), so a
# naive re-run of `beacon bus send` (fresh key, is_retry=false) always creates a
# true duplicate. This guard makes an *accidental identical re-send* idempotent
# by DEFAULT without any server change: `beacon bus send` records a fingerprint
# (project + channel + recipient + payload) of each dm send in a small cwd-local
# log; a second send with the same fingerprint within a short window returns the
# first send's result verbatim instead of posting again. Scoped to channel="dm"
# because non-dm channels (operation-trigger / heartbeat) legitimately
# repeat identical payloads. `--allow-duplicate` bypasses the guard for an
# intentional resend (AX: auto-correct the common accidental case, keep an
# explicit escape for the rare intentional one).
# ---------------------------------------------------------------------------
_BUS_DEDUP_WINDOW_DEFAULT = 90   # seconds; accidental re-runs are seconds apart
_BUS_SENT_LOG_MAX = 30           # keep only the most-recent N sends


def _get_bus_sent_log_path() -> str:
    """Resolve .beacon/bus-sent-log.json under the current project root.

    ``BEACON_BUS_SENT_LOG_PATH`` overrides the location (tests point it at a
    per-test tmp file so the guard never writes the real repo .beacon/ or
    cross-contaminates other tests)."""
    override = os.environ.get("BEACON_BUS_SENT_LOG_PATH", "").strip()
    if override:
        return override
    beacon_dir = os.path.dirname(get_project_file()) or ".beacon"
    return os.path.join(beacon_dir, "bus-sent-log.json")


def _read_bus_sent_log() -> list:
    path = _get_bus_sent_log_path()
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        # A corrupted log just means "no recent-send memory" — fail open so the
        # guard never blocks a legitimate send on a bad file.
        return []


def _write_bus_sent_log(entries: list) -> None:
    path = _get_bus_sent_log_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(entries[-_BUS_SENT_LOG_MAX:], f, ensure_ascii=False, indent=2)


def _bus_dedup_window_seconds() -> int:
    """Recent-send window in seconds. 0 or negative disables the guard."""
    raw = os.environ.get("BEACON_BUS_DEDUP_WINDOW_SEC", "").strip()
    if raw:
        try:
            return int(raw)
        except ValueError:
            return _BUS_DEDUP_WINDOW_DEFAULT
    return _BUS_DEDUP_WINDOW_DEFAULT


def _bus_send_fingerprint(
    *, project_id: str, channel: str, recipient: str,
    recipient_user: str, payload_raw: str,
) -> str:
    """Stable fingerprint of a logical send (user-intent parts only, not the
    metadata the CLI stamps onto the payload afterwards)."""
    basis = "|".join([
        project_id or "", channel or "", recipient or "",
        recipient_user or "", payload_raw or "",
    ])
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:16]


def _bus_find_recent_send(
    entries: list, fingerprint: str, window_sec: int, now: float,
) -> Optional[dict]:
    """Return the most-recent log entry matching ``fingerprint`` if it is within
    ``window_sec`` of ``now``, else None. Pure (now/window injected) so the
    staleness boundary is unit-testable. window_sec <= 0 disables the guard."""
    if window_sec <= 0 or not fingerprint:
        return None
    for e in reversed(entries):
        if e.get("fingerprint") != fingerprint:
            continue
        # The most-recent match decides: if it is stale, older ones are too.
        try:
            ts = float(e.get("ts") or 0)
        except (TypeError, ValueError):
            return None
        return e if (now - ts) <= window_sec else None
    return None


def _bus_recent_send_record(fingerprint: str, event: dict) -> None:
    """Append a successful send to the recent-send log so a later identical
    re-send is recognised by ``_bus_find_recent_send``. Paired with the guard
    check in cmd_bus_send — keep the stored shape (fingerprint / ts / event /
    event_id) in sync with what the lookup reads. Best-effort: a log-write
    failure must never break a send that already landed on the server."""
    if not fingerprint:
        return
    try:
        log = _read_bus_sent_log()
        log.append({
            "fingerprint": fingerprint,
            "ts": time.time(),
            "event": event,
            "event_id": (event or {}).get("event_id", ""),
        })
        _write_bus_sent_log(log)
    except Exception:
        pass


def dm_sent_rows(events: list, my_sid: str, limit: int = 20) -> list:
    """ms-141 / e-4966: build the sender-side "DMs I sent" audit rows.

    Pure function (no IO) so the shaping + duplicate detection is unit-testable.
    ``events`` is the raw list from ``list_bus_events(channel="dm")``; keep only
    the ones this session sent (``sender_session_id == my_sid``), newest first,
    cap at ``limit``. Each row carries the receipt fields already on the event
    (created_at = sent, delivered_at, opened_at) plus a ``duplicate`` flag =
    the same (recipient, text) appears more than once in the shown set (the
    "did I send the same DM twice recently?" signal — the shown recent window
    stands in for "short time").
    """
    mine = [
        e for e in (events or [])
        if str((e or {}).get("sender_session_id") or "") == (my_sid or "")
    ]
    mine.sort(key=lambda e: str((e or {}).get("created_at") or ""), reverse=True)
    mine = mine[: max(int(limit), 0)] if limit else mine
    rows = []
    for e in mine:
        p = (e or {}).get("payload") or {}
        _rsid = p.get("recipient_session_id") or ""
        _ruid = p.get("recipient_user_id") or ""
        rows.append({
            "event_id": (e or {}).get("event_id", ""),
            # AX (PR #622): keep the id type unambiguous for a follow-up
            # `dm send --to` (session-scoped) vs `--to-user` (user-scoped) —
            # a caller must not have to guess which kind `recipient` is.
            "recipient_session_id": _rsid,
            "recipient_user_id": _ruid,
            "recipient": _rsid or _ruid or "",  # display convenience
            "text": p.get("text") or "",
            "created_at": (e or {}).get("created_at", ""),
            "delivered_at": (e or {}).get("delivered_at", ""),
            "opened_at": (e or {}).get("opened_at", ""),
            "duplicate": False,
        })
    # Flag same (recipient, text) appearing more than once in the shown set.
    seen: dict = {}
    for r in rows:
        seen[(r["recipient"], r["text"])] = seen.get(
            (r["recipient"], r["text"]), 0) + 1
    for r in rows:
        if seen.get((r["recipient"], r["text"]), 0) > 1:
            r["duplicate"] = True
    return rows


def _bus_auto_execute_channels(data: dict) -> list:
    """Read the allowlist from a project.json dict, with type guard.

    Anything other than a list of strings is treated as an empty list — the
    safe default. We coerce on read rather than on write so a hand-edited
    project.json with the wrong shape never silently lets auto-execute slip
    through; the user sees "no channels are armed" until they re-add via CLI.
    """
    raw = data.get("bus_auto_execute_channels")
    if not isinstance(raw, list):
        return []
    return [c for c in raw if isinstance(c, str) and c]


# ms-166 e-6937: ``_mirror_auto_execute_channels_to_local`` を撤去した。
#
# これは bus の自動実行許可リストだけを ``.beacon/project.json`` に部分的に書き戻す
# ヘルパで、その存在理由は docstring にこう書かれていた: 「cloud mode では
# save_project はクラウドにしか PUT せず、ローカルのファイルは init 時の古い写しの
# まま更新されない (StoreApi.save_project doesn't mirror)」。
#
# **その前提は e-746 (ms-95) の時点で失効していた** —— StoreApi.save_project は
# それ以降、書き込みのたびに文書全体をローカルへ写している。3 箇所の呼び出しは
# すべて ``data["bus_auto_execute_channels"] = channels`` を入れた直後の
# ``save_project(data)`` の後に置かれていたので、同じ値を 2 度書いていた。
#
# 残っていた害は 3 つ:
#   * 原子的でない (``open(..., "w")`` で直書き) —— 他のミラー書き込みはすべて
#     一時ファイル + ``os.replace`` なのに、ここだけ途中で落ちると壊れた JSON が残る
#   * 置き場の解決が cwd 相対 (``.beacon/project.json``) なので、サブディレクトリから
#     叩くと **別の場所に書いていた** (store 側は root を上に辿って解決する)
#   * 「ミラーを書く口」が 2 つあるため、片方を安全にしても、もう片方が同じファイルを
#     別の作法で触る形が残った (独立保守性レビュー high)
#
# ミラーを書く口は :func:`local_writer.write_mirror_if_changed` 1 つだけになった。
# 「許可リストを書いたら hook が読める」という契約は、ヘルパではなく **実際の
# 書き込み経路** (save_project → ミラー) で測っている
# (tests/test_bus_auto_execute_allowlist.py)。


def _row_owner_identity(row: dict) -> Tuple[str, str]:
    """Extract (user_id, email) from a directory row, normalised to strings.

    Both fields are best-effort: the server stamps ``user_id`` at the top
    level of each session document (= ms-70 / e-1713 path); ``actor.email``
    arrives via ``stamp_session_actor_email`` (ms-54 / e-1349) on bridge
    boot. Either one alone is enough to recognise "same user" for the
    auto-swap decision; we accept both so e-2280 swap works across the
    full deployment surface even if one field is unset on legacy bridges.
    """
    uid = str(row.get("user_id") or "").strip()
    actor = row.get("actor") if isinstance(row.get("actor"), dict) else {}
    email = str(actor.get("email") or "").strip()
    return (uid, email)


def _identity_matches(a: Tuple[str, str], b: Tuple[str, str]) -> bool:
    """Same-user check: any non-empty field matches on both sides.

    Conservative: an empty pair on either side is never a match (so we
    never auto-swap into a row whose owner we cannot identify). Either
    user_id OR email matching is sufficient — this tolerates legacy
    bridges that only stamp one of the two.
    """
    a_uid, a_email = a
    b_uid, b_email = b
    if a_uid and b_uid and a_uid == b_uid:
        return True
    if a_email and b_email and a_email == b_email:
        return True
    return False


def _find_stale_recipient_identity(
    recipient: str, helpers
) -> Optional[Tuple[str, str]]:
    """Look up the (user_id, email) the stale recipient sid belonged to.

    Live+healthy directory excludes the stale sid (by definition — that's
    why we're here). We query the broader directory (no healthy filter,
    wider since_min) to recover the dead session's owner identity, so
    the swap candidate search has something to match against.

    Returns ``None`` if the sid can't be found in the broader directory
    either — that means we don't know who owned it (= stamp was lost
    or the sid was synthetic / never registered). In that case we fall
    through to the existing soft-warn path; auto-swap is unsafe without
    a confirmed owner identity.
    """
    try:
        rows = helpers.discover_and_aggregate(healthy=False, since_min=1440)
    except Exception:
        return None
    for row in rows:
        if row.get("session_id") == recipient:
            ident = _row_owner_identity(row)
            if ident[0] or ident[1]:
                return ident
            return None
    return None


def _find_swap_candidate(
    stale_recipient: str,
    healthy_rows: list,
    helpers,
) -> Optional[dict]:
    """Pick a same-user live+healthy session to swap the stale sid to.

    Rules (intentionally narrow to keep auto-swap conservative):
      * Stale recipient's owner identity must be recoverable (= we need
        a user_id or email to match on).
      * Among healthy rows, count rows that match that identity AND are
        not the stale sid itself.
      * Exactly 1 match → return it (= unambiguous swap).
      * 0 or 2+ matches → return None (fall through to soft warn; we
        will not guess between multiple live sessions of the same user).

    The 2+ case matters: the same user can hold multiple concurrent
    bclaude sessions on different worktrees / machines. Without further
    context (cwd, machine, agent) we can't tell which one the sender
    "meant", so we refuse to guess and let the sender re-pick.
    """
    stale_ident = _find_stale_recipient_identity(stale_recipient, helpers)
    if stale_ident is None:
        return None
    matches = []
    for row in healthy_rows:
        if row.get("session_id") == stale_recipient:
            continue
        if _identity_matches(_row_owner_identity(row), stale_ident):
            matches.append(row)
    if len(matches) == 1:
        return matches[0]
    return None


def _resolve_recipient_email_via_self_sessions(recipient: str) -> str:
    """Return an email for ``recipient`` iff it is one of the caller's OWN sessions.

    e-3880: the live-directory path (``_resolve_recipient_live``) only surfaces
    ``actor.email`` when the recipient's session document happens to carry it —
    and that field is stamped separately (``stamp_session_actor_email``), so a
    session minted purely from a heartbeat (``machine=None`` etc.) can be live
    yet have a blank email. When that happens, a same-user cross-project reply
    (which the server dm_gate permits) gets misclassified as 外部宛 and held in
    armed mode — the exact non-determinism this fixes.

    The robust fallback: ``GET /api/me/sessions`` (``list_user_sessions``) returns
    ONLY the calling user's own sessions across all their projects (the server
    scopes it via ``db.list_projects(user_id=uid)``). So if the recipient sid is
    present in that set, the recipient is — by construction — the SAME user as
    the sender. We then return the sender's own login email as the recipient
    identity, guaranteeing ``_same_user`` fires even when the session doc's
    ``actor.email`` was never stamped. (If the found row does carry an
    ``actor.email`` we prefer that, but the sender email is a safe floor since
    membership already proves same-user.)

    Returns ``""`` when the sid is NOT one of the caller's own sessions (= a
    genuinely external recipient, or lookup unavailable) so the caller keeps the
    conservative 外部 default. Never raises — any failure degrades to ``""``.
    """
    if not recipient:
        return ""
    try:
        # BaseException, not Exception: _get_api_client does sys.exit(1) (=
        # SystemExit) when there's no login / cloud.json. A best-effort
        # identity resolver must degrade to "" there, never abort the send.
        client, _config = _get_api_client()
    except BaseException:
        return ""
    try:
        # since_minutes only matters with live_only; unfiltered we get every
        # session of the caller (across projects). 1 day keeps a just-stopped
        # sibling visible without live-filtering it out.
        my_sessions = client.list_user_sessions(since_minutes=1440)
    except Exception:
        return ""
    # e-3880 review fix (over-relaxation): /api/me/sessions returns EVERY session
    # in the caller's projects — including a *co-member's* session in a shared
    # project. Project co-membership is NOT same-user. So we must positively
    # confirm the matched row's owner ``user_id`` equals the caller's own uid;
    # only then is it safe to treat the recipient as same-user (and hand the
    # caller's own email to _same_user). A different user's row must NOT return
    # the caller's email — that would misclassify a cross-user DM as 内部 and let
    # it bypass the armed 外部宛 hold that ms-110 exists to enforce.
    try:
        caller_uid, caller_email, _ = _resolve_creator_identity()
    except Exception:
        caller_uid, caller_email = "", ""
    caller_uid = str(caller_uid or "").strip()
    caller_email = str(caller_email or "").strip()
    for s in my_sessions or []:
        if s.get("session_id") != recipient:
            continue
        row_uid = str(s.get("user_id") or "").strip()
        row_email = str((s.get("actor") or {}).get("email") or "").strip()
        if caller_uid and row_uid and row_uid == caller_uid:
            # Confirmed same user (by owner user_id). Prefer the row's stamped
            # email (authoritative); fall back to the caller's own email so the
            # same-user identity holds even when actor.email was never stamped.
            return row_email or caller_email or ""
        # Different / unconfirmable user: return their stamped email if present
        # (→ _same_user False → 外部宛), else "" (external default). Never the
        # caller's email here.
        return row_email
    return ""


def _make_notice(
    advise: Optional[Callable[[str], None]],
) -> Callable[[str], None]:
    """ms-140: return the sink for a non-fatal advisory. When ``advise`` is
    given (the --json path), advisories are collected by the caller (folded into
    the result's "notes"); when it is None, they print to stderr as before. Both
    ``bus send`` helpers route their proceed-anyway warnings through this so the
    "keep --json stdout pure" fallback lives in exactly one place (single source
    of truth). Hard-error paths do NOT use this — they sys.exit and print to
    stderr directly, since they never coexist with a success JSON."""
    return advise if advise is not None else (
        lambda m: print(m, file=sys.stderr))


# ms-165 (e-5965): "live but not draining" advisory. A recipient can be LIVE
# (its bridge is polling, so last_poll_at is fresh) yet fail to CONSUME its
# inbox — a wedged bridge, or the pre-e-5964 over-fetch deadlock — leaving DMs
# addressed to it with the ``opened`` receipt never set. last_poll_at alone
# cannot see this deceptive "sent✓ delivered✗" state (memo y1D3D5ZH: bus
# directory live can't judge attentiveness). When the live-check confirms the
# recipient is live we ALSO look for stale unopened events addressed to it and
# warn the sender loudly. Env-tunable; best-effort / fail-open (never breaks a
# send). ``opened_at`` is the truth source — the receiving bridge stamps it only
# after the MCP push lands (channel/bus.mjs), so its absence on an old event
# means the recipient polled past it without consuming.
_BACKLOG_STALE_SECONDS = int(
    os.environ.get("BEACON_BUS_BACKLOG_STALE_SECONDS", "180") or "180")
# Both dimensions are env-tunable so an operator tuning one discovers the other
# (the staleness threshold AND the lookback window over which we scan for it).
_BACKLOG_LOOKBACK_HOURS = int(
    os.environ.get("BEACON_BUS_BACKLOG_LOOKBACK_HOURS", "48") or "48")


def _recipient_backlog_advisory(
    recipient: str, project_id: str, *, now=None,
) -> Optional[str]:
    """Return a loud advisory iff the (already-live) ``recipient`` has stale
    unopened events addressed to it — i.e. it is polling but not draining its
    inbox — else ``None``.

    Best-effort / fail-open: any failure (opt-out env, no client, older server
    without the /unread receipt fields, transport error) returns ``None`` so the
    send proceeds unchanged. Uses the recipient-filtered /unread endpoint
    (forward-walk, e-5964) with an explicit ``since`` window so the recipient's
    own server cursor state does not hide the backlog. The single store
    round-trip is bounded by the api client's request timeout (30s), so on a
    hung server this delays the send by at most that and never blocks it.

    ``now`` is injectable (defaults to current UTC) so boundary tests are
    deterministic, mirroring ``_heartbeat_is_fresh(last, now_dt)`` in app.py.
    """
    if os.environ.get("BEACON_BUS_NO_BACKLOG_CHECK", "") == "1" or not project_id:
        return None
    import datetime as _dt
    if now is None:
        now = _dt.datetime.now(_dt.timezone.utc)
    try:
        client, _config = _get_api_client()
        since = (now - _dt.timedelta(hours=_BACKLOG_LOOKBACK_HOURS)).strftime(
            "%Y-%m-%dT%H:%M:%S.%fZ")
        events = client.list_unread_bus_events(
            project_id, recipient, since=since, limit=100)
    except (Exception, SystemExit):
        # Best-effort. SystemExit is caught because _get_api_client sys.exit(1)s
        # on missing credentials; a KeyboardInterrupt (BaseException, not
        # Exception) still propagates so an operator can always ^C a send.
        return None
    if not isinstance(events, list):
        return None
    stale = []
    for e in events:
        if not isinstance(e, dict) or e.get("opened_at"):
            continue  # non-dict, or already consumed (bridge MCP-pushed it)
        created = str(e.get("created_at") or "")
        if not created:
            continue
        try:
            age = (now - _dt.datetime.fromisoformat(
                created.replace("Z", "+00:00"))).total_seconds()
        except Exception:
            continue
        if age > _BACKLOG_STALE_SECONDS:
            stale.append(created)
    if not stale:
        return None
    stale.sort()
    return (
        f"⚠ recipient session {recipient[:24]}… is LIVE but not draining its "
        f"inbox: {len(stale)} message(s) addressed to it are unopened and older "
        f"than {_BACKLOG_STALE_SECONDS}s (oldest {stale[0]}). It is polling but "
        f"not consuming — your DM may sit undelivered (sent✓ delivered✗). The "
        f"receiver likely needs a `/mcp` reconnect to resume consuming its "
        f"inbox. (Set BEACON_BUS_NO_BACKLOG_CHECK=1 to suppress this check.)"
    )


def _resolve_recipient_live(
    recipient: str, channel: str,
    advise: Optional[Callable[[str], None]] = None,
) -> Tuple[str, Optional[str]]:
    """Liveness gate + soft auto-swap for stale session_id reuse.

    e-1402 established the soft-warn floor: any ``--to <sid>`` DM send
    triggers a live+healthy directory check; if the sid isn't present,
    emit a loud stderr warning naming the Skill as recommended fix and
    let the send proceed.

    e-2280 extends that with a structural recovery path: when the stale
    sid resolves to a known user, and that user has *exactly one* live
    healthy session in the directory, auto-swap to that sid (= the AI's
    new bclaude restart). The swap is loud (stderr notice) so it stays
    auditable, and conservative (only single-candidate swaps) so we
    never silently redirect cross-machine or cross-worktree.

    Returns ``(new_recipient, swap_notice, recipient_email)`` where
    ``swap_notice`` is ``None`` if no swap happened (= unchanged sid), or a
    short string describing the swap (= caller can log / display).
    ``recipient_email`` is the resolved recipient's ``actor.email`` when the
    live check found them (or the swap target), else ``""`` — e-3566 uses it
    so the qual gate can tell a same-user cross-project DM from a真の外部宛.

    Distinct from ``_validate_recipient_project`` (e-1362) which routes
    cross-project. This one is identity-grain (same user, new sid).

    Opt-outs:
      * ``BEACON_BUS_NO_LIVE_CHECK=1`` — bypass entirely (= retains
        e-1402 contract; CI / automation that handles its own liveness).
      * ``BEACON_BUS_NO_AUTO_SWAP=1`` — keep the live-check warning but
        never swap. Useful for scripts that want to detect stale sends
        explicitly without surprise redirection.
      * ``BEACON_BUS_REFUSE_STALE=1`` — hard-refuse (exit 1) when stale
        AND no swap candidate. Opt-in strictness for CI pipelines that
        treat dead-sid sends as a bug rather than a soft hint.
    """
    # ms-140: the stale-swap / not-live warnings below are non-fatal (the send
    # proceeds), so in --json mode they must be routable into the caller's
    # advisory sink (folded into the result "notes") instead of stderr — a note
    # on stderr merges ahead of the JSON on stdout (the Bash tool combines the
    # streams), corrupts the caller's parse, and drives a duplicate resend. The
    # hard-refuse path (BEACON_BUS_REFUSE_STALE) keeps printing to stderr since
    # it sys.exit's and never yields a success JSON.
    _notice = _make_notice(advise)
    if channel != "dm" or not recipient:
        return (recipient, None, "")
    if os.environ.get("BEACON_BUS_NO_LIVE_CHECK", "") == "1":
        # Liveness check opted out, but identity resolution is independent and
        # still needed for the qual gate's same-user recognition (e-3880).
        return (recipient, None, _resolve_recipient_email_via_self_sessions(recipient))

    try:
        import importlib
        helpers = importlib.import_module(
            "beacon_cli.skills_helpers.dm_discover"
        )
    except Exception:
        # No discovery module available (e.g. beacon_cli not on the CLI
        # subprocess's sys.path) — bypass the liveness check, but still resolve
        # identity via the api client so same-user recognition (the qual gate)
        # does not depend on the dm_discover helper importing (e-3880).
        return (recipient, None, _resolve_recipient_email_via_self_sessions(recipient))

    # 生存確認の呼び出しは**出力ごと閉じ込める** (e-7234)。この先の
    # ``_get_api_client`` は未ログイン等で素の ``print`` を出してから終了する。
    # 終了していた頃はその後に JSON を出さないので無害だったが、下で ``SystemExit``
    # を吸収して処理を続けるようにした結果、**その print が --json の出力に割り込む**
    # ようになった。stderr へ移すのも駄目で、Bash ツールが 2 つの流れを結合するため
    # stdout の JSON の前に merge されて解析を壊す (= ms-140 が扱う穴、壊れた解析は
    # 重複送信を誘発する。tests/test_bus_send_live_check.py がこの清潔さを固定している)。
    # 診断を捨てるのではなく、下の ``_notice`` で受け皿へ回す。
    _diag = io.StringIO()
    try:
        with contextlib.redirect_stdout(_diag), contextlib.redirect_stderr(_diag):
            rows = helpers.discover_and_aggregate(healthy=True, since_min=10)
    except (Exception, SystemExit) as exc:
        # Discovery raised (network / psutil / auth) — bypass the liveness
        # check, but still resolve identity: same-user recognition (the qual
        # gate) must not depend on local bridge discovery succeeding (e-3880).
        #
        # **SystemExit も受け止める** (e-7234): 未ログインのときの失敗は例外では
        # なく ``sys.exit(1)`` で来る (discovery → query_me_projects →
        # ``_get_api_client`` → 認証が無い → メッセージを出して終了)。SystemExit は
        # ``BaseException`` 直系で ``Exception`` の子ではないので、``except
        # Exception`` だけでは素通りし、**送信そのものがここで死ぬ**。上の一文が
        # 迂回する対象として auth を名指ししているのに、その auth の経路だけ
        # 抜けていた (2026-10-30 に実測。``issubclass(SystemExit, Exception)`` は
        # False)。受け止める範囲をこの 1 呼び出しに限っているので、プロセス全体の
        # 正当な終了を飲み込むことはない。
        #
        # 迂回したことは黙らせない: 生存確認を省いた事実が分からないと、宛先が
        # 死んでいても「送れた」と読める。``_notice`` は --json のときは結果の
        # notes へ、そうでなければ stderr へ回る (上の ms-140 の経緯を参照)。
        # **知らせるのは新しく吸収した種類だけ** (e-7234)。
        #
        # 普通の例外 (ネットワーク断 / beacon_cli が subprocess の sys.path に無い 等)
        # での迂回は、この経路の設計として**意図的に無言**で、すぐ上の import 失敗の
        # 迂回も同じく無言。tests/test_bus_send_live_check.py::
        # test_discovery_raises_bypasses がその清潔さを固定している。一過性・環境起因で
        # 利用者に打てる手が無く、毎送信で 1 行出れば雑音になるだけなので変えない。
        #
        # ``SystemExit`` だけは性質が違う。未ログイン / cloud.json 不在という
        # **利用者が直せる**事情で、しかも従来はここで**プロセスごと死んでいた**。
        # 無言で迂回すると「生存確認が省かれた」ことも「ログインすれば直る」ことも
        # 伝わらないまま、宛先が死んでいても送れたように見える。死ぬより良いが、
        # 黙るより知らせる方が良い。飲み込んだ診断の 1 行目をそのまま添える。
        if isinstance(exc, SystemExit):
            _detail = (_diag.getvalue().strip().splitlines() or [""])[0]
            _notice(
                "生存確認を省きました (相手が今も居るかは未確認): "
                + (_detail or type(exc).__name__)
                + " — 送信そのものは続行します。")
        return (recipient, None, _resolve_recipient_email_via_self_sessions(recipient))

    for row in rows:
        if row.get("session_id") == recipient:
            # e-3566: surface the recipient's identity (actor.email) so the
            # qual gate can recognise a same-user cross-project DM and not
            # over-block it as 外部宛. This reuses the live-check we already ran.
            row_email = str((row.get("actor") or {}).get("email") or "")
            if not row_email:
                # e-3880: the live directory row can lack a stamped
                # actor.email (heartbeat-only session). Fall back to the
                # sid→user resolution so a same-user cross-project reply is
                # still recognised and not held in armed mode.
                row_email = _resolve_recipient_email_via_self_sessions(recipient)
            # ms-165 (e-5965): live is necessary but not sufficient — the
            # recipient may be polling without draining its inbox. Warn loudly
            # (best-effort) so the sender isn't fooled by "sent✓ delivered✗".
            _backlog = _recipient_backlog_advisory(
                recipient, str(row.get("project_id") or ""))
            if _backlog:
                _notice(_backlog)
            return (recipient, None, row_email)  # live + healthy, all good

    # Not in the live+healthy set. Try auto-swap before falling back to
    # the soft warning.
    swap_disabled = os.environ.get("BEACON_BUS_NO_AUTO_SWAP", "") == "1"
    candidate = None
    if not swap_disabled:
        candidate = _find_swap_candidate(recipient, rows, helpers)

    if candidate is not None:
        new_sid = str(candidate.get("session_id") or "")
        actor = candidate.get("actor") or {}
        ident_hint = (
            actor.get("email")
            or actor.get("machine")
            or actor.get("agent")
            or "(unknown owner)"
        )
        notice = (
            f"recipient {recipient[:24]}… is stale; auto-swapped to "
            f"{new_sid[:24]}… (owner={ident_hint}, single live match)"
        )
        _notice(f"⇄ {notice}")
        swap_email = str(actor.get("email") or "")
        if not swap_email:
            # e-3880: swap target's row can also lack a stamped email; resolve
            # via the caller's own sessions so same-user免除 still fires.
            swap_email = _resolve_recipient_email_via_self_sessions(new_sid)
        return (new_sid, notice, swap_email)

    # Stale + no swap candidate (= zero or multiple matches, or owner
    # identity not recoverable). Either soft-warn (default) or hard-
    # refuse if the strict opt-in is set.
    if os.environ.get("BEACON_BUS_REFUSE_STALE", "") == "1":
        print(
            f"Error: recipient session {recipient[:24]}… is not in the "
            f"live+healthy directory and BEACON_BUS_REFUSE_STALE=1 is set."
            f" Refusing to send into a dead or unreachable session. Use "
            f"`/beacon-dm-send` Skill to re-discover a live recipient, or"
            f" unset the env to fall back to soft-warn.",
            file=sys.stderr,
        )
        sys.exit(1)

    _notice(
        f"⚠ recipient session {recipient[:24]}… is not in the live+healthy "
        f"directory. The send will proceed, but the target may be dead or "
        f"unreachable. Consider `/beacon-dm-send` Skill which re-discovers "
        f"on every send. (Set BEACON_BUS_NO_LIVE_CHECK=1 to suppress, "
        f"BEACON_BUS_REFUSE_STALE=1 to hard-refuse instead.)"
    )
    # e-3880: the recipient may be a same-user session that simply isn't in the
    # live+healthy set right now (just stopped, poll stale). Still resolve the
    # identity via the caller's own sessions so a same-user cross-project reply
    # is not held in armed mode purely because the target wasn't "healthy".
    return (recipient, None, _resolve_recipient_email_via_self_sessions(recipient))


# ---------------------------------------------------------------------------
# ms-127 e-4809: retro-day / week / document / content-input leaf helpers
# promoted from commands.py. Shared foundation used by the retro family
# (cmd_retro.py) and by commands.py callers (_auto_fire_retro_trigger /
# cmd_search / cmd_doc_add / cmd_doc_update). DAY_NAMES is the constant
# _get_retro_day maps day abbreviations through.
# ---------------------------------------------------------------------------

DAY_NAMES = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6,
             "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
             "friday": 4, "saturday": 5, "sunday": 6}


def _get_retro_day():
    try:
        data = load_project()
        day_str = data.get("retro_day", "friday").lower()
        return DAY_NAMES.get(day_str, 4)
    except Exception:
        return 4


def _last_reviewed_week() -> Optional[str]:
    """Return the most recent ISO-week string a retro was reviewed for, or None.

    Reads the `.beacon/retro/.reviewed` marker that `beacon retro done` writes.
    Used by the persistent retro trigger to distinguish "already retro'd this
    week" from "retro is overdue for one or more past weeks".
    """
    project_dir = os.path.dirname(get_project_file())
    reviewed_path = os.path.join(project_dir, "retro", ".reviewed")
    try:
        with open(reviewed_path, "r", encoding="utf-8") as f:
            return f.read().strip() or None
    except (FileNotFoundError, IOError):
        return None


def _most_recent_retro_day_on_or_before(today, retro_day_idx: int):
    """Return the latest date <= today whose weekday() == retro_day_idx.

    If today *is* the retro day, returns today. Used to anchor the
    "current retro week" — every Friday (or configured day) starts a new
    retro slot that must be settled before it becomes "stale".
    """
    import datetime as _dt
    delta = (today.weekday() - retro_day_idx) % 7
    return today - _dt.timedelta(days=delta)


def _resolve_content_input(content: str) -> str:
    """Resolve a ``--content`` argument, treating ``"-"`` as stdin.

    PE dogfood 2026-06-10: ``beacon doc update --content -`` was interpreted
    literally and replaced a 130-line SPEC with the single character ``-``.
    kubectl / curl convention treats ``-`` as stdin; we follow the same rule
    and hard-reject the dangerous case where stdin is a tty.
    """
    if content == "-":
        if sys.stdin.isatty():
            print("Error: --content - は stdin からの読み込みを意味します", file=sys.stderr)
            print("       pipe で渡してください: cat file.md | beacon doc update <id>", file=sys.stderr)
            print("       または --content フラグを省略して stdin から渡してください", file=sys.stderr)
            sys.exit(1)
        return sys.stdin.read()
    if not content and not sys.stdin.isatty():
        return sys.stdin.read()
    return content


def _load_local_documents() -> list[dict]:
    """Read all .beacon/documents/*.md files and return them as dicts with
    frontmatter fields (title, scope, milestone, operation, content, etc.)
    promoted to top level. Used by cmd_search for local-mode document search."""
    docs: list[dict] = []
    project_file = get_project_file()
    docs_dir = os.path.join(os.path.dirname(project_file), "documents")
    if not os.path.isdir(docs_dir):
        return docs
    for fname in os.listdir(docs_dir):
        if not fname.endswith(".md"):
            continue
        path = os.path.join(docs_dir, fname)
        try:
            with open(path, "r", encoding="utf-8") as f:
                raw = f.read()
        except OSError:
            continue
        # Parse YAML-ish frontmatter (--- delimited)
        meta: dict[str, str] = {}
        content = raw
        if raw.startswith("---\n"):
            try:
                _, fm, body = raw.split("---\n", 2)
                for line in fm.splitlines():
                    if ":" in line:
                        k, v = line.split(":", 1)
                        meta[k.strip()] = v.strip().strip('"').strip("'")
                content = body
            except ValueError:
                pass
        doc_id = meta.get("doc_id") or fname[:-3]
        docs.append({
            "doc_id": doc_id,
            "title": meta.get("title", fname[:-3]),
            "scope": meta.get("scope", "memo"),
            "milestone": meta.get("milestone", ""),
            "operation": meta.get("operation", ""),
            "content": content,
            "created_at": meta.get("created_at", ""),
            "updated_at": meta.get("updated_at", ""),
        })
    return docs


# ---------------------------------------------------------------------------
# ms-127 e-4815: application-map applicability helper promoted from commands.py.
# _application_map_applies decides whether the全貌マップ (application-map) drift /
# reconcile machinery applies to this project; _auto_fire_map_drift_trigger
# (commands.py) and the deploy family (cmd_deploy.py) both call it.
#
# ms-155 e-5598/e-5599 (maintainability review): the former ``_project_profession_safe``
# helper this used was removed — the gate no longer reads the profession directly but
# DERIVES from the deliverable declaration (see below), so the parallel profession
# literal (which could drift from the declaration) is gone.
# ---------------------------------------------------------------------------

def _application_map_applies() -> bool:
    """True when the application-map (= 全機能の現在地索引) applies to this
    project. It is a development-instance surface: it maps code / CLI / Skill
    entry points, which a sales project does not own. So map seeding, the
    map-drift backstop, and the deploy-time reconcile prompt fire only for the
    development instance (ms-109 e-3404). Other occupations get neither the
    box at init nor the recurring nags.

    ms-155 e-5598/e-5599 (maintainability review): DERIVED from the deliverable
    declaration rather than a parallel ``profession == "dev"`` literal. The map IS
    the milestone class's deliverable projection, so "does this project produce the
    map" is answered by whether the deliverable union names it — the SAME single
    source ``root_target.synthesized_projection`` surfaces. Byte-identical today
    (only a dev project adopts milestone→機能), but the two gates can no longer
    drift: a project that changes which classes it adopts flips the union and this
    gate together.

    ms-161 e-5825: the marker is the class-declared ``kind == "feature-map"``, NOT
    the old ``ref == "application-map"``. The deliverable was repointed off the
    doc→application-map proxy onto the ``changelog`` projector (the map is now a
    DERIVED summary of the root deliverable-changelog), so the ``ref`` proxy is
    gone; ``kind`` is the stable identity of "this class produces the 機能 map"
    across that projector change. Best-effort: an unavailable store defaults to True
    (the historical dev default — the surface stays visible rather than silently
    vanishing on a transient read error)."""
    try:
        data = get_store().load_project()
    except Exception:
        return True
    return any((d.get("kind") or "") == "feature-map"
               for d in occupation.project_deliverables(data))


# ---------------------------------------------------------------------------
# ms-127 e-4820: docs / frontmatter / project-id leaf helpers promoted from
# commands.py alongside the trek family split. _get_docs_dir / _parse_frontmatter
# / _read_local_doc / _current_project_id and the DEFAULT_SCOPE constant are
# shared foundation used by many commands.py callers (cmd_doc_* /
# _auto_fire_operation_triggers / account / table-doc). They were promoted here
# because the trek family (cmd_trek.py) needed them too and a commands_shared
# resident cannot reach back into cmd_trek without a cycle; ms-185 e-7070 removed
# that family, and the helpers stay here because the other callers are still on
# them. datetime is imported locally inside _read_local_doc.
# ---------------------------------------------------------------------------

def _current_project_id() -> str:
    """Return the current project's id (= what ``load_project()`` operates on).

    Its first readers were the trek-show / trek-timeline aggregations, which
    used it to decide which scope entries they could resolve locally
    (= same-project) and which were cross-project hints the caller had to visit
    separately. Those are gone (ms-185 e-7070); the resolution order below is
    what the remaining callers rely on.

    Resolution order (ms-83 / e-2007 dogfood finding):
      1. ``data.id`` / ``data.project_id`` on the local project.json
         (= local mode and cloud-cached layouts that store the id inline)
      2. ``.beacon/cloud.json`` ``project_id`` (= cloud mode default —
         project.json is the cached document and does not embed the id)
      3. Empty string if neither path resolves
    """
    try:
        data = load_project()
    except Exception:
        data = {}
    pid = (data.get("id") or data.get("project_id") or "").strip()
    if pid:
        return pid
    try:
        cloud_path = _get_cloud_config_path()
        if os.path.exists(cloud_path):
            with open(cloud_path, "r", encoding="utf-8") as f:
                cloud_cfg = json.load(f)
            return (cloud_cfg.get("project_id") or "").strip()
    except Exception:
        pass
    return ""


DEFAULT_SCOPE = "memo"
VALID_SCOPES = ("core", "spec", "memo", "retro", "report")  # ms-127 e-4831 (doc scope vocab)


def _get_docs_dir():
    project_dir = os.path.dirname(get_project_file()) or ".beacon"
    return os.path.join(project_dir, "documents")


def _parse_frontmatter(text):
    """Parse YAML-like frontmatter from markdown text.

    Returns ``(metadata_dict, body_text)``. Block-list values (lines starting
    with ``- `` immediately after a key with empty value) are returned as
    ``list[str]``; everything else is ``str``. PE dogfood 2026-06-10:
    block-list ``approved_actions`` of the form ``- "op:op-2:check_run"`` were
    silently destroyed by the previous line-based parser which split each
    ``- "op:...`` row on its first colon.
    """
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end == -1:
        return {}, text
    header = text[4:end]
    body = text[end + 4:].lstrip("\n")
    meta = {}
    lines = header.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        i += 1
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("- "):
            # Orphan list item without a preceding key — ignore.
            continue
        if ":" not in stripped:
            continue
        key, val = stripped.split(":", 1)
        key = key.strip()
        val = val.strip()
        if val:
            # Inline list form: ``key: [a, b]`` is parsed to ``list[str]`` so
            # that block- and inline-list values round-trip identically.
            if val.startswith("[") and val.endswith("]"):
                inner = val[1:-1].strip()
                if not inner:
                    meta[key] = []
                else:
                    meta[key] = [
                        s.strip().strip('"').strip("'")
                        for s in inner.split(",")
                        if s.strip()
                    ]
            else:
                meta[key] = val
            continue
        # Empty inline value → look ahead for a block-list.
        items: list[str] = []
        while i < len(lines):
            next_stripped = lines[i].strip()
            if not next_stripped:
                i += 1
                continue
            if next_stripped.startswith("- "):
                items.append(next_stripped[2:].strip().strip('"').strip("'"))
                i += 1
                continue
            break
        meta[key] = items if items else ""
    return meta, body


def _read_local_doc(fpath):
    """Read a local document file and return parsed metadata."""
    import datetime
    fname = os.path.basename(fpath)
    with open(fpath, "r", encoding="utf-8") as f:
        content = f.read()
    meta, body = _parse_frontmatter(content)
    scope = meta.get("scope", DEFAULT_SCOPE)
    milestone = meta.get("milestone", "")
    # Find title from first heading in body
    first_line = ""
    for line in body.split("\n"):
        line = line.strip()
        if line:
            first_line = line
            break
    title = first_line.lstrip("# ") if first_line.startswith("#") else fname[:-3]
    stat = os.stat(fpath)
    updated = datetime.datetime.fromtimestamp(stat.st_mtime).isoformat()
    operation = meta.get("operation", "")
    trek_id = meta.get("trek_id", "")  # ms-69 / e-1663
    result = {
        "doc_id": fname[:-3],
        "title": title,
        "scope": scope,
        "content": content,
        "updated_at": updated,
    }
    if milestone:
        result["milestone"] = milestone
    if operation:
        result["operation"] = operation
    if trek_id:
        result["trek_id"] = trek_id
    # ms-131 e-4494: surface the document format (``table`` vs default markdown)
    # so table-doc readers (CLI show / Web UI) can branch without re-parsing the
    # frontmatter. Additive — plain markdown docs omit it and read unchanged.
    if meta.get("format"):
        result["format"] = meta["format"]
    # Soft-delete fields surface so cmd_doc_list can filter without
    # re-parsing the frontmatter (ms-14 e-973).
    if meta.get("status"):
        result["status"] = meta["status"]
    for k in ("trashed_at", "trashed_by", "trash_reason"):
        if meta.get(k):
            result[k] = meta[k]
    return result



# ---------------------------------------------------------------------------
# ms-127 e-4831-foundation: doc family shared helpers (promoted from commands.py)
# frontmatter build/slug, link-target validation, table-doc model load/write/
# persist. Shared by cmd_doc.py (doc handlers) and the acquisition / profile /
# briefing callers remaining in commands.py.
# ---------------------------------------------------------------------------
def _doc_slug(title):
    """Generate a file-safe slug from a document title."""
    slug = re.sub(r"[^\w]+", "-", title.lower()).strip("-")
    slug = re.sub(r"-+", "-", slug)
    return slug or "untitled"

def _add_frontmatter(content, scope, milestone="", operation="", trek_id="",
                     drop_milestone=False, drop_operation=False, target="",
                     doc_format="", drop_target=False):
    """Prepend frontmatter to content, or update existing scope/milestone/operation/trek_id.

    List values are written as inline YAML arrays (``key: ["a", "b"]``) so
    they survive the line-based parser on the next round-trip — block-list
    items containing colons (e.g. ``op:op-2:check_run``) cannot be expressed
    safely in the line-based format and must be normalised.

    ``trek_id`` (ms-69 / e-1663) associates a doc with a cross-project trek;
    optional, defaults preserved on round-trip.

    ``target`` (ms-109 e-3754) is the canonical, target-class-agnostic doc
    linkage key (``acc-1`` / ``opp-3`` / ``ms-5`` …). When set it writes
    ``target: <id>`` and, for Targets that predate it (milestone / operation /
    trek), dual-writes the legacy key so existing readers keep working. New
    Target classes (account / opportunity) carry ``target`` only.

    ``drop_milestone`` / ``drop_operation`` (e-1859) explicitly remove the
    matching key from existing frontmatter. ``cmd_doc_update`` sets these
    when the user switches a doc from milestone scope to operation scope
    (or vice versa) so the rejected field doesn't linger and produce
    two-headed (= both milestone and operation set) frontmatter that
    silently misleads ``/beacon-operation-review`` discovery filters.
    """
    import work_model
    meta, body = _parse_frontmatter(content)
    meta["scope"] = scope
    # ms-131 e-4496: ``format`` distinguishes a table-doc from the default
    # markdown. Set it only when a non-empty format is passed, and never emit
    # ``format: markdown`` (the default is the absence of the key, so existing
    # markdown docs stay byte-identical on round-trip).
    if doc_format and doc_format != "markdown":
        meta["format"] = doc_format
    if drop_milestone:
        meta.pop("milestone", None)
    elif milestone:
        meta["milestone"] = milestone
    if drop_operation:
        meta.pop("operation", None)
    elif operation:
        meta["operation"] = operation
    if trek_id:
        meta["trek_id"] = trek_id
    if drop_target:
        # ms-131 e-4497: detach — remove the canonical target and any legacy
        # mirror so ``doc update <id> --target ""`` fully unlinks the doc.
        prior = meta.pop("target", "")
        prior_legacy = work_model.legacy_link_key_for(prior)
        if prior_legacy:
            meta.pop(prior_legacy, None)
    elif target:
        # ms-109 e-3754: canonical linkage + back-compat dual-write of the
        # legacy key (milestone / operation / trek_id) when the Target is one
        # of the classes that had one, so legacy readers/filters keep resolving.
        meta["target"] = target
        legacy_key = work_model.legacy_link_key_for(target)
        if legacy_key:
            meta[legacy_key] = target
    lines = ["---"]
    for k, v in meta.items():
        if isinstance(v, list):
            quoted = ", ".join(f'"{item}"' for item in v)
            lines.append(f"{k}: [{quoted}]")
        else:
            lines.append(f"{k}: {v}")
    lines.append("---")
    lines.append("")
    return "\n".join(lines) + body


def rewrite_document_body(doc_id, new_body, create_as=None):
    """Overwrite an EXISTING document's body, preserving its title + frontmatter
    (scope / milestone / operation / trek / target). Returns True if written,
    False if the doc does not exist (nothing to regenerate).

    This is the single seam a GENERATED doc uses to refresh itself WITHOUT a human
    re-typing ``beacon doc update`` — ms-161 e-5851 write-through for the derived
    application-map. By default it deliberately does NOT create a missing doc (a
    generated doc only starts existing after the e-5851 backfill authors it once),
    so an unmigrated / non-map project is a clean no-op. Mirrors ``cmd_doc``'s
    per-backend write branch (until Store.save_document lands in Phase 3, this
    two-way branch is the only document write path).

    ``create_as={"title": ..., "scope": ...}`` opts IN to creating the doc at this
    exact ``doc_id`` when it is absent (ms-180 e-7000: the tool-ledger cloud mirror
    has no human-authored first version to refresh — nobody types a generated
    mirror by hand, so its first sync has to be able to author it). Kept as one
    extra parameter on THIS function rather than a second write path: ms-166 e-6937
    was exactly the cost of a generated mirror acquiring more than one door to
    write through. Callers that must never create simply omit it, so the
    refresh-only contract the application-map relies on is unchanged.
    """
    existing = get_store().get_document(doc_id)
    if not existing:
        if not create_as:
            return False
        title = create_as.get("title") or doc_id
        content = _add_frontmatter(new_body,
                                   create_as.get("scope") or DEFAULT_SCOPE)
        if _is_cloud_mode():
            client, config = _get_api_client()
            # put_document is an upsert BY ID — the mirror needs its well-known
            # doc_id, which create_document (server-assigned id) cannot give.
            client.put_document(config["project_id"], doc_id, title, content)
        else:
            docs_dir = _get_docs_dir()
            os.makedirs(docs_dir, exist_ok=True)
            with open(os.path.join(docs_dir, f"{doc_id}.md"), "w",
                      encoding="utf-8") as f:
                f.write(content)
        return True
    title = existing.get("title", "") or doc_id
    content = _add_frontmatter(
        new_body,
        existing.get("scope", DEFAULT_SCOPE),
        existing.get("milestone", "") or "",
        existing.get("operation", "") or "",
        existing.get("trek_id", "") or "",
        target=existing.get("target", "") or "",
    )
    if _is_cloud_mode():
        client, config = _get_api_client()
        client.update_document(config["project_id"], doc_id, title, content)
    else:
        docs_dir = _get_docs_dir()
        with open(os.path.join(docs_dir, f"{doc_id}.md"), "w", encoding="utf-8") as f:
            f.write(content)
    return True


def _validate_link_target_exists(target: str) -> None:
    """Exit with a clear error if a doc's link ``target`` is a hard-validated
    class (sales account / opportunity / acquisition) whose id has no record.

    ms-134 (philosophy review 2026-08-02 #1): the existence knowledge — which
    kinds are hard-validated and which collections hold them — lives in the
    occupation dispatch layer (``occupation.is_valid_link_target``), NOT here. So
    this profession-SHARED (doc) path no longer branches on sales collections; it
    asks the occupation layer and only owns the CLI error/exit. No-op for dev /
    unknown targets (lenient round-trip preserved)."""
    if target and not occupation.is_valid_link_target(load_project(), target):
        kind = work_model.target_kind(target or "")
        # AX review 2026-08-02 #2: name the recovery path so a caller can find a
        # valid id instead of guessing. Keep the historical "{kind} not found:
        # {target}" phrasing (multiple tests assert that contiguous substring)
        # and APPEND the recovery hint. account/opportunity/acquisition each have
        # a `list` verb.
        print(f"Error: {kind} not found: {target}. "
              f"Run 'beacon {kind} list' to see valid IDs.", file=sys.stderr)
        sys.exit(1)

def _now_iso() -> str:
    import datetime
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def _split_frontmatter_raw(content: str) -> tuple[str, str]:
    """Split content into (raw_frontmatter_block, body), preserving the block
    verbatim. Returns ("", content) when there is no frontmatter. The raw block
    includes the closing ``---`` and its trailing newline, so
    ``raw + body == content`` for round-trip fidelity (we swap only the body)."""
    if not content.startswith("---"):
        return "", content
    end = content.find("\n---", 3)
    if end == -1:
        return "", content
    # Advance past the closing '---' line and any following blank line(s), the
    # same way _parse_frontmatter computes the body start.
    body_start = end + 4
    raw = content[:body_start]
    body = content[body_start:]
    stripped = body.lstrip("\n")
    raw += body[: len(body) - len(stripped)]
    return raw, stripped

def _load_table_model(doc_id: str):
    """Load a table-doc and return (content, title, model). Exits with a clear
    error when the doc is missing or is not a table-doc."""
    import table_doc
    existing = get_store().get_document(doc_id)
    if not existing:
        print(f"Document not found: {doc_id}", file=sys.stderr)
        sys.exit(3)
    content = existing.get("content", "")
    if not table_doc.is_table_content(content):
        print(f"Error: {doc_id} は table-doc ではありません (format: table のみ対応)",
              file=sys.stderr)
        sys.exit(1)
    try:
        model = table_doc.parse_table(content)
    except table_doc.TableDocError as exc:
        print(f"Error: table 構造が壊れています: {exc}", file=sys.stderr)
        sys.exit(1)
    return content, existing.get("title", doc_id), model

def _write_table_model(doc_id: str, title: str, old_content: str, model) -> None:
    """Re-serialize ``model`` into the doc, keeping the original frontmatter
    verbatim, and write it back through the cloud/local path."""
    import table_doc
    raw_fm, _ = _split_frontmatter_raw(old_content)
    new_body = table_doc.serialize_table_body(title, model)
    new_content = raw_fm + new_body if raw_fm else new_body
    if _is_cloud_mode():
        client, config = _get_api_client()
        client.update_document(config["project_id"], doc_id, title, new_content)
    else:
        docs_dir = _get_docs_dir()
        fpath = os.path.join(docs_dir, f"{doc_id}.md")
        with open(fpath, "w", encoding="utf-8") as f:
            f.write(new_content)

def _persist_table_doc(*, title, columns, scope, milestone="", operation="",
                       trek_id="", target="", doc_id=""):
    """Validate columns, build + link + persist a table-doc, record the dev-Target
    entry, and return ``(doc_id, model)``.

    The single create path shared by ``cmd_doc_table_create`` (env-driven) and
    ``cmd_acquisition_attach_list`` (param-driven) so neither has to mutate
    ``os.environ`` to reach the other — the delegation is an ordinary function
    call with an explicit signature (ms-132 e-4502 AX/保守性レビュー: env mutation
    as in-process argument passing broke local reasoning). Raises
    ``table_doc.TableDocError`` on an invalid column definition so callers keep
    their own error wording."""
    import table_doc
    import table_type
    import work_model
    table_type.validate_column_types(columns if isinstance(columns, list) else [])
    model = table_doc.new_table(columns)
    # ms-131 e-4497 — hard-validate a sales Target (account/opportunity/
    # acquisition) exists before linking, mirroring cmd_doc_add.
    if target:
        _validate_link_target_exists(target)
    if scope == "core":
        milestone = milestone or None
    body = table_doc.serialize_table_body(title, model)
    content = _add_frontmatter(body, scope, milestone or "", operation or "",
                               trek_id or "", target=target or "",
                               doc_format=table_doc.TABLE_FORMAT)
    if _is_cloud_mode():
        client, config = _get_api_client()
        if doc_id:
            result = client.update_document(config["project_id"], doc_id, title, content)
        else:
            result = client.create_document(config["project_id"], title, content)
        doc_id = result["doc_id"]
    else:
        docs_dir = _get_docs_dir()
        os.makedirs(docs_dir, exist_ok=True)
        if not doc_id:
            doc_id = _doc_slug(title)
        fpath = os.path.join(docs_dir, f"{doc_id}.md")
        with open(fpath, "w", encoding="utf-8") as f:
            f.write(content)
    # ms-134 e-4720: record the table-doc create side effect through the
    # occupation layer, which dispatches by the Target's kind and no-ops when
    # there is no dev-era changelog to record onto (sales Target / trek). Replaces
    # a direct core.save_entry that required a milestone (bug e-4710). core docs
    # are project-wide; a table-doc with no explicit link records nothing (its
    # linkage lives in the frontmatter, surfaced via `doc list --target`).
    data = load_project()
    today = _now_iso()
    if scope != "core":
        link = target or operation or milestone or ""
        if link:
            rec = occupation.record_target_entry(
                data, link, description=f"table-doc create: {title} ({scope})",
                source="auto", date=today, revision_id=doc_id or "")
            if rec.get("recorded"):
                save_project(data)
    return doc_id, model


def _actor_str() -> str:
    """Best-effort machine/agent identity string for the audit trail."""
    try:
        import agent as _agent_for_actor
        act = _agent_for_actor.get_actor()
        m, a = act.get("machine", ""), act.get("agent", "")
        return f"{m}/{a}" if (m or a) else ""
    except Exception:
        return ""

def _sales_skill_nudge(what: str, skill: str, detail: str) -> None:
    """営業エンティティの user-facing verb を直叩きしたとき、対応する対話スキルへ soft に
    誘導する (e-3760)。**hard block はしない** (master=人間) ので nudge を stderr に出して
    実行はそのまま続ける。スキル自身の正規呼び出しは ``BEACON_SALES_SKILL_CALL=1`` を
    立てるので nudge は出さない (= dev の `beacon pr review`→`/review` 誘導と対称、ただし
    こちらは同じ verb を skill も使うため bypass token で自身の呼び出しを素通しにする)。
    stderr に出すので ``--json`` の stdout は汚さない。"""
    if os.environ.get("BEACON_SALES_SKILL_CALL") == "1":
        return
    print(f"💡 {what}は {skill} で対話的に進めると{detail}。"
          f"このまま直接続行します (master=人間)。", file=sys.stderr)


def _today_iso() -> str:
    """Today's date as ``YYYY-MM-DD`` (date-only). ms-132 e-4623: the single
    source for the date stamped into ``date``-typed table columns — those columns
    reject ``_now_iso()``'s time component, so a future policy change (timezone,
    format) has one place to edit rather than a slice expression copied per site
    (PR #559 保守性レビュー M1)."""
    return _now_iso()[:10]


def _parse_number(raw: str, flag: str):
    """Parse an optional numeric flag; empty → None, int-if-whole else float."""
    if not raw or not raw.strip():
        return None
    try:
        val = float(raw)
        return int(val) if val.is_integer() else val
    except ValueError:
        print(f"Error: {flag} must be a number, got {raw!r}", file=sys.stderr)
        sys.exit(1)

# ---------------------------------------------------------------------------
# ms-127 e-4849: promoted from commands.py during the milestone-family split.
# Used by BOTH the milestone handlers (cmd_milestone.py) and the target /
# transition / backlog handlers still in commands.py; lives here so both
# import it by bare name without a cmd_milestone<->commands cycle.
# ---------------------------------------------------------------------------
def _maybe_record_milestone_occupation_event(
        data, target_id, *, event_type, session_id, machine, agent, reason=""):
    """Append a milestone occupation audit event IFF ``target_id`` is a milestone
    (ms-142 T7 e-5162 — maint review e-5225). The ``worktree_sessions`` audit log is
    milestone-specific history (not the live-claim layer); this ONE guard-and-call
    is shared by the two release paths (``_release_occupation_for_transition`` and
    session-end's ``_release_all_occupations_for_session``) so the milestone-only
    gate lives in a single place — a future change to the event shape touches here,
    not two inline copies."""
    if work_model.target_kind(target_id) != "milestone":
        return
    core.milestone_record_occupation_event(
        data, ms_id=target_id, event_type=event_type, session_id=session_id,
        machine=machine, agent=agent, reason=reason)


def _release_occupation_for_transition(data, target_id, *, reason):
    """ms-81 e-1918: phase transitions auto-release any active occupation on the
    target. Per the SPEC the release happens whether or not the session that claimed
    it is the same one calling the transition (= a done verb on someone else's claim
    is implicitly a takeover).

    ms-142 T7 (e-5162): generic over target-class — releases the live claim on ANY
    target (milestone / operation / release / descriptor) via ``core.release_occupation``.
    Best-effort: a not-found target is a silent no-op (a transition on an already-gone
    target should not fail on claim cleanup). The claim COUNTERPART is
    ``_claim_occupation_for_work`` (stamp on work-start); this is the release-on-exit
    half of the pair."""
    sid = _resolve_session_id() or ""
    try:
        import agent as _agent_for_release
        actor = _agent_for_release.get_actor()
    except Exception:
        actor = {}
    try:
        _rec, released = core.release_occupation(data, target_id, reason=reason)
    except ValueError:
        return  # target not found (already gone) — release is best-effort
    if released:
        _maybe_record_milestone_occupation_event(
            data, target_id, event_type="release", session_id=sid,
            machine=actor.get("machine", ""), agent=actor.get("agent", ""),
            reason=reason)
        # ms-173 e-6564: 自分の claim を手放したら、セッション行の working_target
        # 宣言も同じ target を指している場合に限り消す (別 target へ移った後の
        # 宣言を巻き添えにしない)。他セッションの claim の takeover 解放では
        # 触らない — 宣言はその session 自身のもの。
        if released.get("session_id") and released.get("session_id") == sid:
            _clear_working_target_declaration(target_id, sid)


def _declare_working_target_for_claim(target_id, rec) -> None:
    """occupation claim と同じ事実をセッション行の working_target 宣言にも書く
    (ms-173 e-6564)。

    運用室の担当は server が session 行から導出するが、その fallback (branch /
    cwd の ms-番号 / focus.milestone) は開発前提で、営業セッション (main branch
    で opportunity を進める) ではどの経路もヒットせず空になる (2026-09-18 実測:
    Cairn Sales の live 行が working_target.target=null / source=none)。claim は
    「この session がこの target に座っている」の宣言そのものなので、stamp と
    同時にセッション行へも宣言する — derive の第 1 優先 (declaration) に載り、
    職種に依らず運用室に担当が出る。

    Best-effort: local mode (cloud 未接続) / offline / session 不明では黙って
    何もしない。claim 本体 (target record への stamp) を止めない。"""
    sid = _resolve_session_id() or ""
    if not sid:
        return
    title = ""
    if isinstance(rec, dict):
        title = str(rec.get("label") or rec.get("title") or "")
    try:
        # BaseException: _get_api_client は cloud 未設定で sys.exit(1) (= SystemExit)
        # する (既存 caller と同じ捕捉パターン)。
        client, config = _get_api_client()
        if _refuse_prod_write_from_tests(config):
            return
        project_id = _resolve_bus_project_id(config)
        if not project_id:
            return
        client.upsert_session_intent(project_id, sid, working_target={
            "target": {"kind": work_model.target_kind(target_id),
                       "id": target_id, "title": title},
        })
    except BaseException:
        return


def _clear_working_target_declaration(target_id, sid) -> None:
    """release の counterpart (ms-173 e-6564): セッション行の working_target 宣言が
    いま手放した target を指しているときだけ空にする (server は空 dict で宣言を
    クリアし derive fallback に戻る)。Best-effort — 読めない/照合不一致なら触らない。"""
    try:
        client, config = _get_api_client()
        if _refuse_prod_write_from_tests(config):
            return
        project_id = _resolve_bus_project_id(config)
        if not project_id:
            return
        s = client.get_session(project_id, sid) or {}
        cur = ((((s.get("intent") or {}).get("working_target") or {})
                .get("target") or {}).get("id") or "")
        if cur == target_id:
            client.upsert_session_intent(project_id, sid, working_target={})
    except BaseException:
        return


def _refuse_prod_write_from_tests(config) -> bool:
    """テスト実行中のプロセスから本番クラウドへの session intent 書き込みを
    構造で拒む (ms-123 e-4029 の tap 閉じと同型)。判定は cloud_write_guard の
    唯一の決定連鎖 (is_test_context × is_prod_api_url × BEACON_ALLOW_PROD_TEST_
    WRITE 脱出口) に委ねる — 手元で組み直すと脱出口が silent に落ち、規則の
    真実源が二つに割れる (PR#758 保守性レビュー finding)。unit テストが fake
    クラウド (api.test 等) を指す場合は通る — ロジック自体はテスト可能なまま。"""
    import cloud_write_guard
    return cloud_write_guard.prod_test_write_blocked(
        str((config or {}).get("api_url") or ""))


def _claim_occupation_for_work(data, target_id) -> bool:
    """Stamp a live occupation claim on ANY target when a session starts working it
    (ms-142 T7 e-5162) — the generic sibling of ``milestone start``'s claim, so the
    "someone is sitting here now" layer covers operation / release / descriptor
    targets, not just milestones (closing the silent double-work hole, 理想像 §5).
    The release COUNTERPART is ``_release_occupation_for_transition``.

    ms-173 e-6564: stamp 成功時はセッション行の working_target 宣言にも同じ事実を
    書く (_declare_working_target_for_claim)。**milestone start (cmd_milestone の
    milestone_claim_occupation 経路) は意図的にこの宣言を配線していない** — 開発の
    MS は branch / fork.json からの derive が担当を既に正しく導出しており、宣言で
    上書きすると fork worktree の branch 切替 (milestone start が branch を作る) と
    競合するため。宣言の溶接対象は「derive が届かない target (営業の商談 等)」が
    通る本経路だけ (PR#758 保守性レビューで非対称の明文化を指摘され、ここに固定)。

    Returns ``True`` iff a claim was actually stamped (maint review e-5225: the
    return makes the CONDITIONAL nature visible at the call site and testable). Only
    stamps when a real session id resolves — a session-less context (test sandbox /
    scripted scaffold) returns ``False`` without touching the record, so it never
    perturbs a record's shape where there is no live session to claim on its behalf.
    A not-found target also returns ``False`` (best-effort). Warns (never blocks —
    soft claim, SPEC §3-3) on a collision with ANOTHER session's existing claim."""
    sid = _resolve_session_id() or ""
    if not sid:
        return False
    try:
        import agent as _agent_for_claim
        actor = _agent_for_claim.get_actor()
    except Exception:
        actor = {}
    try:
        _rec, previous = core.claim_occupation(
            data, target_id, session_id=sid,
            machine=actor.get("machine", ""), agent=actor.get("agent", ""))
    except ValueError:
        return False  # target not found — best-effort
    # ms-173 e-6564: claim と同じ事実をセッション行にも宣言する (運用室の担当が
    # 職種に依らず出るように)。stamp 成功後・警告表示の前後は問わない best-effort。
    _declare_working_target_for_claim(target_id, _rec)
    if previous and previous.get("session_id") and \
            previous.get("session_id") != sid:
        prev_sid = previous.get("session_id", "?")
        prev_machine = previous.get("machine", "?")
        # AX review e-5225: name the takeover semantics directionally — this session
        # OVERWROTE the prior claim (soft claim = last-writer-wins, not a lock), and
        # the displaced session still believes its claim is live (it is not notified).
        print(
            f"  [occupation] {target_id} は別セッション {prev_sid[:12]}... "
            f"({prev_machine}, claimed_at: {previous.get('claimed_at', '?')}) が "
            f"作業中でした。この claim を上書きしました (soft claim = last-writer-wins)。"
            f"旧セッションは自分の claim が有効と思っている可能性があります — "
            f"まだ動いているなら beacon dm で調整してください (二重作業防止)。",
            file=sys.stderr,
        )
    return True

def _print_evidence_guidance(eid: str, target_id: str) -> None:
    """Print the 'attach independent review evidence' guidance for a pending approval
    (ms-119 / e-4205, #504 maint review — this text was copied across the completion
    route, review-request, and the approve error; rendered once here). Interpolates
    the concrete target-id and enumerates the verdict vocabulary from its single
    source (#504 AX review — no bare <id> / <v> placeholders)."""
    verdicts = "|".join(_ta.REVIEW_EVIDENCE_VERDICTS)
    print(f"  独立証拠 (= 承認の前提, ms-119/e-4205): "
          f"`beacon review context --type attainment --target {target_id}` で判定を"
          f"生成し、")
    print(f"    `beacon target attach-review-evidence {eid} --verdict <{verdicts}> "
          f"--summary <text>` で記録 (無ければ approve は --acknowledge-no-evidence を要求)")

def _spec_updated_at_for_target(target_id: str) -> Optional[str]:
    """The SPEC doc's ``updated_at`` for a target, or None (ms-119 / e-4597).

    Evidence for the task↔SPEC last-written-intent tie-breaker in the attainment
    disposition gate: reuses the single-source _spec_doc_for_target scan.
    Best-effort — no spec / transport failure → None (the tie-breaker is simply
    omitted, never wrong).

    **kind は推測しない** (ms-119 e-7438 / 独立 AX レビュー 最終周)。以前は id の
    接頭辞から当てていた (``op-`` → operation、それ以外は milestone)。id は
    descriptor target (``rel-1`` / ``ctr-2`` 等) かどうかを語らないので、descriptor
    target はすべて milestone と誤って扱われ、その SPEC は見つからなかった (= この
    tie-breaker が黙って効かない)。``kind=None`` は「3 つの link field すべてを
    試す」の意味で、推測の代わりに全部見る。"""
    if not target_id:
        return None
    doc = _spec_doc_for_target(target_id, None)
    if not doc:
        return None
    return doc.get("updated_at") or None

def _spec_exists_for_ms(ms_id: str) -> bool:
    """True if any spec-scoped document is attached to ms_id (delegates to the
    single-source scan _spec_doc_for_target)."""
    return _spec_doc_for_target(ms_id, "milestone") is not None

# ---------------------------------------------------------------------------
# ms-127 e-4856: promoted from commands.py during the pr-family split.
# The review-due trigger helpers (+ _REVIEW_DUE_SUFFIX) are shared by BOTH the
# pr handlers (cmd_pr.py) and the `beacon review` handlers still in commands.py;
# they live here so both import them by bare name without a cmd_pr<->commands
# cycle.
# ---------------------------------------------------------------------------
#: ``@`` separates the PR number from the repository, ``~`` separates owner from
#: repo. Neither character is legal in a repository slug (``core.is_repo_slug``
#: allows only ``[A-Za-z0-9._-]``), so the boundaries can never be misread —
#: unlike a ``-`` or ``_`` separator, which a repo name can itself contain.
_REVIEW_DUE_REPO_SEP = "@"
_REVIEW_DUE_OWNER_SEP = "~"

#: 旧式 (リポジトリを名前に持たない) トリガー / マーカーを受け続ける判断と、
#: **その廃止条件** —— 1 箇所に書く (独立保守性レビュー low)。
#:
#: 以前はこの判断の理由が 4 つの関数の docstring に別々の散文で書かれており、
#: 廃止してよいかを後から読む人が「同じ判断が 4 回繰り返されている」ことに
#: 気づけなかった (= 4 箇所を手で見直さないと廃止できない)。
#:
#: **なぜ受け続けるか**: この変更より前に発火したトリガーは番号だけの名前で
#: ディスクに在る。読み取り側が受けなければ、実施済み / 未実施の判定から静かに
#: 外れて関門が壊れる (既存のトリガーを孤児にする)。
#:
#: **廃止してよい条件**: 対象プロジェクトの ``.beacon/triggers/`` に
#: ``@`` を含まない ``*-review-due-<数字>.json`` が 1 つも無くなったとき。
#: open な PR の寿命 (= 数日〜数週) を超えれば自然に満たされる。
#: 廃止するときに直す場所は ``review_due_filename`` /
#: ``parse_review_due_filename`` / ``_clear_review_due_for_pr`` /
#: ``_pr_open_review_nudge_pending_types`` / ``_pr_open_reviewed_marker_path`` /
#: ``cmd_review_skip`` の義務確認 —— この一覧がここに在ることが要点。
LEGACY_REVIEW_DUE_TOLERANCE = (
    "リポジトリを名前に持たない旧式のトリガー / マーカーも受ける "
    "(既存のトリガーを孤児にしないため)。廃止条件は "
    "commands_shared.LEGACY_REVIEW_DUE_TOLERANCE の注記を参照 (ms-166 e-6971)。")


def review_due_filename(review_type: str, pr_number: str,
                        pr_repo: str = "") -> str:
    """レビュー未実施トリガーのファイル名を組む **唯一の場所** (ms-166 e-6971)。

    名前が **(リポジトリ, 番号)** を表すのが要点。番号だけを名前にしていたとき、
    独立 AX レビューが実測で次を示した: 1 つのプロジェクトで 2 リポジトリの PR#3 を
    扱っている状態で ``beacon review done --pr 3 --repo 無関係/リポジトリ`` と
    打つと、番号だけで同定される同じファイルが消え、**どちらのリポジトリの PR#3 も
    承認が通る** (サンドボックスで `pr approve` が両方 exit 0 を実測)。
    台帳の差し引き側に repo の判定を足してあったが、その手前でトリガー一覧が空に
    なるため **一度も評価されなかった** —— 「足した」と「配線されている」は別。

    リポジトリが不明なときは番号だけの名前 (= 従来と同じ) を返す。両形を受ける
    判断とその廃止条件は ``LEGACY_REVIEW_DUE_TOLERANCE`` に 1 箇所だけ書いてある
    (ここで再論しない —— 同じ判断を 4 箇所に散文で書いていたのが保守性レビュー low)。

    組み立てと読み取りがこの 2 関数に閉じているのは、以前この名前が 5 箇所で手組み
    されていて、1 箇所だけ直しても残り 4 箇所で同じ取り違えが起き続ける形だったため
    (``tests/test_pr_identity_repo_e6971_e6972.py`` が構造で数えている)。
    """
    base = f"{review_type}-review-due-{pr_number}"
    repo = str(pr_repo or "").strip()
    # 形が違う repo は **名前に入れない** (独立保守性レビュー high)。入れると区切り
    # 文字と衝突して、書いた名前と読み戻した repo が一致しなくなる (= その PR 自身の
    # 関門が空になる)。値が入る場所 (core.extract_pr_repo_from_url /
    # core.recorded_pr_repo) でも検査しているが、ここでも閉じる —— この関数は
    # 「どんな値でも安全な名前を返す」と名乗っているので、名乗りを実装で守る。
    if repo and not core.is_repo_slug(repo):
        repo = ""
    if not repo:
        return f"{base}.json"
    return (f"{base}{_REVIEW_DUE_REPO_SEP}"
            f"{repo.replace('/', _REVIEW_DUE_OWNER_SEP)}.json")


def parse_review_due_filename(filename: str):
    """ファイル名から ``(review_type, pr_number, pr_repo)`` を取る。該当しなければ None。

    ``pr_repo`` は「リポジトリが名前に入っていない」= 不明のとき空文字。推測で
    埋めない —— 不明を特定のリポジトリとみなすと、関門を外してよいかの判定を捏造する。
    """
    if not filename.endswith(".json"):
        return None
    stem = filename[: -len(".json")]
    repo = ""
    if _REVIEW_DUE_REPO_SEP in stem:
        stem, _sep, encoded = stem.partition(_REVIEW_DUE_REPO_SEP)
        repo = encoded.replace(_REVIEW_DUE_OWNER_SEP, "/")
    # 両形 (repo 付き / 旧式) を受ける: ``LEGACY_REVIEW_DUE_TOLERANCE``。
    marker = _REVIEW_DUE_SUFFIX  # "-review-due-"
    # **最初の出現**で割り、番号は数字だけを受ける (独立保守性レビュー high)。
    #
    # 旧実装は `rfind` (最後の出現) で割り、番号の形を見ていなかった。judge が実測
    # した通り、番号に `-review-due-` を含む値が入ると
    # `ax-review-due-5-review-due-9` が「種別 ax-review-due-5 / 番号 9」と読まれ、
    # **無関係な PR#9 の関門に誤帰属**する (しかも元の番号では消せないので永久に残る)。
    # 最初の出現で割れば種別は `ax`、番号は `5-review-due-9` となり数字でないので
    # **None を返して拒否する** —— 誤った対象に帰属させるより、読めないと言う。
    idx = stem.find(marker)
    if idx <= 0:
        return None
    review_type = stem[:idx]
    pr_number = stem[idx + len(marker):]
    if not review_type or not pr_number.isdigit():
        return None
    return (review_type, pr_number, repo)


def _fire_review_due_for_pr(review_type: str, label: str, pr_number: str,
                            pr_title: str, pr_url: str,
                            pr_repo: str = "") -> None:
    """Write a '<type>-review-due' trigger for a PR-bound review (ms-119).

    One trigger file per review type so each re-surfaces (via ``beacon trigger
    check`` / session-start) and clears independently. Advisory only — never
    blocks. Best-effort: a bad PR number / IO error is swallowed so recording a
    PR never fails over a trigger write.
    """
    if not pr_number:
        return
    # 番号が数字でないと、書いた名前を読み戻せない / 別の PR に誤帰属する
    # (独立保守性レビュー high)。best-effort の経路なので落とさず、書かずに戻る。
    if not str(pr_number).strip().isdigit():
        print(f"Warning: PR 番号が数字ではないため review-due トリガーを書きません "
              f"({pr_number!r})。名前を読み戻せず、別の PR の関門に誤帰属する"
              f"ためです (ms-166 e-6971)。", file=sys.stderr)
        return
    try:
        triggers_dir = _get_triggers_dir()
        os.makedirs(triggers_dir, exist_ok=True)
        import datetime
        _name = review_due_filename(review_type, pr_number, pr_repo)
        trigger_data = {
            "name": _name[: -len(".json")],
            "kind": f"{review_type}-review-due",
            "pr_number": pr_number,
            # ms-166 e-6971: どのリポジトリの番号か。名前にも入るが、payload にも
            # 持たせるのは読み手 (`beacon trigger check` の表示 / 人) が名前を
            # 分解せずに読めるようにするため。空文字 = 不明。
            "pr_repo": str(pr_repo or "").strip(),
            "pr_url": pr_url,
            "review": review_type,
            "message": (
                f"PR #{pr_number} \"{pr_title or pr_url}\" が作成されました "
                f"({label} の節目)。文脈ゼロの独立 judge に原典と差分を渡して "
                f"drift を確認してください: "
                f"`/beacon-review-run --type {review_type} --pr {pr_number}` "
                f"(または `beacon review context --type {review_type} --pr {pr_number}`)。"
            ),
            "created_at": datetime.datetime.now().isoformat(),
        }
        trigger_path = os.path.join(triggers_dir, _name)
        with open(trigger_path, "w", encoding="utf-8") as f:
            json.dump(trigger_data, f, ensure_ascii=False)
            f.write("\n")
    except OSError:
        return

def _clear_review_due_for_pr(review_type: str, pr_number: str,
                             pr_repo: str = "",
                             repo_confirmed: bool = False) -> None:
    """Remove a '<type>-review-due' trigger once the PR closes / merges — the
    interface / code-change 節目 is resolved (ms-119). Best-effort.

    **リポジトリで絞る** (ms-166 e-6971)。番号だけで消していたとき、独立 AX レビューが
    「``review done --pr 3 --repo 無関係/リポジトリ`` で、どちらのリポジトリの PR#3 も
    承認が通る」ことを実測した。関門を外す主経路はこのファイルの削除なので、ここが
    リポジトリ非依存なら、台帳側に repo 判定を足しても意味がない。

    ``pr_repo`` が分かっているとき: そのリポジトリ用のファイルと、**リポジトリを
    持たない旧式のファイル** (``LEGACY_REVIEW_DUE_TOLERANCE``) を消す。旧式はどのリポジトリのものか記録が無いので
    repo で区別できない —— 区別できないことを黙って「別リポジトリだから残す」と
    決めるのも「同じだから消す」と決めるのも推測なので、**消した事実を開示する**
    (関門が外れたことに気づけるようにする)。他の **既知の** リポジトリのファイルは
    決して消さない。

    ``pr_repo`` が空 (= 呼び出し側もどのリポジトリか分からない) とき: 旧式のファイル
    だけを消し、リポジトリ付きのファイルは **残す**。関門は残す側に倒す。

    ``repo_confirmed`` (独立 AX レビュー high): ``pr_repo`` が **確かな出自**
    (明示の ``--repo`` / 記録の構造化フィールド) から来たかどうか。cwd のリポジトリ
    から **推測した** 値では、リポジトリ無しの旧式トリガーを引退させない。
    judge の実測: 無関係な cwd で ``beacon review done --pr 42`` (``--repo`` 無し) を
    打つと、cwd のリポジトリを名乗って共有された旧式トリガーを消し、別リポジトリの
    同番号の PR が **一度もレビューされずに** 承認可能になった。
    「推測した身元で曖昧な印を引退させてはならない」が規則。
    """
    if not pr_number:
        return
    repo = str(pr_repo or "").strip()
    triggers_dir = _get_triggers_dir()
    legacy = review_due_filename(review_type, pr_number, "")
    targets = []
    if repo:
        targets.append(review_due_filename(review_type, pr_number, repo))
    # 旧式を消すのは「リポジトリを特定できていない (= 旧式しか手掛かりが無い) 」
    # か「確かな出自の repo で来た」ときだけ。推測した repo では触らない。
    if (not repo) or repo_confirmed:
        targets.append(legacy)
    elif os.path.isfile(os.path.join(triggers_dir, legacy)):
        print(f"ℹ リポジトリを持たない旧式のレビュー未実施トリガー ({legacy}) は"
              f"残しました。この実行の {repo} は cwd から **推測した** 値なので、"
              f"旧式の印がこのリポジトリのものだと確かめられません。確かなら "
              f"`--repo {repo}` を明示して打ち直してください (ms-166 e-6971)。",
              file=sys.stderr)
    for name in targets:
        path = os.path.join(triggers_dir, name)
        try:
            if not os.path.isfile(path):
                continue
            os.remove(path)
        except OSError:
            continue
        if repo and name == legacy:
            print(f"ℹ リポジトリを持たない旧式のレビュー未実施トリガー "
                  f"({name}) を消しました。どのリポジトリの PR #{pr_number} に対して"
                  f"発火したものか記録が無いため、{repo} のものかは機械で区別でき"
                  f"ません (ms-166 e-6971)。", file=sys.stderr)

def _fire_pr_open_review_triggers(pr_number: str, pr_title: str, pr_url: str,
                                  pr_repo: str = "") -> None:
    """Fire a review-due trigger for EVERY judge-run review type that binds to the
    PR-open 節目 (ms-119 / e-4003 + maintainability).

    Data-driven: the set of PR-bound reviews is read from the review-type registry
    (descriptor ``fires_on == "pr-open"``), so adding a new PR-bound review type
    (drop a review-type.json with fires_on=pr-open) makes it auto-fire here with
    **no code change** — e-4009's data-driven registry, extended from *assembly*
    to *firing*. Today AX and maintainability both bind here; philosophy /
    attainment bind to target transitions instead (see _fire_review_due_trigger).
    """
    if not pr_number:
        return
    import review_spine
    for tid, desc in review_spine.judge_run_review_types().items():
        if desc.get("fires_on") != "pr-open":
            continue
        _fire_review_due_for_pr(tid, desc.get("label", tid), pr_number, pr_title,
                                pr_url, pr_repo=pr_repo)


def _clear_pr_open_review_triggers(pr_number: str, pr_repo: str = "",
                                   repo_confirmed: bool = True) -> None:
    """Clear all PR-open review-due triggers for a PR (ms-119). Mirror of
    _fire_pr_open_review_triggers over the same registry set. ms-127 e-4859:
    promoted here alongside its fire counterpart so the fire/clear pair shares a
    single canonical home (the pr close/merge handlers in cmd_pr.py and any
    review-family caller import it from here)."""
    if not pr_number:
        return
    import review_spine
    for tid, desc in review_spine.judge_run_review_types().items():
        if desc.get("fires_on") != "pr-open":
            continue
        _clear_review_due_for_pr(tid, pr_number, pr_repo=pr_repo,
                                 repo_confirmed=repo_confirmed)
    # ms-166 e-6899: 横断台帳からも落とす (育ち続けないように)。
    forget_review_done_across_worktrees(pr_number)
    # ms-119 e-4060: PR resolved (merged/closed) → drop the reviewed done-marker
    # too, so the trigger dir does not accumulate stale markers.
    #
    # ms-119 (独立保守性レビュー 7 周目 medium): **発行した差分の印も同じ扱い**。
    # 新しく永続状態を足したとき、兄弟 (reviewed marker) の寿命管理の隣に置いた
    # のに繋ぎ忘れていた —— 上のコメントが「育ち続けないように」と明言している
    # 場所の真横で、繋がっていない状態を作っていた。読み手は「PR スコープの印は
    # ここで片付く」と正しく読むので、片方だけ漏れていると気づけない
    # (ms-80 e-1829 で release-marker が蓄積した前例と同じ型)。
    #
    # 1 件ずつ失敗を許す (PR #849 独立保守性レビュー 2 周目): 以前はループ全体を
    # 1 つの try で囲んでいたので、1 件の OSError で残りを黙って片付けずに止まった。
    # 印の置き場が全 worktree 共有になり、別の作業フォルダが同時に片付ける競合
    # (exists が真のあとに相手が消す) が現実に起きうるので、消えていれば無視して続ける。
    for marker in (reviewed_marker_paths(pr_number, pr_repo)
                   | issued_bundle_sha_paths(pr_number)):
        try:
            os.remove(marker)
        except OSError:
            # FileNotFoundError (相手が先に消した) も権限等の失敗も、この 1 件を
            # 飛ばして残りを片付け続ける。
            continue


_REVIEW_DUE_SUFFIX = "-review-due-"

def _pr_open_review_nudge_pending_types(pr_number: str, pr_repo: str = "") -> list:
    """**促し (ナッジ) の面**: この PR のレビュー未実施トリガーがまだ残っている種別。

    関門ではない。関門は ``pr_review_obligations`` (ms-119 e-6859)。

    名前に ``nudge`` を入れてあるのは、以前この関数が
    ``_pending_review_types_for_pr`` という **どちらの面か言わない名前** だったため。
    独立保守性レビューの指摘: 文脈ゼロの AI が「PR のレビュー義務」を grep すると
    この名前が真っ先に見つかり、しかも既存の試験が大量に直接呼んでいるので
    「これが正しい API」と誤認する。この課題の主題が「お願いではなく構造で閉じる」
    なのに、この 1 関数の誤用防止だけ長い docstring (= お願い) に依存していた。
    名前で予告すれば、散文を読まなくても面が分かる。

    かつてこれが ``beacon pr approve/merge`` の唯一の関門信号だった (e-4060)。
    しかしこの面は **トリガーファイルの有無** を読むので、``beacon review done``
    が消したら以後どれだけコミットを積んでも空のまま = 「実施済み」になる。
    実測 (PR #785 / #834 / #835 / #836): judge が一度も見ていない差分に対して
    ``beacon-review-gate`` が緑になった。関門は ``pr_review_obligations``
    (= 必須種別から導出し、実施記録を **sha で** 突き合わせる) に移してある。

    ここが残っているのは 2 つの用途のため:
      * ナッジの表示 (``beacon trigger check`` / ``review done`` の「残り」)
      * **この (リポジトリ, 番号) に節目が発火したか** の判定 —— ``review done``
        の ``--repo`` 取り違え検知 (ms-166 e-6971) がこれに依存する。導出側は
        必須種別から始まるので「元から義務が無かった」を表現できない。

    新しい呼び出し側がここを関門として読まないこと。関門が欲しいなら
    ``pr_review_obligations`` を使う。

    ``pr_repo`` (ms-166 e-6971): which repository this number belongs to. When
    given, a ledger record for a **different** repository does not count as
    "already reviewed" — otherwise a project that tracks two repositories would
    have PR#3 of one lift the gate for PR#3 of the other. Records written before
    the repository was captured carry no repo and **still count**
    (``LEGACY_REVIEW_DUE_TOLERANCE``): tightening a
    gate silently against existing records would turn reviews that really were
    performed into un-performed ones, with no way for the operator to tell why.
    """
    pr_number = str(pr_number or "").strip()
    if not pr_number:
        return []
    pr_repo = str(pr_repo or "").strip()
    out: list = []
    try:
        for fn in sorted(os.listdir(_get_triggers_dir())):
            parsed = parse_review_due_filename(fn)
            if parsed is None:
                continue
            rtype, fn_pr, fn_repo = parsed
            if fn_pr != pr_number:
                continue
            # ms-166 e-6971: **別の既知リポジトリ** のトリガーはこの PR の関門では
            # ない。リポジトリが不明な側 (旧式のトリガー / 呼び出し側が repo を
            # 知らない) は絞り込めないので残す = 関門を残す側に倒す。
            if pr_repo and fn_repo and fn_repo != pr_repo:
                continue
            try:
                with open(os.path.join(_get_triggers_dir(), fn),
                          encoding="utf-8") as f:
                    rtype = json.load(f).get("review") or rtype
            except (OSError, ValueError):
                pass
            # 旧式と repo 付きの両方が在りうるので重複を畳む (同じ種別を 2 回
            # 「未実施」と数えると、利用者には別の 2 件に見える)。
            if rtype and rtype not in out:
                out.append(rtype)
    except OSError:
        return []
    # ms-166 e-6899: 別の作業フォルダ (fork した worktree) で実施したレビューを
    # 差し引く。トリガーファイルは cwd ごとなので、fork が消せるのは自分のぶん
    # だけ。実施した事実は横断台帳に在るので、ここで引く。
    #
    # これが無いと、fork で正しく実施したレビューが親から「未実施」に見え、
    # 回復手段が「親で打ち直す (= 判断記録が重複する)」か
    # 「override で飛ばしたことにする (= 記録が嘘になる)」しか無くなる。
    done = _read_review_done_ledger().get((REF_KIND_PR, pr_number)) or []
    pr_repo = str(pr_repo or "").strip()
    if pr_repo:
        # ms-166 e-6971: 台帳の記録が **どのリポジトリの** PR に対する実施かを見る。
        # repo を持たない古い記録は従来どおり差し引く (= 黙って厳しくしない)。
        _repo_of = {str(r.get("review_type") or ""): str(r.get("pr_repo") or "").strip()
                    for r in review_done_provenance(pr_number)
                    if isinstance(r, dict)}
        done = [t for t in done
                if not _repo_of.get(t) or _repo_of.get(t) == pr_repo]
    subtracted = [t for t in out if t in done]
    if subtracted:
        # **何を誰の記録で差し引いたかを開示する** (独立レビュー AX high)。
        # 台帳はローカルのファイルなので手で書けば偽装できる —— それは旧機構
        # (cwd の trigger ファイルを消す) でも同じだったが、横断台帳は全 worktree に
        # 効くので 1 回の偽装の影響範囲が広い。ファイルの編集自体は防げないので、
        # **黙って関門が外れないようにする**: 誰の記録で外したかを必ず言い、
        # 出自が無い記録ならそれも言う。
        _announce_review_ledger_subtraction(pr_number, subtracted)
        out = [t for t in out if t not in done]
    return out


def _announce_review_ledger_subtraction(pr_number: str, subtracted: list) -> None:
    """横断台帳で関門から差し引いた分を、出自つきで stderr に開示する。"""
    prov = {r.get("review_type"): r for r in review_done_provenance(pr_number)
            if isinstance(r, dict)}
    # ms-166 e-6971 (独立 AX レビュー medium): 見出しで原因を「別の作業フォルダ」
    # だけに決めつけない。台帳の記録はリポジトリを **持たない旧式** でもありうるので、
    # その場合に「同じコードベースの別チェックアウトなら安全」と読ませてしまう
    # (repo 行の値を worktree の識別子と誤読させる)。何で差し引いたかを見出しで言う。
    _unknown_repo = [t for t in subtracted
                     if not str((prov.get(t) or {}).get("pr_repo") or "").strip()]
    _why = ("別の作業フォルダ、またはリポジトリ未記録の旧式の記録"
            if _unknown_repo else "別の作業フォルダ")
    lines = [f"ℹ PR #{pr_number} の独立レビュー {len(subtracted)} 件は、{_why}"
             f"で実施済みとして台帳に在るため関門から差し引きました:"]
    for t in sorted(subtracted):
        rec = prov.get(t) or {}
        who = rec.get("recorded_by") or "(出自不明)"
        when = rec.get("recorded_at") or "(時刻不明)"
        where = rec.get("recorded_in_cwd") or "(場所不明)"
        # ms-166 e-6971: **どのリポジトリの差分に対する実施か** も開示する。
        # これが無いと、関門を外した記録がどの差分のものか後から辿れない。
        repo = rec.get("pr_repo") or "(リポジトリ未記録)"
        lines.append(f"    {t}: {repo} / {who} / {when} / {where}")
        if not rec:
            lines.append(f"      ⚠ この種別の記録に出自がありません "
                         f"(台帳ファイルが手で書かれた可能性)")
    print("\n".join(lines), file=sys.stderr)

def write_reviewed_marker(pr_number: str, pr_repo: str, reviewed_sha: str) -> None:
    """再発火抑止マーカーに **どの差分まで見たか** を書く (ms-119 e-6859)。

    以前はレビュー種別の文字列だけを書いていたので、マーカーが在る = 以後
    **永久に** 再発火を抑止した。独立 AX レビューが実測した欠陥: 古い head に
    ``review done`` した後、新しいコミットを積んで ``beacon trigger check`` を
    叩いても促しが 1 件も出ない。関門 (approve/merge) は正しく止まるが、
    ``BEACON_REVIEW_GATE_CI`` 未設定のリポジトリでは ``gh pr merge`` や UI の
    マージボタンが関門を経由しないので、**促しの空リストを信じて直接マージ経路へ
    進むと、この課題が塞いだはずの事故が「読み取り専用の確認経路」側で再発する**。

    なので抑止は「この sha まで見た」という条件付きにする。sha が分からなければ
    何も書かない —— **促しは出す側に倒す** (促しは止める力を持たないので、
    過剰に出て煩いのは実害が小さいが、出ないのは事故に直結する)。
    """
    reviewed_sha = str(reviewed_sha or "").strip()
    if not reviewed_sha:
        return
    try:
        os.makedirs(_get_triggers_dir(), exist_ok=True)
        path = _pr_open_reviewed_marker_path(pr_number, pr_repo)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"reviewed_sha": reviewed_sha,
                       "pr_number": str(pr_number or ""),
                       "pr_repo": str(pr_repo or "")}, f, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        return


def reviewed_marker_sha(pr_number: str, pr_repo: str = "") -> Optional[str]:
    """マーカーが「ここまで見た」と言っている sha。無ければ None。

    旧形式 (レビュー種別の文字列だけが入っている) は **sha 不明** として ``""``
    を返す —— 「どの差分まで見たか」を言っていないので、促しの抑止には使えない
    (``LEGACY_REVIEW_DUE_TOLERANCE`` の判断は関門側の話。促しは出す側に倒す)。
    マーカーがそもそも無ければ None。
    """
    for path in sorted(reviewed_marker_paths(pr_number, pr_repo)):
        try:
            with open(path, encoding="utf-8") as f:
                raw = f.read().strip()
        except OSError:
            continue
        try:
            rec = json.loads(raw)
        except ValueError:
            return ""          # 旧形式 = sha 不明
        if isinstance(rec, dict):
            return str(rec.get("reviewed_sha") or "").strip()
        return ""
    return None


def reviewed_marker_paths(pr_number: str, pr_repo: str = "") -> set:
    """再発火抑止マーカーの **全ての住所** を返す (ms-166 e-6971)。

    リポジトリ別の名前と旧式 (リポジトリ無し) の名前の 2 つ。独立保守性レビュー
    medium: この 2 要素の集合が 2 箇所で手組みされていた
    (``cmd_trigger._reviewed_marker_covers_head`` と
    ``_clear_pr_open_review_triggers``)。3 つ目の形を足す / 旧式を廃止するときに
    片方だけ直すと、**再発火の抑止と merge 時の後片付けが「レビュー済みか」で
    食い違う** —— この MS が直している欠陥の再発そのもの。数える場所を 1 つにする。
    """
    return {_pr_open_reviewed_marker_path(pr_number, pr_repo),
            _pr_open_reviewed_marker_path(pr_number)}


def _pr_open_reviewed_marker_path(pr_number: str, pr_repo: str = "") -> str:
    """再発火抑止マーカーの path。``pr_repo`` を渡すとリポジトリ別になる。

    ms-166 e-6971: 関門には使わない印 (= tick anchor が review-due を再発火させない
    ための抑止) だが、番号だけだと 2 リポジトリの同番号で片方の「実施済み」が
    もう片方の発火を止める。リポジトリが分かるなら分ける。読み取り側は旧式
    (リポジトリ無し) も見る —— 判断と廃止条件は ``LEGACY_REVIEW_DUE_TOLERANCE``。
    """
    repo = str(pr_repo or "").strip()
    if not repo:
        return os.path.join(_get_triggers_dir(), f".reviewed-pr-{pr_number}")
    return os.path.join(
        _get_triggers_dir(),
        f".reviewed-pr-{pr_number}{_REVIEW_DUE_REPO_SEP}"
        f"{repo.replace('/', _REVIEW_DUE_OWNER_SEP)}")


#: 「judge に渡した差分」の印を置く、全 worktree で共有のディレクトリ名
#: (ms-119 e-7527)。git の共有ディレクトリ直下に置く —— 兄弟の
#: ``_REVIEW_DONE_DIR`` (実施台帳) と同じ置き場。
_ISSUED_BUNDLE_DIR = "beacon-review-issued"


def _issued_bundle_dir() -> str:
    """「judge に渡した差分」の印の置き場。共有が取れなければ cwd の triggers。

    **なぜ共有置き場か** (ms-119 e-7527, 2026-11-18 実測): 初版はこの印を
    ``_get_triggers_dir()`` (= 作業記録ファイルの親 + /triggers) に置いていた。
    そこはチェックアウトごとに別なので、worktree で ``review context`` を発行して
    本体で ``review done`` を打つと印が見つからず、既定の sha が 3 段目
    (gh の「いまの PR head」) に落ちた —— judge が読んでいない版に判子が付く、
    この印が塞ぐために作られた欠陥そのもの。PR #811 のレビューで実際にそうなり、
    本体の ``.beacon/triggers/`` に ``.issued-pr-*`` は 0 件だった。

    実施台帳 (``_review_done_dir``) は ms-166 e-6899 で既に共有置き場へ移っており、
    この印だけが取り残されていた。**入口を 1 つに寄せる** ため、共有置き場の解決は
    ``_worktree_shared_dir`` をそのまま使う (git に worktree の素性を尋ねる箇所を
    増やさない)。判定は完全一致のまま —— 置き場を変えるだけで、比べ方は緩めない。
    """
    shared = _worktree_shared_dir()
    if shared:
        return os.path.join(shared, _ISSUED_BUNDLE_DIR)
    return _get_triggers_dir()


#: 発行元ごとの下位フォルダの接頭辞 (PR #849 独立 AX レビュー 2 周目 silent)。
_ISSUER_SUBDIR_PREFIX = "from-"


def _issued_bundle_issuer_dir() -> str:
    """**この作業フォルダが** 印を書く場所 = 共有置き場の下の発行元ごとのフォルダ。

    **なぜ発行元で分けるか** (PR #849 独立 AX レビュー 2 周目, silent): 置き場を
    全 worktree 共有にした初版は、印の鍵が (PR, 種別, リポジトリ) の 1 枠だった。
    fork が sha aaaa で bundle を発行して judge に渡している間に、親が同じ PR を
    新しい head bbbb で発行し直すと、fork の印が **黙って上書き** され、fork の
    ``review done`` が「judge に渡した bundle の差分」として bbbb を記録した ——
    e-7527 が塞ごうとした「judge が読んでいない版に判子」そのもの。チェックアウト
    ごとに別枠だった修正前には起きなかった、共有化が持ち込んだ穴。

    発行元ごとに書けば上書きは起きない。読む側 (``issued_bundle_candidates``) は
    全発行元を見て、食い違えば **どれかを黙って選ばず止まる**。

    発行元の識別は作業記録の置き場 (``_get_triggers_dir()``) の絶対パスの hash ——
    チェックアウトごとに必ず別で、同じチェックアウトなら毎回同じ。
    """
    origin = os.path.abspath(_get_triggers_dir())
    tag = hashlib.sha1(origin.encode("utf-8")).hexdigest()[:12]
    return os.path.join(_issued_bundle_dir(), f"{_ISSUER_SUBDIR_PREFIX}{tag}")


def _issued_bundle_prefix(pr_number: str) -> str:
    """この PR の印のファイル名の接頭辞。書く側と片付ける側が共有する唯一の形。

    PR #849 独立保守性レビュー: 以前は path 生成と片付けの列挙で同じ接頭辞を
    別々の f 文字列で書いていた。形を変える AI が片方だけ直すと印が片付かず、
    置き場が全 worktree 共有になったいま、溜まった印の被害が全作業フォルダに及ぶ。
    """
    return f".issued-pr-{str(pr_number).strip()}."


def _issued_bundle_sha_path(pr_number: str, pr_repo: str = "",
                            review_type: str = "",
                            directory: Optional[str] = None) -> str:
    """judge に渡した bundle の head_sha を刻む path。

    住所の形は再発火抑止マーカー (``_pr_open_reviewed_marker_path``) に揃える
    —— dot-file で、リポジトリが分かるなら分ける。種別まで分けるのは、束 (batch)
    で 2 種別を同じ差分で発行したあと片方だけ再発行された場合に、もう片方が
    新しい sha を拾わないため。

    ``directory`` 省略時は ``_issued_bundle_issuer_dir()`` (= 共有置き場の下の、
    この作業フォルダの発行元フォルダ)。他の発行元や旧い置き場を読むときは明示で渡す。
    """
    if directory is None:
        directory = _issued_bundle_issuer_dir()
    repo = str(pr_repo or "").strip()
    rt = str(review_type or "").strip() or "any"
    base = f"{_issued_bundle_prefix(pr_number)}{rt}"
    if not repo:
        return os.path.join(directory, base)
    return os.path.join(
        directory,
        f"{base}{_REVIEW_DUE_REPO_SEP}"
        f"{repo.replace('/', _REVIEW_DUE_OWNER_SEP)}")


def _issued_bundle_dirs_to_read() -> list:
    """印を **読む / 片付ける** ときに見るディレクトリ (重複なし、優先順)。

    1. 共有置き場の下の **全発行元** のフォルダ (今の書き込み先。自分の分も他の
       作業フォルダの分も含む)
    2. cwd の triggers (e-7527 以前に書かれた印の置き場)

    2 を残すのは、修正前に発行して done 待ちの印を孤児にしないため。旧い置き場は
    その cwd からしか見えないので、作業フォルダ横断の効果は 1 だけが持つ。

    **撤去条件**: 印は PR の解決 (merge / close) で片付くので、2 が要るのは
    e-7527 (PR #849) の取り込み前に ``review context --pr`` を発行した PR が
    開いている間だけ。それらがすべて解決したら 2 を外し、この関数を
    1 だけを返す形にしてよい (撤去はこの関数 1 か所で済む)。
    """
    root = _issued_bundle_dir()
    dirs = []
    try:
        dirs = [os.path.join(root, n) for n in sorted(os.listdir(root))
                if n.startswith(_ISSUER_SUBDIR_PREFIX)
                and os.path.isdir(os.path.join(root, n))]
    except OSError:
        pass
    legacy = _get_triggers_dir()
    if legacy not in dirs:
        dirs.append(legacy)
    return dirs


def write_issued_bundle_sha(pr_number: str, pr_repo: str,
                            review_type: str, head_sha: str) -> None:
    """bundle を **発行した** ときに、その差分の sha を刻む (ms-119)。

    **なぜこれが要るか** (独立 AX レビュー 6 周目 silent): この課題の中心的な
    主張は「judge が見た差分に対してだけ関門が開く」だが、``review done`` の
    既定の sha は **その時点で gh に聞いた「いまの PR head」** だった。bundle を
    発行してから done を打つまでに誰かが push すると、judge が一度も見ていない
    差分に対して関門が緑になる —— PR #785 / #834〜836 で実際に起きた欠陥クラス
    そのものが、新設した機構を **使わないだけで** 再現する。

    judge を回す唯一の実運用経路 (``/beacon-review-run`` Skill) は
    ``--reviewed-sha`` を渡す手順を持っていなかったので、**既定経路では必ず
    この穴を通っていた**。Skill の散文に「渡せ」と書くだけでは、この MS が
    何度も構造で閉じてきた「お願い依存」をレビュー機構自身に作ることになる。
    だから **発行した側が刻み、記録する側がそれを既定の供給源にする**。

    これは関門ではなく **測定の補助**。刻めなかった / 読めなかったときは
    従来どおり gh に問い合わせるので、この印が無い環境でも挙動は退行しない。
    """
    sha = str(head_sha or "").strip()
    if not sha or not pr_number:
        return
    try:
        path = _issued_bundle_sha_path(pr_number, pr_repo, review_type)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            # 2 行目に発行元 (作業記録の置き場) を残す。食い違いで止まったとき、
            # どの作業フォルダの発行かを名指すため (PR #849 独立 AX 3 周目)。
            # 読む側は 1 行目だけを sha として読むので、旧い 1 行の印も読める。
            f.write(sha + "\n" + os.path.abspath(_get_triggers_dir()) + "\n")
    except OSError:
        # 刻めなくても発行は止めない (測定の補助なので、落とす価値が無い)。
        return


def issued_bundle_sha_paths(pr_number: str) -> set:
    """この PR の「発行した差分」の印の **全ての住所** を返す (ms-119)。

    **なぜ種別の台帳から組み立てないのか** (独立保守性レビュー 7 周目 medium):
    片付けは「いま必須の種別」ではなく「過去に刻まれた全部」を対象にしたい。
    registry から列挙すると、種別を増減した後に **古い種別の印が取り残される**
    (しかも誰も参照しないので気づけない)。だからディレクトリを見て接頭辞で
    拾う —— 片付けの網羅性は、現在の設定ではなく実際に在るファイルで決める。

    兄弟の ``reviewed_marker_paths`` が住所を 2 つ手で並べているのに対し、
    こちらは数が種別数 × リポジトリ有無で増えるため、集合を作る側を 1 箇所に
    寄せる方を選んだ。
    """
    num = str(pr_number or "").strip()
    if not num:
        return set()
    prefix = _issued_bundle_prefix(num)
    found: set = set()
    for tdir in _issued_bundle_dirs_to_read():
        try:
            found |= {os.path.join(tdir, name) for name in os.listdir(tdir)
                      if name.startswith(prefix)}
        except OSError:
            continue
    return found


def _read_issued_mark(path: str) -> tuple:
    """印 1 件を ``(sha, 発行元)`` で読む。読めない / 形が壊れていれば ``("", "")``。

    1 行目が sha、2 行目が発行元 (無ければ空 —— e-7527 以前の 1 行の印)。
    """
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except (OSError, UnicodeDecodeError):
        return "", ""
    sha = lines[0].strip() if lines else ""
    if not (sha and is_commit_sha_shaped(sha)):
        return "", ""
    return sha, (lines[1].strip() if len(lines) > 1 else "")


def _issued_mark_in(directory: str, pr_number: str, pr_repo: str,
                    review_type: str) -> Optional[dict]:
    """ある置き場の、この PR / 種別の印。無ければ ``None``。

    リポジトリ別の住所を先に見て、無ければ旧式 (リポジトリ無し) を見る
    —— この 2 段の探し方を書くのは **ここだけ** (読む・説明する・消すの全部が
    これを呼ぶ。以前は 4 か所に別々に書かれ、片付けだけが片方の段を落とした:
    PR #849 独立保守性)。返すのは ``{"path", "sha", "origin", "mtime"}``。
    """
    for repo in (pr_repo, ""):
        path = _issued_bundle_sha_path(pr_number, repo, review_type,
                                       directory=directory)
        sha, origin = _read_issued_mark(path)
        if not sha:
            continue
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            mtime = 0.0
        return {"path": path, "sha": sha, "origin": origin, "mtime": mtime}
    return None


def issued_bundle_candidates(pr_number: str, pr_repo: str = "",
                             review_type: str = "") -> dict:
    """``{置き場: 印}`` —— この PR / 種別について **発行元ごとに** 刻まれた印。"""
    found: dict = {}
    if not pr_number:
        return found
    for d in _issued_bundle_dirs_to_read():
        mark = _issued_mark_in(d, pr_number, pr_repo, review_type)
        if mark:
            found[d] = mark
    return found


def _own_issued_dirs() -> list:
    """**この作業フォルダが** 印を書く置き場 (発行元フォルダ)。

    e-7527 以前の旧い置き場 (cwd の triggers) は「他の置き場」として扱う。旧い印は
    必ず切り替え前に書かれたもので、切り替え後の印より古いので、自分の枠に数えても
    他の枠に数えても規則の結果が変わらない —— 区別を持つ意味が無い (反転で実測)。
    """
    return [_issued_bundle_issuer_dir()]


def _describe_issued_mark(mark: dict) -> str:
    """止まったときの候補 1 件を人が辿れる形で言う: sha・発行時刻・発行元のパス。"""
    when = (time.strftime("%Y-%m-%d %H:%M", time.localtime(mark["mtime"]))
            if mark.get("mtime") else "時刻不明")
    origin = mark.get("origin") or ""
    if not origin:
        return f"{mark['sha'][:12]}  発行 {when} / 発行元不明 (旧い形式の印)"
    # 作業記録の置き場 (<作業フォルダ>/.beacon/triggers) から作業フォルダを出す。
    # 実在は「参考」として添えるだけで、判定には使わない (triggers の有無は
    # 作業フォルダの生死を表さない: PR #849 切り出し後の独立 AX)。
    return f"{mark['sha'][:12]}  発行 {when} / {os.path.dirname(os.path.dirname(origin))}"


class IssuedBundleConflict(ValueError):
    """どの「judge に渡した差分」の印を使うかを、印から決められない。"""


def _settle_issued_sha(pr_number: str, pr_repo: str,
                       review_type: str) -> tuple:
    """``(sha, 使った印の path, 止まるときの候補)`` —— 印から sha を決める **唯一の場所**。

    **推し量らない** 3 つの規則 (PR #849 から切り出した続きの再設計):

    1. **自分の作業フォルダの印があれば、それを使う**。この作業フォルダで発行した
       bundle を judge が読んだ、が最も普通の形。ただし **他の作業フォルダに、自分の
       印より新しくて sha の違う印** があれば止まる (自分の印が古い発行の残りで、
       実際には別の作業フォルダの bundle を読んだ可能性を否定できない)
    2. 自分の印が無く、**他の作業フォルダの印が 1 種類の sha だけ** ならそれを使う。
       e-7527 の本来の経路 (worktree で発行 → 本体で done)。同じ sha の印が複数の
       作業フォルダに在るなら、使った (= 片付ける) のは最も新しい 1 件
    3. それ以外 (他の作業フォルダの印が 2 種類以上) は止まる

    以前の版は「もう効いていない印」を推し量って候補から外していた (その sha は
    done 記録済み / 作業フォルダが消えた)。推し量りは生きた印を外す・古い印を残す
    の両方向で外れ、独立レビューのたびに新しい穴が出た (3〜5 周目)。この版は
    推し量りを持たない。残る「出したきり done されなかった古い印」は、候補を
    発行元のパスと時刻つきで並べて **目に見える形で** 止まる。
    """
    cands = issued_bundle_candidates(pr_number, pr_repo, review_type)
    if not cands:
        return "", "", {}
    own_dirs = _own_issued_dirs()
    own = [cands[d] for d in own_dirs if d in cands]
    others = {d: m for d, m in cands.items() if d not in own_dirs}
    if own:
        mine = max(own, key=lambda m: m["mtime"])
        newer_elsewhere = {d: m for d, m in others.items()
                           if m["mtime"] > mine["mtime"] and m["sha"] != mine["sha"]}
        if newer_elsewhere:
            return "", "", {**{"(この作業フォルダ)": mine}, **newer_elsewhere}
        return mine["sha"], mine["path"], {}
    shas = {m["sha"] for m in others.values()}
    if len(shas) == 1:
        used = max(others.values(), key=lambda m: m["mtime"])
        return used["sha"], used["path"], {}
    return "", "", others


def consume_issued_bundle_mark(used_path: str) -> None:
    """``review done`` が **実際に使った印 1 件だけ** を片付ける。

    使っていない印は、同じ sha でも消さない —— 別の作業フォルダが同じ差分で
    judge を回している最中なら、その印を消すとそちらの done が拠り所を失う
    (PR #849 独立 AX 4 周目)。使った印を消さないと、別の作業フォルダの印を使った
    done の後にそれが残り、後の発行と「食い違い」になって止まる (切り出し後の
    独立 AX)。PR の解決 (merge / close) では全部片付く。
    """
    if not used_path:
        return
    try:
        os.remove(used_path)
    except OSError:
        return


def issued_bundle_sha(pr_number: str, pr_repo: str = "",
                      review_type: str = "") -> Optional[str]:
    """「judge に渡した差分」の sha。印が無ければ ``None``。

    決め方は ``_settle_issued_sha`` (自分の印を優先 / 他が 1 種類ならそれ)。
    **決められなければ例外** (``IssuedBundleConflict``) —— ``None`` を「印が無い」
    と「食い違い」の 2 つの意味に使うと、``None`` を見て gh に落ちる呼び出し元が
    食い違いを黙って gh に落とす (PR #849 独立保守性 3 周目)。
    ``review done`` の既定の解決 (``resolve_reviewed_sha_for_done``) は候補を
    並べて止まるために ``issued_bundle_candidates`` を直接使う。
    """
    sha, _used, conflict = _settle_issued_sha(pr_number, pr_repo, review_type)
    if conflict:
        raise IssuedBundleConflict(sorted({m["sha"] for m in conflict.values()}))
    return sha or None


# ---------------------------------------------------------------------------
# 作業フォルダ横断のレビュー実施台帳 (ms-166 e-6899)
#
# 問題: review-due トリガーは cwd ごとの ``.beacon/triggers/`` に発火し、
# ``beacon review done`` はそれを **自分の cwd のぶんだけ** 消す。fork した
# 作業フォルダ (worktree) で正しくレビューを実施しても、親の
# ``.beacon/triggers/`` にはトリガーが残るので、親からは「未レビュー」に見えて
# 記帳 (approve / merge) が止まる。
#
# 2026-10-08 の実例 (PR #787): レビューは fork で 3 巡 18 件実施され、採否は
# すべてクラウドの判断記録に入り、CI の review-gate も pass していた。それでも
# 親で ``beacon pr merge`` が止まり、目印は
# ``.worktrees/ms-166-fork-d112f1/.beacon/triggers/`` にだけ在った。
#
# 回復手段は 2 つあったが、どちらも筋が悪い:
#   (1) 親で ``review done`` を再実行 → 同一レビューの判断記録が重複して増える
#   (2) ``BEACON_PR_REVIEW_OVERRIDE=1`` → 「レビューを飛ばした」痕跡が残るが、
#       実際には飛ばしていないので記録が嘘になる
#
# 直し方の選択: **トリガーの発火場所は動かさない**。発火を共有ディレクトリへ移す
# と、発火側と読み取り側が別モジュールに在るため片方だけ移って namespace が割れる
# (この repo で過去に踏んだ罠)。代わりに「実施した」という事実だけを横断台帳に
# 足し、関門がそれを差し引く。足すだけなので既存のトリガーファイルを孤児にしない。
# ---------------------------------------------------------------------------

#: 横断台帳のディレクトリ名。git の共有ディレクトリ直下に置く。
#:
#: **1 事実 1 ファイル**にしている。初版は 1 つの JSON 辞書を読み込み → 自分のぶんを
#: 足す → 全体を書き戻す形だったが、独立レビュー (AX high) が lost update を実測した:
#: ほぼ同時に 2 回呼ぶと、後から書いた側が古いスナップショットで上書きし、先の記録が
#: 跡形もなく消えた。しかもエラーは一切出ない。
#:
#: この機能の想定ユースケースは **複数の fork worktree が同じ .git を共有しながら
#: 並行に書くこと** そのものなので、まさにその条件下で「fork のレビューが親に伝わらない」
#: という直したはずの不具合が間欠的に自己再発する形だった。
#:
#: ファイルを分ければ read-modify-write が消え、lost update が構造的に起こりえない。
#: 既存の `<type>-review-due-<pr>.json` が同じ作法なので、形も揃う。
#:
#: **「このPRのレビューは済んだか」を表す住所は、これで 3 つになった** (独立レビュー
#: 保守性 low の指摘)。全体像は次の通りで、スコープと用途が別なので統合していない:
#:
#:   1. cwd ごとの ``<type>-review-due-<pr>.json`` の有無 —— 発火と、その cwd での解消
#:   2. この横断台帳 —— 別の作業フォルダで実施した事実 (関門が差し引く)
#:   3. cwd ごとの ``.reviewed-pr-<pr>`` マーカー (``_pr_open_reviewed_marker_path``)
#:      —— **関門では使わない**。tick anchor が review-due を再発火させないための
#:      抑止印 (``cmd_trigger`` が読む)。
#:
#: 3 を fork-aware にするかは別の判断になる。いまは再発火抑止にしか使われないので
#: 作業フォルダごとに割れていても実害が無い。統合するなら「関門の真値」と
#: 「再発火の抑止」という別概念を 1 つにして良いかを先に決めること。
_REVIEW_DONE_DIR = "beacon-review-done"

#: 台帳が「共有されている」か「この cwd 限り」かを呼び出し側に返す値。
#:
#: 初版は書き込みの成否だけを True/False で返し、**共有置き場が取れたかを見ていな
#: かった**。その結果、非 git プロジェクト (営業職種など正規サポート対象) で
#: 「作業フォルダ横断で記録したので fork / 親のどちらからでも実施済みとして見えます」
#: という、原理的に真になりえない名乗りが毎回出ていた (独立レビュー AX high が実測)。
#: さらに警告と、それと反対の確信表明が **同一コマンド実行内で両立** していた。
RECORDED_SHARED = "shared"
RECORDED_CWD_ONLY = "cwd-only"
RECORDED_FAILED = "failed"

#: target 側のレビュー実施記録が **何をするか** を述べる唯一の文 (ms-119 e-7439 /
#: 独立 AX レビュー misleading)。
#:
#: `review done` は同じ主張を **2 つの面** で述べる —— 実行時の print と
#: `beacon review done --help` (= `_help_registry`)。e-7439 で print と docstring
#: だけを「助言としての記録」に直したところ、help 側が「approve/merge (または完了)
#: の関門を解消する」という旧い主張のまま残り、**同じコマンドの 2 面が矛盾する新しい
#: 状態**を作った (独立 AX レビューが実測。--pr では真だが --target では偽)。
#:
#: 文字列で一致を測る検査を足すのではなく、**文を 1 つにして両面から参照する**
#: (原則2 = 単一の真実源)。こうすると片面だけ直す形が物理的に作れない。
TARGET_REVIEW_RECORD_EFFECT = (
    "--target 側は **助言としての記録** で、消えるのは促し (review-due) だけ "
    "—— 完了 / 承認はこの記録を読まない (完了を止める関門は目的達成レビューの"
    "人間承認だけ)"
)


def _worktree_shared_dir() -> Optional[str]:
    """1 つのリポジトリの全 worktree で同じになるディレクトリを返す。無ければ None。

    ``git rev-parse --git-common-dir`` は linked worktree の中からでも
    **主リポジトリの ``.git``** を答える。これが「全 worktree で同じ」という
    必要な性質そのもの。``beacon-find-root`` は使えない —— worktree は自分の
    ``.beacon/`` を持つので find-root は worktree 自身を返し、状態がまた割れる。

    git に worktree の素性を尋ねる箇所は本番コードに複数在り、ここはその 1 つ。
    集合は ``scripts/check-worktree-probe-census.py`` が構文木から抽出して台帳と
    集合比較するので、この段落が黙って腐ることはない (増減すると CI が落ちる)。
    ``beacon_cli/hooks/context_monitor.py::_worktree_shared_base`` が同じ問いを
    立てているが、あちらは **hook が ``lib/`` 無しで import できる必要がある**
    ため helper を共有できない (あちらの docstring がその理由を述べている)。
    こちらは ``lib/`` の中なので、``lib/`` 内の呼び出し元はこれを共有する。

    git が無い / repo 外 / 呼び出し失敗のときは None を返す。**落ちたことを黙らせ
    ない** —— 間欠的に落ちると「fork のレビューが親に伝わる回と伝わらない回がある」
    という、分裂していた従来より診断しにくい状態になる。repo 外 (= 想定内) は
    静かに落ちる。
    """
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--git-common-dir"],
            capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        # ms-119 e-7527 (PR #849 独立 AX + 保守性レビュー 2 体一致): この関数の
        # 利用者は実施台帳と「judge に渡した差分の印」の 2 つになった。台帳だけを
        # 名指すと、印の置き場が解決できなかったときに原因を辿れない。
        print(f"Warning: レビューの共有置き場 (実施台帳 / judge に渡した差分の印) を"
              f"解決できませんでした (git rev-parse 失敗: {type(exc).__name__})。"
              f"この cwd 限りの置き場に落ちます — fork で実施したレビューは親に"
              f"伝わりません。別の作業フォルダで review done を打つと、judge に"
              f"渡した差分ではなく「いまの PR head」が記録されます。",
              file=sys.stderr)
        return None
    if out.returncode != 0:
        return None          # git repo の外 (= 想定内、静かに落ちる)
    path = (out.stdout or "").strip()
    if not path:
        return None
    return os.path.abspath(path)


def _review_done_dir() -> Tuple[str, bool]:
    """``(台帳ディレクトリ, 共有されているか)`` を返す。

    共有置き場が取れなければ cwd の triggers 配下に落ちる。**落ちたかどうかを
    呼び出し側に返す** のが肝で、返さないと「横断で記録した」と嘘を名乗ることに
    なる (独立レビュー AX high)。
    """
    shared = _worktree_shared_dir()
    if shared:
        return os.path.join(shared, _REVIEW_DONE_DIR), True
    return os.path.join(_get_triggers_dir(), _REVIEW_DONE_DIR), False


#: 台帳の鍵が指すものの種別。``pr`` = PR 番号 / ``target`` = ms-XX / op-X。
#:
#: ms-166 e-6918: 初版は PR 番号だけを鍵にしていたので、PR を作らない作業
#: (target の完了節目) のレビューを横断台帳に載せられず、fork で打った実施が親から
#: 見えなかった。種別を 1 つ足すだけで両方を同じ機構に載せられる (鍵の形を
#: ``<種別>-<ref>-<レビュー種別>.json`` に一般化する)。``pr-`` 始まりの既存ファイルは
#: そのままの形なので、移行で読めなくならない。
REF_KIND_PR = "pr"
REF_KIND_TARGET = "target"


def _review_done_marker_name(review_type: str, ref: str,
                             ref_kind: str = REF_KIND_PR) -> str:
    return f"{ref_kind}-{ref}-{review_type}.json"


def _read_review_done_ledger() -> dict:
    """``{(ref_kind, ref): [review_type, ...]}`` を返す。無ければ空 dict。

    **鍵に種別を含める** (ms-166 e-6918、独立保守性レビュー medium)。平らな
    ``{ref: [...]}`` にすると PR 番号と target id が同じ文字列空間を共有し、
    その安全性は「PR 番号は数字のみ / target id は必ず接頭辞付き
    (``core.next_suffixed_id``)」という **この file からは見えない遠方の規約** に
    だけ依存する。将来 bare な数字 id を持つ target-class が足されたり、手で
    ``--target 9`` を通した実験が混ざると、PR#9 の実施記録が target "9" の記録と
    畳み込まれ、関門が黙って外れる余地ができる。種別を鍵に入れればその余地が
    構造的に消える。

    ディレクトリを走査するだけで、1 つの大きなファイルを読まない (lost update の
    原因だった read-modify-write が無い)。壊れた / 読めないファイルは **その 1 件
    だけ** 無視する —— 1 件の破損で台帳全体が空に見えると、実施済みのレビューが
    まとめて未実施に戻る。
    """
    directory, _shared = _review_done_dir()
    out: dict = {}
    try:
        names = os.listdir(directory)
    except OSError:
        return {}
    for name in names:
        if not name.endswith(".json"):
            continue
        if not any(name.startswith(f"{k}-")
                   for k in (REF_KIND_PR, REF_KIND_TARGET)):
            continue
        try:
            with open(os.path.join(directory, name), encoding="utf-8") as f:
                rec = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(rec, dict):
            continue
        # ms-166 e-6918: 鍵は ``ref`` (PR 番号 / target id)。旧形式は ``pr`` だけを
        # 持つので後退経路として読む (既存の記録を孤児にしない)。
        # ms-166 e-6918: 鍵は ``ref`` (PR 番号 / target id)。旧形式は ``pr`` だけを
        # 持つので後退経路として読む (既存の記録を孤児にしない)。種別も旧形式には
        # 無いので、その場合は PR として扱う (旧形式は PR 専用だった)。
        ref = str(rec.get("ref") or rec.get("pr") or "").strip()
        kind = str(rec.get("ref_kind") or REF_KIND_PR).strip() or REF_KIND_PR
        rtype = str(rec.get("review_type") or "").strip()
        if not ref or not rtype:
            continue
        types = out.setdefault((kind, ref), [])
        if rtype not in types:
            types.append(rtype)
    return out


def review_done_provenance(pr_number: str,
                           ref_kind: str = REF_KIND_PR) -> list:
    """この PR について台帳が持つ出自の記録を返す (誰が・いつ・どこで記録したか)。

    台帳は **ローカルのファイルなので、手で書けば偽装できる**。これは旧機構
    (cwd ごとの trigger ファイルを消す) でも同じだったが、横断台帳は「全 worktree に
    効く」ことを目的にしているので、1 回の偽装の影響範囲が広い (独立レビュー AX
    high の指摘)。ファイルの編集そのものを防ぐことはできない —— できるのは
    **偽装を見えるようにし、誰の記録で関門を外したのかを言えるようにする** こと。

    だから各記録は出自を持ち、関門はそれを開示する。出自が空 / 不明な記録で
    approve / merge が通ったら、それは記録として残り、後から辿れる。
    """
    directory, _shared = _review_done_dir()
    pr_number = str(pr_number or "").strip()
    found = []
    try:
        names = sorted(os.listdir(directory))
    except OSError:
        return []
    prefix = f"{ref_kind}-{pr_number}-"
    for name in names:
        if not name.endswith(".json") or not name.startswith(prefix):
            continue
        try:
            with open(os.path.join(directory, name), encoding="utf-8") as f:
                rec = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(rec, dict):
            found.append(rec)
    return found


def record_review_done_across_worktrees(review_type: str, pr_number: str,
                                        pr_repo: str = "",
                                        ref_kind: str = REF_KIND_PR,
                                        reviewed_sha: str = "") -> str:
    """「この PR のこのレビューを実施した」を横断台帳に記録する。

    ``pr_repo`` (ms-166 e-6971): **どのリポジトリの** その番号か。関門を外す記録が
    どの差分に対する実施なのかを辿れるようにするために持つ。この docstring の
    末尾が元々「同じ PR 番号を再利用する別リポジトリで誤って『実施済み』と読まれる
    余地が残る」と自分で書いていた穴がこれで閉じる (番号だけでは閉じられない)。
    空文字は「不明」—— 推測で埋めない。

    Returns:
        ``RECORDED_SHARED`` (全 worktree に効く置き場に書けた) /
        ``RECORDED_CWD_ONLY`` (共有置き場が取れず、この cwd 限りに書いた) /
        ``RECORDED_FAILED`` (入力が空、または書けなかった)。

        **真偽値ではなく 3 値を返す**。初版は書き込みの成否だけを返し、共有置き場が
        取れたかを見ていなかったため、呼び出し側が「横断で記録した」と嘘を名乗った
        (独立レビュー AX high)。

    冪等: 同じ (PR, 種別) を 2 回記録しても増えない (同じファイル名を上書きする)。
    これが「重複した判断記録を作らずに済む」の土台 —— 親で ``review done`` を
    打ち直す必要が無くなるので、同一レビューに対する判断記録が二重に残らない。

    **この台帳は「いまの充足状態」だけを答える。経緯は持たない** (ms-119 e-6859)。
    上書きなので、同じ種別を次の sha で記録した瞬間に前の ``reviewed_sha`` は
    消える。それはこの面の役割としては正しい (関門が問うのは「いまの head を
    見たか」であって履歴ではない) が、**履歴はどこかに要る** —— 「AX は本当に
    この PR の最終コミットを見たのか / 以前は別の sha を見ていたのか」を後から
    辿れないと、この課題の核心価値が自己矮小化する (独立 AX レビューの指摘)。
    そこで役割を分けてある:

    * **この台帳** = いまの充足状態 (上書き、冪等)
    * **decision arm** = 経緯 (追記のみ)。``_record_review_adjudication_decision``
      が evidence に ``sha:<reviewed_sha>`` を載せるので、実施のたびに 1 行残る。
    """
    review_type = str(review_type or "").strip()
    pr_number = str(pr_number or "").strip()
    if not review_type or not pr_number:
        return RECORDED_FAILED
    directory, shared = _review_done_dir()
    path = os.path.join(
        directory, _review_done_marker_name(review_type, pr_number, ref_kind))
    record = {
        # ms-166 e-6918: ``ref`` / ``ref_kind`` が正。``pr`` は旧形式の読み手
        # (この変更より前に書かれた記録を読むコード) のために残す。
        "ref": pr_number,
        "ref_kind": ref_kind,
        "pr": pr_number if ref_kind == REF_KIND_PR else "",
        # ms-166 e-6971 (独立 AX レビュー low): フィールド名は層をまたいで **1 つ**。
        # PR エントリの `meta.pr_repo` / トリガー payload の `pr_repo` と同じ綴りに
        # する (ここだけ bare な `repo` にしていたので、ある層で覚えた名前を別の層へ
        # 持っていくと黙って見つからない = 原則1 の `-m` / `--ms` と同じ形だった)。
        # 判断記録の evidence タグだけは `repo:<owner/name>` のまま —— あちらは
        # `pr:` / `review:` と並ぶ **タグの語彙** で、フィールド名の名前空間ではない。
        "pr_repo": str(pr_repo or "").strip(),
        # ms-119 e-6859: **どの差分に対する実施か**。これが無いと「実施した」は
        # PR 単位の事実にしかならず、実施後に積んだコミットを「未レビュー」と
        # 表現できない (= 関門が judge の見ていない差分に対して緑になる)。
        # 空文字 = 不明。推測で埋めない (関門は不明を信用しない側に倒す)。
        "reviewed_sha": str(reviewed_sha or "").strip(),
        # **この記録が差分を pin できたか**。旧形式 (この欄が無い記録) への寛容と
        # 「今回 pin できなかった」を区別するために要る —— 同じ扱いにすると、旧記録の
        # ための寛容が恒久的な抜け道に変わる (offline で打つたびに sha 無しの記録が
        # 増え、以後の全差分を覆う)。3 値の意味は
        # review_spine.derive_pr_review_obligations の docstring が所管。
        "sha_pinned": bool(str(reviewed_sha or "").strip()),
        "review_type": review_type,
        "recorded_at": _now_iso_for_review_ledger(),
        "recorded_by": _actor_for_review_ledger(),
        "recorded_in_cwd": os.getcwd(),
        "shared": shared,
    }
    try:
        os.makedirs(directory, exist_ok=True)
        # 1 ファイル 1 事実なので read-modify-write が無く、並行書き込みで
        # 他の記録を失わない。tmp → rename で、読み手が途中の内容を見ない。
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(record, f, ensure_ascii=False, indent=1, sort_keys=True)
        os.replace(tmp, path)
    except OSError as exc:
        print(f"Warning: レビュー実施を台帳に記録できませんでした ({exc})。"
              f"この cwd では review-due を解消しましたが、他の作業フォルダからは "
              f"未実施に見えます。", file=sys.stderr)
        return RECORDED_FAILED
    return RECORDED_SHARED if shared else RECORDED_CWD_ONLY


# ---------------------------------------------------------------------------
# 「このレビューはまだ要るか」の **導出** (ms-119 e-6859)
#
# 以前この問いは「レビュー未実施トリガーのファイルが在るか」で答えていた
# (= `_pr_open_review_nudge_pending_types`)。義務は PR-open で 1 回書かれ、
# `beacon review done` が消す —— つまり「要る / 要らない」を **削除と復活の状態
# 遷移** で表しており、新しいコミットを積んでも復活させる経路が無かった。
# 実測 (PR #785 / #834 / #835 / #836): judge が一度も見ていない差分に対して
# `beacon-review-gate` が緑になった。
#
# ここからは関門は **導出** を読む:
#     owed = registry の pr-open 必須種別
#          − 「いまの head sha に対する実施記録」
#          − 「理由付きの免除 (review-skips.jsonl)」
# head sha を確かめられなければ **関門は閉じたままにする** (「現在の差分に対して
# 実施済み」と言えないため)。2026-11-05 に user が決めた方針。
#
# `_pr_open_review_nudge_pending_types` は残すが、**関門ではなくナッジ (表示) の面**。
# 2 つの面が別物であることを名前と docstring で言い切る (同じ問いに 2 つの答えが
# 在る状態を黙って残さない)。
# ---------------------------------------------------------------------------


def _review_skips_log_path() -> str:
    """人間が意図して省いたレビューの append-only 監査ログ (ms-119 e-4124)。

    ``.beacon/`` に置く (triggers/ ではない) —— 免除の判断は恒久的な統治記録で、
    トリガーは一時的な「まだ要る」の印なので寿命が違う。

    ms-119 e-6859 でここに降りてきた: 書き手 (``cmd_review_skip``) と
    読み手 (``pr_review_obligations`` の免除の差し引き) の両方がこの 1 箇所を
    参照する (住所を 2 箇所に手書きすると、免除したのに関門が開かない / その逆が
    起きる)。
    """
    return os.path.join(os.path.dirname(get_project_file()), "review-skips.jsonl")


def read_pr_review_skips(pr_number: str, pr_repo: str = "") -> list:
    """この PR について記録されている **理由付きの免除** を返す (ms-119 e-6859)。

    各要素は ``{"review_type", "skipped_at_sha", "signal", "reason", "actor", "at"}``。
    ``review-skips.jsonl`` は append-only なので同じ種別が複数回出うる —— 最後の
    1 件を採る (最新の判断が有効)。

    **読む綴りは書き手に合わせる**。この監査ログの形は
    ``review_spine.build_review_skip_record`` が決めており、PR の同定は
    ``ref_kind == "pr"`` + ``ref`` (番号) + ``repo`` (owner/name)。台帳側の
    ``pr_repo`` とは綴りが違うが、**書き手を直すと既存の監査記録が孤児になる**
    ので、読み手が書き手に合わせる (ms-119 e-6859)。

    **リポジトリで絞る**: 記録に ``repo`` が在ってこの PR と違えば数えない。
    リポジトリを持たない旧式の記録は従来どおり数える
    (``LEGACY_REVIEW_DUE_TOLERANCE`` と同じ判断 —— 黙って厳しくして、実際に出した
    免除を無かったことにしない)。
    """
    pr_number = str(pr_number or "").strip()
    if not pr_number:
        return []
    pr_repo = str(pr_repo or "").strip()
    latest: dict = {}
    try:
        with open(_review_skips_log_path(), encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    # 1 行の破損で免除の履歴全体を落とさない (= 出した免除が
                    # 黙って消えると、関門が「理由の分からない赤」になる)。
                    continue
                if not isinstance(rec, dict):
                    continue
                if str(rec.get("ref_kind") or "pr").strip() != "pr":
                    continue
                if str(rec.get("ref") or "").strip() != pr_number:
                    continue
                rec_repo = str(rec.get("repo") or "").strip()
                if pr_repo and rec_repo and rec_repo != pr_repo:
                    continue
                rtype = str(rec.get("review_type") or "").strip()
                if not rtype:
                    continue
                latest[rtype] = {
                    "review_type": rtype,
                    "skipped_at_sha": str(rec.get("skipped_at_sha") or "").strip(),
                    "signal": str((rec.get("gate") or {}).get("signal") or ""),
                    "reason": str(rec.get("reason") or ""),
                    "actor": str(rec.get("actor") or ""),
                    "at": str(rec.get("at") or rec.get("recorded_at") or ""),
                }
    except OSError:
        return []
    return [latest[k] for k in sorted(latest)]


#: git の commit sha として受け付ける形 (ms-119 e-6859、独立 AX レビュー)。
#:
#: 16 進のみ、短縮 sha の下限 (git の既定は 7) から full の 40 桁まで。sha256 への
#: 移行も視野に 64 桁まで許す (git は既に sha256 リポジトリを扱える)。
#:
#: **なぜ形を検査するか**: ``--reviewed-sha`` は任意の文字列を受け取れたので、
#: judge の実測で ``--reviewed-sha "not-a-real-sha!!"`` が通り、即座に
#: 「この sha に対する実施として記録しました」と **成功を名乗った**。桁を欠損して
#: 貼り間違えても同じで、読み手は正しく記録できたと信じて作業を終える。
#: 次に head を解決できれば stale に戻るので実害は限定的だが、**その場の成功文言が
#: 誤った確信を生む** のが欠陥 (AX の「確かめられない」型)。
_SHA_SHAPE = re.compile(r"\A[0-9a-fA-F]{7,64}\Z")


def is_commit_sha_shaped(value: str) -> bool:
    """``value`` が git の commit sha (短縮含む) の形をしているか。

    形だけを見る —— **その sha が実在するかは見ない** (実在検査は git / GitHub に
    問い合わせる別の話で、offline では答えられない)。名乗りを実装に合わせるため、
    この関数は「形」としか言わない。
    """
    return bool(_SHA_SHAPE.match(str(value or "").strip()))


def resolve_full_commit_sha(value: str) -> Tuple[str, str]:
    """短縮 sha を **完全な sha に伸ばす** (ms-119 e-6859)。``(sha, error)`` を返す。

    **なぜ要るか (ドッグフーディングで踏んだ、2026-11-06)**: ``--reviewed-sha`` は
    形 (16 進 7〜64 桁) しか見ていなかったので、人が普通にコピーする短縮 sha
    (``3a19535d``) がそのまま台帳に入った。ところが関門は head と **完全一致** で
    比べるので、``3a19535d != 3a19535ddcb5...`` となり **永久に一致しない**。
    つまり正直に記録した人が黙って損をする (記録は残るが関門は一生開かない)。
    実測: ``review done --reviewed-sha 3a19535d`` の直後に
    ``↺ ax: 実施は 3a19535d に対するもので、いまの head (3a19535ddcb5) では
    ありません`` と出た。

    長さを揃える方法は 2 つあった。**前方一致で比べる** 案は採らない —— 比較の側を
    緩めると、曖昧な前置と偶然の一致を区別できなくなり、このリポジトリが繰り返し
    踏んでいる「緩い一致で偽の緑」になる。代わりに **入口で伸ばす**: git に解決させ、
    解決できない値は受け取らない。比較は完全一致のまま 1 つに保てる。

    git が無い / リポジトリ外 / その sha がローカルに無い場合は error を返す
    (= 受け取らない)。推測で伸ばさない。
    """
    value = str(value or "").strip()
    if not value:
        return "", "値が空です"
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--verify", "--end-of-options",
             f"{value}^{{commit}}"],
            capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError) as exc:
        return "", f"git rev-parse を呼べませんでした ({type(exc).__name__})"
    if out.returncode != 0:
        detail = (out.stderr or "").strip().splitlines()
        return "", (f"git がこの sha を解決できません"
                    f"{': ' + detail[-1] if detail else ''}")
    full = (out.stdout or "").strip()
    if not is_commit_sha_shaped(full):
        return "", f"git の応答が sha の形ではありません ({full!r})"
    return full, ""


def resolve_pr_head(pr_number: str, pr_repo: str = "") -> Tuple[str, str, str]:
    """GitHub に「この PR のいまの head sha と状態」を聞く (ms-119 e-6859)。

    Returns:
        ``(head_sha, state, error)``。``head_sha`` / ``state`` は取れなければ
        空文字で、``error`` に **なぜ取れなかったか** が 1 行入る。

    **成否を返り値で言う** のが要点。黙って空を返すと、呼び出し側は「head が
    いまの差分と一致している」と「head を確かめられなかった」を区別できず、
    後者を前者として扱ってしまう (= この課題が直している偽の緑と同じ形)。
    """
    pr_number = str(pr_number or "").strip()
    if not pr_number:
        return "", "", "PR 番号が空です"
    try:
        import gh_port
    except ImportError as exc:        # pragma: no cover - lib は同梱される
        return "", "", f"gh_port を import できません ({exc})"
    # 試験中に **生きた GitHub を叩かない**。関門がこの問いを毎回立てるように
    # なったので、素通しだと 試験全体が非 hermetic になる (実測: `--repo o/r` の
    # 架空リポジトリで本物の GraphQL エラーが返り、試験が外部状態に依存した)。
    #
    # **本番の判定を試験用に曲げるのではなく、「確かめられなかった」を返す**。
    # 方針どおり関門は閉じたままになるので、偽の緑は作らない。関門を開ける試験は
    # ``gh_port.set_adapter`` で宣言した port の面を差し替える (tests の e-4320
    # 規則で canonical とされている stub 位置)。差し替え済みなら下へ進むので、
    # この guard が意図した stub を無効化することはない。
    if (isinstance(gh_port.get_adapter(), gh_port.SubprocessGhAdapter)
            and (os.environ.get("PYTEST_CURRENT_TEST")
                 or os.environ.get("BEACON_TEST_MODE"))):
        return "", "", ("試験中は生きた GitHub を叩きません "
                        "(gh_port.set_adapter で差し替えてください)")
    try:
        info = gh_port.pr_head(pr_number, str(pr_repo or "").strip())
    except Exception as exc:
        return "", "", f"{type(exc).__name__}: {str(exc).strip()[:200]}"
    if not isinstance(info, dict):
        return "", "", "gh の応答が dict ではありません"
    sha = str(info.get("headRefOid") or "").strip()
    state = str(info.get("state") or "").strip().upper()
    if not sha:
        return "", state, "gh の応答に headRefOid がありません"
    return sha, state, ""


def pr_review_obligations(pr_number: str, pr_repo: str = "", *,
                          head_sha: Optional[str] = None) -> dict:
    """PR の独立レビュー義務を **導出して** 返す (ms-119 e-6859)。関門が読む面。

    組み立てだけを担い、規則そのものは純粋関数
    ``review_spine.derive_pr_review_obligations`` が持つ (規則を 2 箇所に書くと、
    関門と CI の required check が別のことを言い始める)。

    Args:
        pr_number / pr_repo: 対象 PR。
        head_sha: 既に head を解決済みなら渡す (GitHub に 2 回聞かない)。
            ``None`` ならここで ``resolve_pr_head`` を使って聞く。

    Returns:
        ``review_spine.derive_pr_review_obligations`` の dict に次を足したもの:
            ``head_error`` — head を確かめられなかった理由 (確かめられたら空)。
            ``pr_state`` — ``"OPEN"`` / ``"MERGED"`` / ``"CLOSED"`` / ``""`` (不明)。
            ``resolved`` — **判定が成立したか**。head が不明なら False で、
                呼び出し側は関門を閉じたままにする。
            ``provenance`` — 差し引きに使った実施記録 (誰が・いつ・どこで・どの
                sha に対して)。関門はこれを開示する —— 台帳はローカルのファイルで
                手で書けるので、防げるのは「黙って外れること」だけ。
            ``passed`` — **関門を通るか**。呼び出し側はこれを読むだけにする
                (``owed`` / ``resolved`` / ``pr_state`` から自分で再計算しない ——
                新しい呼び出し元が判定の一部を写し忘れる経路を構造的に閉じる)。
        純粋側の ``owed`` / ``satisfied`` / ``legacy_no_sha`` / ``unpinned`` /
        ``stale`` / ``skipped`` はそのまま通る (意味は
        ``review_spine.derive_pr_review_obligations`` が所管)。
    """
    import review_spine
    pr_number = str(pr_number or "").strip()
    pr_repo = str(pr_repo or "").strip()

    head_error = ""
    pr_state = ""
    if head_sha is None:
        head_sha, pr_state, head_error = resolve_pr_head(pr_number, pr_repo)
    else:
        head_sha = str(head_sha or "").strip()
        if not head_sha:
            head_error = "呼び出し側が head sha を解決できていません"

    # 台帳の記録を (種別, reviewed_sha) として読む。**リポジトリで絞る** のは
    # 既存の関門と同じ規則 (別リポジトリの同番号の PR が関門を外さないため)。
    provenance = []
    for rec in review_done_provenance(pr_number, REF_KIND_PR):
        if not isinstance(rec, dict):
            continue
        rec_repo = str(rec.get("pr_repo") or "").strip()
        if pr_repo and rec_repo and rec_repo != pr_repo:
            continue
        provenance.append(rec)

    # ``sha_pinned`` は **3 値のまま** 渡す (True / False / None=旧形式)。
    # `.get("sha_pinned", None)` が旧形式で None になるのがそのまま意味になる。
    performed = [{"review_type": str(r.get("review_type") or "").strip(),
                  "reviewed_sha": str(r.get("reviewed_sha") or "").strip(),
                  "sha_pinned": r.get("sha_pinned", None)}
                 for r in provenance]

    out = review_spine.derive_pr_review_obligations(
        required=review_spine.required_pr_open_review_types(),
        performed=performed,
        skipped=read_pr_review_skips(pr_number, pr_repo),
        head_sha=head_sha,
    )
    out["head_error"] = head_error
    out["pr_state"] = pr_state
    out["resolved"] = bool(head_sha) and not head_error
    out["provenance"] = provenance
    out["pr_number"] = pr_number
    out["pr_repo"] = pr_repo
    # **関門を通るか / 通らないかの判定は、ここが唯一の場所** (ms-119 e-6859、
    # 独立 AX レビュー 2 周目 high)。
    #
    # 初版は呼び出し側がそれぞれ ``owed`` / ``resolved`` / ``pr_state`` を見て
    # **自分で再計算** していた。その結果、新しく足した読み取り専用の
    # ``beacon review status`` が本物の関門 (``_review_gate_check``) と 2 点で
    # 食い違った (judge が実機で両方再現):
    #
    # * ``--json`` を付けると ``owed`` 非空でも exit 0 (判定より前に return して
    #   いた)。README には「Exits 2 while anything is owed」と自分で書いてあった
    #   のに、テキストモードにしか実装されていなかった。**同じ問いに、出力形式
    #   だけで違う答えが返る。**
    # * merge / close 済み PR の早期 return が関門側にしか無く、``review status``
    #   はマージ済み PR に「未実施、approve/merge は止まります」と言った。
    #
    # どちらも「共有の口を変えたのに、新しい呼び出し元が判定の一部を受け取って
    # いない」型 —— この課題が主題にしている「2 つの口が同じ問いに違う答えを
    # 返す」欠陥を、この課題が新設したコマンド自身の中で作っていた。
    #
    # だから **判定を呼び出し側に再計算させない**。呼び出し側は ``passed`` を
    # 読むだけにする (文面の選び分けには ``resolved`` / ``owed`` を使ってよいが、
    # 通す / 止めるの決定はここ 1 箇所)。
    out["passed"] = _review_gate_passed(out)
    # 表示 / 機械読みの両方が **これ** を見る (``owed`` は導出の内訳)。
    out["blocking"] = review_blocking_types(out)
    return out


#: 「人間が免除を決めた」と言える signal。これ以外 (AI のセッション・裏付けの無い申告) の免除では、
#: GitHub の必須チェックを緑にしない
HUMAN_WAIVER_SIGNALS = ("human-session", "user-override")


def _review_skip_gate_record() -> dict:
    """Capture HOW a review skip passed the human-intent guard (ms-119 e-4124).

    Mirrors _approval_gate_record (e-4006): the skip is meant to be a human's
    deliberate waiver, but the env signal is a self-report — so record which
    signal opened it (explicit user override vs human session) rather than
    trusting it. An AI-recorded skip then leaves a grep-able footprint (an
    ``ai-session-unguarded`` signal) instead of looking identical to a human's.
    This is a DIFFERENT env var from the AI-ban / merge-override flags on
    purpose: skipping a review is a distinct act from forcing a merge past one
    that is still owed (BEACON_PR_REVIEW_OVERRIDE)."""
    override = os.environ.get("BEACON_REVIEW_SKIP_USER_OVERRIDE", "") == "1"
    _prov = None
    if override:
        signal = "user-override"
    elif _session_kind_is_human():
        # ms-119 e-7442: 申告だけなら human-session-unverified (人間の承認と
        # 同形で残さない)。signal と材料は同じ測定から取る。
        _prov = human_claim_provenance()
        signal = _prov["signal"]
    else:
        signal = "ai-session-unguarded"
    return {
        "signal": signal,
        "session_kind": (os.environ.get("BEACON_SESSION_KIND", "") or "").strip() or "unset",
        # ms-119 e-7442: 申告以外の材料 (signal と同じ測定)。
        **({k: v for k, v in _prov.items() if k != "signal"} if _prov else {}),
    }


def review_gate_mark_refusal(obligations: dict) -> str:
    """GitHub に「関門を通った」の印を **付けてはいけない理由** (付けてよければ "")。

    ``pr_review_obligations`` の結果を受ける。印を付ける経路 (review done / review skip / pr merge /
    Actions への合図) は、すべてここで決める (e-7606)。手元の関門より厳しく、免除については
    「人間が決めた」と「いまの版を見て決めた」の両方を求める。GitHub の印は、その 2 つを裏付ける
    最後の 1 枚で、人の目に「人間の理由付き免除」と見えるため。
    """
    owed = review_blocking_types(obligations)
    if owed:
        return f"{', '.join(owed)} のレビューが、この版に対して済んでいません"
    head = str(obligations.get("head_sha") or "")
    if not head:
        return "どの版に付けるかを確かめられません"
    waived = {s.get("review") for s in obligations.get("skipped") or []}
    records = {r["review_type"]: r for r in read_pr_review_skips(
        obligations.get("pr_number", ""), obligations.get("pr_repo", ""))} if waived else {}
    for review_type in sorted(waived):
        record = records.get(review_type) or {}
        if record.get("signal") not in HUMAN_WAIVER_SIGNALS:
            return f"{review_type} の免除に、人間が決めたという合図がありません"
        if record.get("skipped_at_sha") != head:
            return (f"{review_type} の免除は別の版 ({(record.get('skipped_at_sha') or '不明')[:12]}) に"
                    f"対するもので、いまの版 ({head[:12]}) はだれも見ていません")
    return ""


#: 印を付け終わるまでの上限 (秒)。スクリプトが Actions を待つ時間より長く、CLI の上限より短くする
REVIEW_GATE_MARK_TIMEOUT = 150

#: GitHub の必須チェックの名前と、その印を付けるスクリプト (ms-119 e-4073)
REVIEW_GATE_CONTEXT = "beacon-review-gate"
#: 人間がレビューを省くと決めたときの打ち方。止まったときの案内に使う
REVIEW_SKIP_AND_MERGE = ("BEACON_PR_MERGE_USER_OVERRIDE=1 BEACON_REVIEW_SKIP_USER_OVERRIDE=1 "
                         "beacon pr merge <entry-id> --skip-reviews \"理由\"")
REVIEW_GATE_SCRIPT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "scripts", "review-gate-ci.py")


def post_review_gate_mark(pr_number: str, pr_repo: str, sha: str, description: str) -> str:
    """関門の印を ``sha`` に success で付ける。付いたら ""、だめなら理由を返す。

    付けてよいかは、呼び手が ``review_gate_mark_refusal`` で確かめてから呼ぶ。
    直に付けられない環境では、スクリプトが GitHub Actions に頼んで付くまで待つ (e-7606)。
    """
    env = dict(os.environ)
    if pr_repo:
        env["GITHUB_REPOSITORY"] = pr_repo
    try:
        r = subprocess.run(["python3", REVIEW_GATE_SCRIPT, "set", "--state", "success",
                            "--sha", sha, "--pr", pr_number, "--desc", description],
                           capture_output=True, text=True,
                           timeout=REVIEW_GATE_MARK_TIMEOUT, env=env)
    except (OSError, subprocess.SubprocessError) as e:
        return str(e)
    if r.returncode == 0:
        return ""
    detail = (r.stderr or r.stdout or "").strip().splitlines()
    return detail[-1] if detail else f"exit {r.returncode}"


def review_gate_ci_description(obligations: dict) -> str:
    """beacon-review-gate の success に添える説明文 (ms-119 e-7462)。純粋。

    免除 (``review skip``) で通った種別があれば、それを **「人間の理由付き免除
    (未実施)」** と名指す。GitHub の check の説明は PR の画面に出る唯一の文で、
    ここが「記録済み」だけだと、免除で通った PR がレビュー済みに見える。
    """
    skipped = []
    for s in obligations.get("skipped") or []:
        name = s.get("review") if isinstance(s, dict) else s
        if name and name not in skipped:
            skipped.append(str(name))
    done = [t for t in (obligations.get("satisfied") or []) if t not in skipped]
    parts = []
    if done:
        parts.append("実施: " + ", ".join(done))
    if skipped:
        parts.append("人間の理由付き免除 (未実施): " + ", ".join(skipped))
    return "独立レビュー " + (" / ".join(parts) if parts else "充足")


def review_blocking_types(ob: dict) -> list:
    """**実際に関門を止めている種別**。``passed`` なら必ず空 (ms-119 e-6859)。

    親セッションのレビュー (2026-11-06, AX high) が実測した欠陥: 2 周目で判定を
    ``passed`` 1 箇所に畳んだのに、**同じ PR が新設した 2 つの読み手がその統合から
    漏れていた**。``decide_review_done_report`` は ``owed`` だけを読むので、
    ``{"pr_state": "MERGED", "passed": True, "owed": ["maintainability"]}`` を
    渡すと「関門はまだ開いていません — maintainability が未実施です」と、同じ辞書の
    ``passed: True`` と **正面から矛盾する文言** を返した。``review status --json``
    も生の ``owed`` を返すので、``passed: true`` と非空の ``owed`` が同じ応答に並んだ。
    読んだ AI は解消済みの関門をブロック扱いで報告する。

    「両方直してね」では閉じない (2 回連続で同じ型を踏んだ)。**表示側が ``owed`` を
    直接読める限り、同じ矛盾はいつでも作れる** ので、止めている種別そのものを
    導出して表示側はそれだけを読む。``owed`` は導出の内訳として残す
    (「この head に対する実施記録が無い種別」という事実は事実)。

    判定は ``passed`` が在ればそれに従う (無ければ ``_review_gate_passed`` で計算)。
    **関門が読む値と同じ値から導く** のが要点 —— ここで独立に計算すると、また
    2 つの答えが生まれる。
    """
    passed = ob.get("passed")
    if passed is None:
        passed = _review_gate_passed(ob)
    return [] if passed else list(ob.get("owed") or [])


def _review_gate_passed(ob: dict) -> bool:
    """関門を通るか (ms-119 e-6859)。``pr_review_obligations`` の結果だけから決める。

    * merge / close 済みの PR → 通す。これから課す義務が無いので、独立レビューの
      名前で止めると本当の理由 (もう解決済み) を隠すことになる。
    * head を確かめられない → **止める**。「現在の差分に対して実施済み」と言えない
      状態で通すと偽の緑になり、緑の関門は信頼されるので無ガードより悪い。
    * それ以外 → まだ要る種別がゼロなら通す。
    """
    if str(ob.get("pr_state") or "") in ("MERGED", "CLOSED"):
        return True
    if not ob.get("resolved"):
        return False
    return not (ob.get("owed") or [])


def sha_is_ancestor_of(candidate: str, head: str) -> Optional[bool]:
    """``candidate`` が ``head`` から辿れるか。**3 値**で返す (ms-119)。

    ``True`` = 辿れる / ``False`` = 辿れない / ``None`` = **比較できなかった**
    (git が無い / どちらかの commit がローカルに無い / 浅いクローン 等)。

    3 値にするのが要点: ``--is-ancestor`` は「辿れない」に 1、「比較できない」に
    128 を使う。この 2 つを畳むと、**fetch していないだけ**の環境で「無関係な
    sha だ」と断定してしまう (``lib/fork_cleanup.py`` が同じ翻訳を先にやっており、
    その docstring が畳んではいけない理由を書いている)。断定できないことは
    断定しない。
    """
    a, b = str(candidate or "").strip(), str(head or "").strip()
    if not a or not b:
        return None
    try:
        out = subprocess.run(
            ["git", "merge-base", "--is-ancestor", a, b],
            capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode == 0:
        return True
    if out.returncode == 1:
        return False
    return None


def resolve_reviewed_sha_for_done(*, explicit: str, pr_number: str,
                                  pr_repo: str, review_type: str) -> dict:
    """``review done`` が **どの差分に対する実施として記録するか** を決める。

    返り値 (すべてのキーが常に在る):

    * ``sha`` — 記録する完全な sha (決められなければ空文字)
    * ``source`` — ``explicit`` / ``issued-bundle`` / ``gh``
    * ``fatal`` — 空でなければ呼び出し側が stderr に出して exit 1 する行
    * ``notes`` — stdout に出す補足 (短縮 sha を伸ばしたとき等)
    * ``sha_error`` — gh に聞いて確かめられなかったときの理由
    * ``mark_path`` — 供給源が ``issued-bundle`` のとき、使った印の path
      (done が記録の後でこの 1 件だけを片付ける)

    **純粋ではない** (git / gh に問い合わせる)。それでも切り出す理由
    (独立保守性レビュー 7 周目 medium): この優先順位は 3 段 (明示 > 発行時に
    刻んだ印 > gh) で、各段に検査と文面が付く。``cmd_review_done`` の本体に
    直接書くと、同じ関数が 2 周目のレビューで「273 行・局所変数 12 個で規則の
    一覧を読む場所が無い」と指摘されて引数検証とレポート分岐を切り出した直後に、
    **また 245 行へ戻っていた**。供給源の決定もここに寄せ、呼び出し側は
    「決める → 出す」だけにする。IO は呼び出し側が行う (print / exit)。
    """
    out = {"sha": "", "source": "", "fatal": [], "notes": [], "sha_error": "",
           "mark_path": ""}
    value = str(explicit or "").strip()

    if value:
        # 形を検査してから使う (ms-119 e-6859、独立 AX レビュー): 検査が無いと、
        # 桁を欠損した値や無意味な文字列でも「この sha に対する実施として記録
        # しました」と即座に成功を名乗り、読み手は正しく記録できたと信じて終える。
        if not is_commit_sha_shaped(value):
            out["fatal"] = [
                f"Error: --reviewed-sha は git の commit sha の形で渡してください "
                f"(受け取った値: {value!r})。16 進で 7〜64 桁です。\n"
                f"  形を検査するのは、桁を欠損した値でも「記録しました」と成功を"
                f"名乗ってしまい、記録が無意味だと気づけないためです。\n"
                f"  いまの PR head を使うなら --reviewed-sha を省いてください "
                f"(既定で、発行時に刻んだ差分か gh のいまの head を使います)。"]
            return out
        # **短縮 sha を伸ばす** (ドッグフーディングで踏んだ)。関門は head と完全
        # 一致で比べるので、人が普通にコピーする短縮 sha をそのまま入れると
        # **永久に一致しない** 記録になる。比較を前方一致に緩めるのではなく、
        # 入口で伸ばして比較は 1 つに保つ。
        full, resolve_err = resolve_full_commit_sha(value)
        if not full:
            out["fatal"] = [
                f"Error: --reviewed-sha を完全な sha に解決できませんでした "
                f"({value!r}: {resolve_err})。\n"
                f"  関門は差分を **完全一致** で突き合わせるので、短縮や"
                f"間違った sha をそのまま記録すると、記録は残るのに関門が"
                f"一生開かない状態になります。\n"
                f"  このリポジトリに在る sha を渡してください。いまの PR head を"
                f"使うなら --reviewed-sha を省けば既定で解決します。"]
            return out
        if full != value:
            out["notes"] = [f"  (--reviewed-sha {value} を完全な sha "
                            f"{full[:12]}… に解決しました)"]
        out["sha"], out["source"] = full, "explicit"
        # **この PR の履歴から辿れない sha は、記録する前に言う**
        # (独立 AX レビュー 7 周目 silent)。形と存在だけを見ていたので、別 PR や
        # 別ブランチの sha を貼っても「この sha に対する実施として記録しました」と
        # 成功を名乗った。判断記録の evidence に `sha:<無関係な sha>` が永久に
        # 残り、後から「このレビューは本当にどの差分を見たのか」を辿る監査者を
        # 誤らせる。
        #
        # **拒否ではなく開示にする**理由: 関門は完全一致で比べるので、無関係な
        # sha が関門を開けることはない (害は記録の誤りだけ)。一方で拒否にすると、
        # rebase / force-push 後の履歴や、PR head ではない範囲をレビューした
        # 正当な記録を塞ぐ。この MS の原則は「やれなくする」ではなく
        # 「隠せなくする」なので、断定できたときだけ warn を添える。
        head, _state, _err = resolve_pr_head(pr_number, pr_repo)
        if head and sha_is_ancestor_of(full, head) is False:
            out["notes"].append(
                f"  ⚠ この sha は PR の head ({head[:12]}) から辿れません — "
                f"別の PR / ブランチの sha を渡していないか確認してください。\n"
                f"    記録は残します (関門は完全一致で比べるので、辿れない sha で"
                f"関門が開くことはありません) が、判断記録には「どの差分を見たか」"
                f"として この sha が残ります。")
        return out

    # **judge に渡した差分を既定の供給源にする** (独立 AX レビュー 6 周目 silent)。
    # 初版の既定は gh に聞いた「いまの PR head」だったので、bundle 発行から done
    # までに push が入ると judge が一度も見ていない差分に対して関門が緑になった。
    settled, used_path, candidates = _settle_issued_sha(
        pr_number, pr_repo, review_type)
    if settled:
        out["sha"], out["source"], out["mark_path"] = (
            settled, "issued-bundle", used_path)
        return out
    distinct = sorted({m["sha"] for m in candidates.values()})
    if candidates:
        # PR #849 独立 AX レビュー 2 周目 (silent): 複数の作業フォルダが同じ PR /
        # 種別を別の差分で発行している。どれを judge が読んだかは印からは決め
        # られないので、黙ってどれかを選ばず (gh にも落ちず) 止まる。
        # 文面は「同時発行」と断定しない (PR #849 独立 AX 3 周目): done されずに
        # 残った古い発行 (放棄した fork 等) でも同じ形になる。どちらかを読み手が
        # 判断できるよう、発行元のパスと発行時刻を並べる。
        out["fatal"] = [
            f"Error: PR #{pr_number} の {review_type} について、judge に渡した"
            f"差分の印が {len(distinct)} 通りあります — どれを judge が読んだかを"
            f"印から決められないので記録しません。",
            f"  (別の作業フォルダが同時に発行しているか、done されずに残った"
            f"古い発行のどちらかです)",
            *[f"  - {_describe_issued_mark(m)}"
              for _d, m in sorted(candidates.items(),
                                  key=lambda kv: kv[1]["mtime"])],
            f"  judge に渡した bundle の head_sha を --reviewed-sha <sha> で"
            f"明示して打ち直してください。",
        ]
        return out

    sha, _state, err = resolve_pr_head(pr_number, pr_repo)
    out["sha"], out["source"], out["sha_error"] = sha, "gh", err
    return out


def decide_review_done_argument_error(*, review_type: str, pr_number: str,
                                      target_id: str, pr_repo: str,
                                      reviewed_sha: str, adj_summary: str,
                                      adjudications: list, no_findings: bool,
                                      usage_line: str, unchanged: bool = False) -> dict:
    """``review done`` の **引数の両立規則** を 1 箇所で決める。純粋。

    ``{}`` なら引数は妥当。妥当でなければ ``{"lines": [...]}`` を返す
    (呼び出し側が stderr に出して exit 1 する)。

    **なぜ切り出すか** (独立保守性レビュー medium, 2026-11-10): 規則は 5 つあり、
    どれも「この組み合わせは黙って捨てられていた」という実害から足されたので
    長い由来コメントが付く。それが ``cmd_review_done`` の前置きに直接並んでいたため、
    関数は 273 行・逐次ローカル 12 個に膨らみ、しかも途中の
    「測る→決める→書く」順序が **コメントで** load-bearing だと宣言されていた。
    結果、規則を 1 つ足したい次の AI は「引数の両立規則の一覧」を読む場所が無く、
    関数を線形に全部読んで、3 画面離れた順序の不変条件を壊していないかを
    自分で確かめる羽目になる。

    規則そのものは **変えていない** (文面・終了コードは従来どおり。
    ``tests/test_review_done_target_parity_e6918.py`` /
    ``tests/test_review_done_default_deny_e6997.py`` が stderr の文面で固定している)。
    ここは置き場所を変えただけで、守る内容は同じ。

    規則の一覧 (ここが唯一の置き場):

    1. ``--pr`` と ``--target`` は排他 (ms-166 e-6918)。
    2. ``--repo`` は ``--pr`` 専用 — ``--target`` では意味を持たない (同上)。
    3. ``--reviewed-sha`` は ``--pr`` 専用 — target の節目は差分でなく target 全体を
       見るので pin する「その差分」が無い (ms-119 e-6859)。
    4. 種別と対象 (``--pr`` か ``--target``) は必須。文法は help registry を単一
       ソースにするので、呼び出し側が ``usage_line`` を渡す。
    5. 採否は **default-deny** (ms-166 e-6997) — ``--no-findings`` と
       ``--adjudication-summary`` / ``--adjudications`` は排他で、どちらも無ければ
       関門を開けない。この規則は ``--pr`` / ``--target`` の **分岐より前**に効く
       (片方だけに関門を置くと兄弟の経路が素通りする)。
    """
    if pr_number and target_id:
        return {"lines": [
            "Error: --pr と --target は同時に指定できません (どちらか一方)。"]}
    if pr_repo and target_id:
        return {"lines": [
            "Error: --repo は --pr と一緒に使ってください (PR 番号を解決する先を"
            "指す指定なので、--target では意味を持ちません)。"]}
    if target_id and reviewed_sha:
        return {"lines": [
            "Error: --reviewed-sha は --pr と一緒に使ってください (PR の head を"
            "指す指定なので、--target では意味を持ちません)。\n"
            "  target の完了節目は差分ではなく target 全体を見るので、pin する"
            "「その差分」が存在しません。"]}
    if not review_type or not (pr_number or target_id):
        return {"lines": ["Usage: " + usage_line]}
    if unchanged:
        if target_id or no_findings or adj_summary or adjudications:
            return {"lines": [
                "Error: --unchanged は --pr とだけ使えます (前回の指摘と採否をそのまま引き継ぐ"
                "指定なので、新しい採否や --no-findings、--target とは一緒に使えません)。"]}
        return {}
    if no_findings and (adj_summary or adjudications):
        return {"lines": [
            "Error: --no-findings は「findings が 0 件だった」の明示なので、"
            "--adjudication-summary / --adjudications と同時には使えません "
            "(どちらが本当かを機械が決められません)。"]}
    if not no_findings and not adj_summary and not adjudications:
        return {"lines": [
            "Error: 採否 (adjudication) が未記録のままでは関門を開けません "
            "(ms-166 e-6997)。judge の findings をどう採否したかは、最も監査が"
            "要る AI の判断です。次のどちらかを付けて再実行してください:\n"
            "  findings があった: --adjudications '<json>' "
            "(--target なら --adjudication-summary \"<総括 1 行>\" だけでもよい)\n"
            "  findings が 0 件だった: --no-findings\n"
            "関門はまだ開いていません (この呼び出しは何も変えていません)。"]}
    if pr_number and not no_findings:
        import review_followup
        reason = review_followup.adjudication_error(adjudications)
        if reason:
            return {"lines": [
                f"Error: PR のレビューの採否には --adjudications が要ります: {reason}。\n"
                "  --adjudications '[{\"finding\":\"<どこで何が起きるか>\","
                "\"disposition\":\"accepted|declined|deferred\",\"rationale\":\"<なぜ>\"}]'\n"
                "  次の回の judge に「前回の指摘」として渡るので、総括だけでは直ったかを確かめられません。\n"
                "関門はまだ開いていません (この呼び出しは何も変えていません)。"]}
    return {}


def decide_review_done_report(ob: dict, *, remaining: list, owed_before: list,
                             reviewed_sha: str, already_recorded: bool,
                             where: str) -> dict:
    """``review done`` が **何を出し、どの終了コードで終わるか** を決める。純粋。

    ms-119 e-6859 (独立保守性レビュー 2 周目): 文面の組み立ては既に純粋な builder
    (``format_review_*``) に切り出してあったが、**どの条件でどの行を出すか** の
    分岐は ``cmd_review_done`` に残っており、279 行の中で 8 個の局所状態変数
    (``_reviewed_sha`` / ``_sha_source`` / ``_owed_before`` / ``_already_recorded``
    / ``remaining`` / ``_gate_owed`` / ``_recorded_for_an_older_diff`` /
    ``_ledger_state``) を介して絡み合っていた。ある分岐の条件だけ直したい人も、
    他の 7 個とどう絡むかを確認しないと別の分岐を黙って壊していないか確信できない。

    そこで **決める** 段を純粋関数に出す (測る → 決める → 書く の「決める」)。
    呼び出し側は返り値の指示どおりに print するだけ。

    Args:
        ob: ``pr_review_obligations`` の結果 (= いまの head に対する関門の状態)。
        remaining: ナッジ (トリガーファイル) の残り。関門ではない。
        owed_before: この実行が始まる前に、この (リポジトリ, 番号) に義務が
            在ったか。空なら「元から義務が無かった」= --repo の取り違えが疑わしい。
        reviewed_sha: この実行が記録した差分 (空 = pin できなかった)。
        already_recorded: 台帳に同じ (種別, PR) の記録が既に在ったか (= 冪等な
            打ち直し)。
        where: 表示用の対象名 (``owner/repo#N`` か ``PR #N``)。

    Returns:
        dict:
            ``lines`` — ``[(stream, text), ...]``。``stream`` は ``"out"`` /
                ``"err"``。順に出すだけでよい。
            ``stamp_marker`` — ナッジ抑止マーカーを書くか (= ナッジが出切ったか)。
            ``flip_gate`` — CI の印を押しに行くか。
            ``exit_code`` — ``None`` なら正常終了、整数ならその値で終える。
    """
    # **``owed`` でなく ``blocking``** (= 実際に止めている種別)。親レビュー
    # (2026-11-06 AX high) が実測した通り、ここが ``owed`` を直接読んでいたため
    # ``passed: True`` の辞書に対して「関門はまだ開いていません」と矛盾する文言を
    # 返していた。
    gate_owed = review_blocking_types(ob)
    resolved = bool(ob.get("resolved"))
    head = str(ob.get("head_sha") or "")
    # 記録した差分が、いまの head と違うか (= 正直に過去の sha を記録した場合)。
    recorded_for_an_older_diff = bool(reviewed_sha and resolved
                                      and head != reviewed_sha)

    lines = []
    if remaining:
        lines.append(("out", f"  残りの未実施レビュー (ナッジ): "
                             f"{', '.join(remaining)}"))
    if gate_owed:
        _h = head[:12] if resolved else "いまの head (不明)"
        lines.append(("out", f"  関門がまだ要求している種別 ({_h} に対して): "
                             f"{', '.join(gate_owed)}"))
        for line in format_pr_review_obligation_disclosure(ob):
            lines.append(("out", line))

    if remaining:
        # ナッジがまだ残っている = 他の種別の促しが出続ける。マーカーは書かない。
        return {"lines": lines, "stamp_marker": False, "flip_gate": False,
                "exit_code": None}

    if not owed_before:
        # 元から義務が無かった = この (リポジトリ, 番号) に review-due が発火して
        # いない。**「全て実施済み」と言ってはいけない** —— 同じ番号の別リポジトリの
        # PR は依然 block されていることがあり、その gate を通過できるかは何も
        # 言えていない。--repo の指定間違いが最も疑わしい。
        #
        # 終了コードでも言う (独立 AX レビュー medium): 兄弟の ``review skip`` は
        # 同じ意味で非 0 を返すのに、こちらは 0 を返していた。``$?`` だけを見る
        # script / AI が「何も起きなかった」を「関門が外れた」と取り違える。
        #
        # ただし **冪等な打ち直しは 0 のまま**。台帳に同じ (種別, PR) の記録が
        # 既にあるなら「さっき実施して解消した」のであって、間違った指定ではない。
        lines.append(("err", f"  ℹ {where} には未実施のレビューが元から在りません"
                             f"でした (review-due が発火していない)。この記録は"
                             f"残りますが、どの PR の gate も新たに外れていません。"
                             f"--repo の指定が意図と合っているか確認してください "
                             f"(ms-166 e-6971)。"))
        return {"lines": lines, "stamp_marker": True,
                "flip_gate": already_recorded,
                "exit_code": None if already_recorded else 3}

    if gate_owed:
        # ナッジが消えたことと関門が開いたことは別の事実。以前これを同一視して
        # いたために、judge が見ていない差分に対して通過を名乗っていた
        # (PR #785 / #835)。
        _h = head[:12] if resolved else "いまの head (不明)"
        lines.append(("err", f"  ⚠ {where} のナッジは消えましたが、**関門はまだ"
                             f"開いていません** — {_h} に対して "
                             f"{', '.join(gate_owed)} が未実施です。"))
        if recorded_for_an_older_diff:
            lines.append(("err", f"      (この記録は {reviewed_sha[:12]} に対する"
                                 f"実施として残ります。いまの head は {head[:12]} "
                                 f"なので、現在の差分に対しては未実施です)"))
        return {"lines": lines, "stamp_marker": True, "flip_gate": True,
                "exit_code": None}

    lines.append(("out", f"  {where} の独立レビューは全て {head[:12] or '?'} に"
                         f"対して実施済み — approve/merge の gate を通過できます "
                         f"(この sha の上にコミットを積むと再度要ります)。"))
    return {"lines": lines, "stamp_marker": True, "flip_gate": True,
            "exit_code": None}


def format_review_head_unresolved_error(ob: dict, *, action: str,
                                        pr_number: str, pr_repo: str = "") -> str:
    """head を確かめられないときに関門が出す文面 (ms-119 e-6859)。純粋。

    文面の組み立てを判定から切り出してある (独立保守性レビュー)。切り出す前は
    ``_review_gate_check`` が 32 行から 109 行に膨らみ、状態の判定と文面生成が
    同じ行に混ざっていた —— 「ある分岐の文面だけ直す」つもりで判定条件を壊す
    (あるいは逆) 事故が起きやすい形。姉妹の
    ``format_pr_review_obligation_disclosure`` と同じ手筋に揃える。
    """
    # GraphQL が使えない環境 (gh pr view が必ず断られる) でも確かめられるように、REST で聞く形を案内する
    where = f"`gh api repos/{pr_repo or '{owner}/{repo}'}/pulls/{pr_number}`"
    return (
        f"Error: PR #{pr_number} の head を確かめられないため {action} できません "
        f"({ob.get('head_error') or '理由不明'})。\n"
        f"  ms-119 e-6859: 独立レビューの関門は「**現在の差分** に対して全種別が"
        f"実施済みか」を問います。head が分からないと、台帳に在る実施記録が"
        f"いまの差分に対するものか判定できません —— 判定できないまま通すと"
        f"「レビュー済み」と表示しながら judge が見ていない差分を取り込む"
        f"ことになります (PR #785 で実際に起きた形)。\n"
        f"  復帰: gh の認証とリポジトリ指定を確認してください ({where})。\n"
        f"  やむを得ず飛ばす場合のみ: BEACON_PR_REVIEW_OVERRIDE=1 "
        f"(監査痕跡が残ります)。")


def format_review_stale_reason(ob: dict) -> str:
    """「一度実施したのに、また要る」理由の 1 文 (ms-119 e-6859)。純粋。

    stale が無ければ空文字。これを言わないと、利用者は関門が壊れたと誤解する。
    """
    stale = ob.get("stale") or []
    if not stale:
        return ""
    # **事実 (どの種別がどの sha に対する実施だったか) は書かない。**
    #
    # 独立保守性レビュー (2026-11-06, 親セッション): stale の説明がこの関数と
    # ``format_pr_review_obligation_disclosure`` の 2 つの独立した文面生成から
    # 作られ、``_review_gate_check`` が両方を続けて印字していた。**同じ事実が
    # 別語彙で 2 回出る** —— このPRが判定層で畳んだ「2 つの口が同じ問いに別々に
    # 答える」型を、文面層で作っている形だった。
    #
    # そこで分担を決める: **事実は開示 (``↺`` の行) に 1 箇所**、ここは
    # **なぜ省けないかの理由だけ**。理由は種別ごとに繰り返す意味が無いので 1 回。
    return (f"\n  うち {len(stale)} 件は **一度実施済みですが、その後コミットが"
            f"積まれた** ため再度要ります (どの種別がどの差分に対する実施だったかは"
            f"下の ↺ 行)。修正コミットこそ欠陥を作ることが実測されているので、"
            f"ここは省けません (ms-119 e-6859)。")


def format_review_gate_block_error(ob: dict, *, action: str,
                                   pr_number: str) -> str:
    """未実施のレビューが在るときに関門が出す文面 (ms-119 e-6859)。純粋。"""
    pending = review_blocking_types(ob)
    runs = "\n".join(
        f"    /beacon-review-run --type {t} --pr {pr_number}" for t in pending)
    return (
        f"Error: PR #{pr_number} は独立レビューが未実施のため {action} できません "
        f"(未実施: {', '.join(pending)})。{format_review_stale_reason(ob)}\n"
        f"  ms-119 e-4060 / e-6859: レビューは PR-open の節目で発火し、"
        f"**現在の差分に対して** 実施するまで approve/merge を構造的に塞ぎます。\n"
        f"  文脈ゼロの独立 judge に原典+差分を渡して実行:\n{runs}\n"
        f"  実行後は `beacon review done --type <type> --pr {pr_number}` で解消 "
        f"(/beacon-review-run が最後に自動で叩きます)。\n"
        f"  不要と判断したなら理由付きで免除: "
        f"`beacon review skip --type <type> --pr {pr_number} --reason \"...\"`。\n"
        + (f"  人間が省いて取り込むと決めたときは、まとめて: {REVIEW_SKIP_AND_MERGE}\n"
           if action == "merge" else "") +
        f"  いまの関門の状態だけを見たい (何も変えたくない) なら: "
        f"`beacon review status --pr {pr_number}`。\n"
        f"  やむを得ず飛ばす場合のみ: BEACON_PR_REVIEW_OVERRIDE=1 "
        f"(監査痕跡が残ります)。")


def format_review_sha_unpinned_warning(sha_error: str) -> str:
    """実施を記録したが差分を pin できなかったときの文面 (ms-119 e-6859)。純粋。"""
    return (f"  ⚠ どの差分に対する実施かを pin できませんでした "
            f"({sha_error or '理由不明'})。この記録は監査には残りますが、"
            f"**関門は差し引きません** (「現在の差分をレビューした」と言えない"
            f"ため)。gh の認証とリポジトリ指定を直して打ち直すか、"
            f"`--reviewed-sha <sha>` で明示してください。")


def format_pr_review_obligation_disclosure(ob: dict) -> list:
    """関門が出す **開示の行** を組む (ms-119 e-6859)。表示だけ、判定はしない。

    差し引いた根拠を必ず言う。``legacy_no_sha`` (= どの差分に対する実施か記録が
    無いので従来どおり差し引いた) と ``skipped`` (= 人間が別の時点で出した免除) は
    **緑の意味を弱める** ので、黙って通さず 1 行ずつ出す。
    """
    lines = []
    prov = {str(r.get("review_type") or ""): r for r in (ob.get("provenance") or [])
            if isinstance(r, dict)}
    for t in (ob.get("satisfied") or []):
        rec = prov.get(t) or {}
        lines.append(
            f"    ✓ {t}: {(rec.get('reviewed_sha') or '')[:12]} に対して実施 "
            f"({rec.get('recorded_by') or '(出自不明)'} / "
            f"{rec.get('recorded_at') or '(時刻不明)'})")
    for t in (ob.get("legacy_no_sha") or []):
        rec = prov.get(t) or {}
        lines.append(
            f"    ⚠ {t}: 実施記録に **どの差分に対する実施か** が無いため、"
            f"従来どおり差し引きました ({rec.get('recorded_by') or '(出自不明)'} / "
            f"{rec.get('recorded_at') or '(時刻不明)'})。"
            f"この緑は「現在の差分をレビューした」を意味しません。")
    for s in (ob.get("skipped") or []):
        at = s.get("skipped_at_sha") or ""
        at_txt = f"{at[:12]} の時点" if at else "sha 未記録の時点"
        lines.append(
            f"    ⊘ {s['review']}: 人間が理由付きで免除 ({at_txt})。"
            f"免除は sha 単位ではないので、以後の差分も覆います "
            f"(.beacon/review-skips.jsonl)")
    for u in (ob.get("unpinned") or []):
        lines.append(
            f"    ✘ {u['review']}: {u['reason']} — 差し引きません。"
            f"head を確かめられる環境で "
            f"`beacon review done` を打ち直すか、理由付きで免除してください。")
    for s in (ob.get("stale") or []):
        lines.append(
            f"    ↺ {s['review']}: 実施は {s['reviewed_sha'][:12]} に対するもので、"
            f"いまの head ({(ob.get('head_sha') or '?')[:12]}) ではありません "
            f"— もう一度要ります。")
    return lines


def forget_review_done_across_worktrees(pr_number: str,
                                        ref_kind: str = REF_KIND_PR) -> None:
    """解決 (merge / close) した対象の記録を台帳から落とす。best-effort。

    落とさないと台帳が無限に育ち、同じ PR 番号を再利用する別リポジトリで
    誤って「実施済み」と読まれる余地が残る。

    ``ref_kind`` を **呼び出し側に明示させる** (ms-166 e-6918、独立保守性レビュー
    low)。鍵を一般化したとき、ここのマッチだけを「両方の種別を走査する」形に
    広げてしまった —— 名前 (``pr_number``) と docstring は PR 専用を予告しているのに、
    実装はそれより広い **呼び出し元も試験も無い** 分岐を持つ、という不一致だった。
    次の人が「target の忘却も対応済み」と誤読しうる。
    いまの呼び出し元は PR 解決時の 1 箇所だけで、target 側の忘却契機はまだ無い
    (= target の記録は解決時に落ちない。必要になったらここに契機を足す)。
    """
    pr_number = str(pr_number or "").strip()
    if not pr_number:
        return
    directory, _shared = _review_done_dir()
    try:
        names = os.listdir(directory)
    except OSError:
        return
    prefix = f"{ref_kind}-{pr_number}-"
    for name in names:
        if not name.startswith(prefix):
            continue
        try:
            os.remove(os.path.join(directory, name))
        except OSError:
            continue


def _now_iso_for_review_ledger() -> str:
    import datetime
    return datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")


def _actor_for_review_ledger() -> str:
    """記録した主体 (= 出自)。解決できなければ空文字。"""
    try:
        import work_base
        return work_base.current_actor() or ""
    except Exception:
        return ""
        pass


# ---------------------------------------------------------------------------
# ms-166 e-5978/e-5971: best-effort decision-arm write (single source of the
# failure contract, used by EVERY decision writer — completion verdicts,
# review adjudications, … — so the handling never drifts between them).
# ---------------------------------------------------------------------------

@contextlib.contextmanager
def best_effort_decision_write(what: str, *, recovery_hint: str = ""):
    """decision-arm への書き込みを best-effort で包む単一真実源 (ms-166 e-5978/e-5971)。

    decision 書き込みは監査の副作用: 呼び出し元のフロー (完遂・採否 等) を絶対に
    壊さない。ただし失敗を **silent にしない** — これが核心 (旧 ``except
    BaseException: pass`` は endpoint 障害を無言で飲み、記録が消えても誰も気づけ
    なかった)。契約:

    - ``Exception``: WARNING で可視化して飲む (通常の write 失敗)。
    - ``SystemExit``: WARNING で可視化して飲む (``_get_api_client`` が設定エラーで
      ``sys.exit`` しうるが、呼び出し元の判断は既に確定済)。原因は断定せず例外を載せる。
    - ``KeyboardInterrupt``: 伝播する (利用者の中断 — ``BaseException`` は catch
      しない)。

    ``what`` = 何の decision かの短いラベル (log に出る、例
    ``"completion-verdict for target=ms-9 verdict=done"``)。``recovery_hint`` が
    あれば WARNING 末尾に添える (AX 原則3 = エラーは次の一手を示す)。使い方::

        with best_effort_decision_write(f"review-adjudication for PR #{pr}"):
            client.record_decision(project_id, {...})
    """
    hint = f" ({recovery_hint})" if recovery_hint else ""
    import cloud_write_guard as _cwg   # ms-166 e-6637: tell a guard refusal apart
    try:
        yield
    except _cwg.ProdWriteBlocked as exc:
        # ms-166 e-6637: a test-context prod-write refusal is NOT a failure — the
        # guard did its job. ``ProdWriteBlocked`` is a distinct type precisely so a
        # broad handler can tell it apart instead of swallowing it into a degraded
        # path (its own docstring / e-5300). We still do not re-raise here: the
        # best-effort contract is that an audit side-effect never breaks the
        # caller's flow, and a test that trips this guard is usually not testing
        # decisions at all. But we must not MISREPORT it as "write failed", which
        # would send the reader hunting for an endpoint problem that does not exist.
        logging.getLogger(__name__).warning(
            "decision write refused by the prod-test-write guard for %s "
            "(this is the guard working, not a failure — the record was NOT "
            "written): %s", what, exc)
    except Exception as exc:
        logging.getLogger(__name__).warning(
            "decision write failed for %s: %s%s", what, exc, hint)
    except SystemExit as exc:
        logging.getLogger(__name__).warning(
            "decision write skipped for %s: %s%s", what, exc, hint)


@contextlib.contextmanager
def best_effort_completion_decision(target_id: str, verdict: str):
    """完遂 verdict 用の thin wrapper (ms-166 e-5978 / e-5971 保守性 M2)。

    失敗契約は汎用 :func:`best_effort_decision_write` に委譲し (単一真実源)、完遂
    固有のラベルと回復ヒント (「完遂は確定済 — 再 approve するな」) だけをここ 1 箇所
    に持つ (旧: 2 つの完遂経路に f-string で逐語コピーしていた)。"""
    with best_effort_decision_write(
            f"completion-verdict for target={target_id or '?'} verdict={verdict}",
            recovery_hint="the completion itself is committed — do not re-approve"):
        yield


def record_completion_decision(client, project_id: str, payload: dict, *,
                               target_id: str, verdict: str) -> Optional[dict]:
    """完遂 verdict の decision を書く **唯一の収束口** (ms-166 e-6602 独立レビュー AX-1 /
    保守性 M-1 反映)。失敗契約と **冪等 reject の開示** を 1 箇所で持つ。

    なぜ関数で、context manager (:func:`best_effort_completion_decision`) だけでは
    足りないか: store 層は同じ対象×同じ結論の完遂を二度書かず、既存行の
    ``decision_id`` を返す (= 冪等 reject)。context manager は ``yield`` するだけで
    **応答を見られない**ため、各呼び出し元が ``client.record_decision(...)`` の戻り値を
    自分で受けて ``deduplicated`` を読む必要があり、実際 B〜F の 5 経路すべてが
    戻り値を捨てていた (= 新設した開示シグナルを握り潰していた)。独立レビュー 2 体が
    これを同時に指摘した: 「reject されたのに成功したと思い込む」という本来塞ぎたかった
    誤解が、塞いだはずの経路以外で再現する。

    開示は **WARNING ログ**で行う (print でなく): 失敗契約が既に logging を使っており、
    完遂コマンドの stdout は機械が読む契約を持つ。ハンドラ未設定の CLI では
    ``logging.lastResort`` が WARNING を stderr に出すので、人も AI も端末で気付ける。

    戻り値は server 応答 dict (``decision_id`` / ``kind`` / ``deduplicated``)。書き込みが
    失敗した場合は ``None`` (= 失敗契約どおり WARNING を出して飲み、呼び出し元の完遂
    フローは壊さない)。新しい完遂経路を足す人はこの関数を呼ぶだけで、失敗の可視化と
    冪等 reject の開示が自動で付いてくる (= 1 箇所忘れて silent に戻る事故を構造で防ぐ。
    ``tests/test_completion_decision_idempotency_e6602`` が全経路の経由を AST で検査する)。
    """
    with best_effort_completion_decision(target_id, verdict):
        result = client.record_decision(project_id, payload) or {}
        if _idem.was_no_op(result):
            logging.getLogger(__name__).warning(
                "completion-verdict for target=%s verdict=%s was NOT appended — "
                "同じ対象・同じ結論の完遂判定が既に記録済みです (既存 %s に畳まれ、"
                "この呼び出しの rationale / evidence は残りません)。",
                target_id or "?", verdict, result.get("decision_id") or "?")
        return result
    return None


# ms-166 e-5971: review 採否の disposition 語彙の単一真実源 (SKILL.md はこれを写す
# 側)。合成 verdict の集計・入力検証はこの定数を経由する (旧: 散文だけ + prefix-match)。
ADJUDICATION_DISPOSITIONS: tuple = ("accepted", "declined", "deferred")


def decided_by_for_review() -> str:
    """PR / レビュー採否・PR intent 導出の ``decided_by`` を SESSION KIND から導く
    単一真実源 (ms-154 e-5669 / ms-166 e-5971・e-5972 保守性 M1)。

    独立 judge の verdict / findings を採否する AI セッションは最も監査が要る
    ``autonomous-AI``、人間端末は直接 ``human-delegated``。PR verdict 採否
    (``cmd_pr``)・review-adjudication (``cmd_review_done``)・pr-intent 導出
    (``cmd_decision``) が同じ写像を共有する — leaf module に home したので全員が
    上向きに import でき、cmd_* 兄弟間の横依存を作らない (旧: 3 箇所に別コピー)。"""
    # ms-119 e-7442 (PR #856 独立 AX / 保守性): 申告だけで「人間が直接」と名乗らせない
    # 規則を gate 側だけに入れると、レビュー採否 (自己採点の穴が開く経路そのもの) が
    # 同じ偽装で人間の判断として残った。両方が同じ判定を通る。
    return "human-delegated" if _human_claim_corroborated() else "autonomous-AI"


def decided_by_for_gate() -> str:
    """人間所有のゲート判断 (目的達成 verdict / 完遂 / フェーズ判断) の ``decided_by`` を
    SESSION KIND から導く単一真実源 (ms-154 e-5651 → ms-166 e-6601 保守性 M-1)。

    人間の端末が直接押したなら ``human-delegated``、AI 補助セッションで人間が AI の
    組み立てた材料を確認して倒したなら ``AI-proposed-human-chose``。姉妹の
    :func:`decided_by_for_review` (レビュー採否) が AI 単独判断を ``autonomous-AI`` に
    倒すのと **意図的に非対称**: ゲートは人間所有の判断なので、AI セッションでも
    「人間が選んだ」側に倒す (SPEC ms-119 方針2)。

    経緯: この写像は ``cmd_target._decided_by_for_gate`` / ``target_completion`` の
    インライン / ``decision_outbox.decided_by_for_actor`` の 3 箇所に別コピーされており、
    互いに docstring で「matching ...」と注記し合うだけで実際には共有していなかった。
    decided_by の意味論を変える者が 3 箇所を手で探す必要があり、1 箇所見落とすと判断の
    帰属が capability ごとに静かに割れる。``decided_by_for_review`` が同じ drift を
    3→1 に畳んだ先例なので、それに倣ってここへ集約した。"""
    # ms-119 e-7442: 「人間が直接」を名乗るのは申告に裏付けがあるときだけ。申告
    # だけ (端末が無い) なら AI 補助の側 (人間が選んだ) に倒す —— AI が環境変数を
    # 立てて完了を書いた記録が、人間の直接の判断と同形で残らないようにする。
    # 関門 (直接完了の禁止) は申告で開くままなので、使い方は変わらない。
    return ("human-delegated" if _human_claim_corroborated()
            else "AI-proposed-human-chose")
