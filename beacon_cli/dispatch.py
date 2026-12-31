from __future__ import annotations

import argparse
import datetime
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from ._version import __version__


_PRIORITY_CHOICES = ("highest", "high", "medium", "low", "lowest")


def _run_commands_py(
    root: Path,
    subcmd: str,
    env_overrides: Dict[str, str],
    *,
    extra_args: Optional[Sequence[str]] = None,
) -> int:
    commands_py = _resolve_commands_py(root)
    lib_dir = _resolve_lib_dir(root)
    if commands_py is None or lib_dir is None:
        _eprint(f"Error: cannot locate commands.py under {root}")
        return 2

    cmd: List[str] = [sys.executable, str(commands_py), subcmd]
    if extra_args:
        cmd.extend(extra_args)

    env = os.environ.copy()
    env.setdefault("BEACON_PROJECT_FILE", ".beacon/project.json")
    env["BEACON_DIR"] = str(root)

    env.setdefault("BEACON_INVOCATION_CWD", str(get_invocation_cwd()))

    env.setdefault("PYTHONUTF8", "1")
    env.setdefault("PYTHONIOENCODING", "utf-8")

    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        f"{lib_dir}{os.pathsep}{existing_pp}" if existing_pp else str(lib_dir)
    )

    for k, v in env_overrides.items():
        env[k] = v if v is not None else ""

    try:
        return subprocess.call(cmd, env=env)
    except OSError as exc:
        _eprint(f"Error launching commands.py dispatch: {exc}")
        return 2


def _resolve_commands_py(root: Path) -> Optional[Path]:
    candidate = root / "lib" / "commands.py"
    if candidate.exists():
        return candidate
    candidate = root / "_bundled_lib" / "commands.py"
    if candidate.exists():
        return candidate
    return None


def _resolve_lib_dir(root: Path) -> Optional[Path]:
    if (root / "lib" / "commands.py").exists():
        return root / "lib"
    if (root / "_bundled_lib" / "commands.py").exists():
        return root / "_bundled_lib"
    return None


def _eprint(*args, **kwargs) -> None:
    kwargs.setdefault("file", sys.stderr)
    print(*args, **kwargs)


def _today() -> str:
    return datetime.date.today().strftime("%Y-%m-%d")


def _ensure_project() -> Optional[int]:
    project_file = os.environ.get("BEACON_PROJECT_FILE", ".beacon/project.json")
    if not Path(project_file).exists():
        print("Error: No .beacon/project.json found.")
        print("Run 'beacon init' first.")
        return 1
    return None


def _purge_dispatch(root: Path, subcmd: str, *, id_value: str, id_env: str,
                    reason: str, index: str, json_flag: bool, usage: str) -> int:
    if not id_value:
        print(f"Usage: {usage}")
        return 1
    if not reason:
        print(f"Error: --reason is required for {subcmd.replace('_', ' ')} "
              "(audit trail per data-immutability-principle).")
        return 1
    env = {
        id_env: id_value,
        "BEACON_REASON": reason or "",
        "BEACON_INDEX": index or "",
        "BEACON_JSON": "1" if json_flag else "",
    }
    return _run_commands_py(root, subcmd, env)


def _find_beacon_root(start: Path) -> Optional[Path]:
    cur = start.resolve()
    while True:
        if (cur / ".beacon" / "project.json").is_file():
            return cur
        if cur.parent == cur:
            return None
        cur = cur.parent


_invocation_cwd: Optional[Path] = None


def get_invocation_cwd() -> Path:
    return _invocation_cwd if _invocation_cwd is not None else Path.cwd()


def _relocate_to_project_root(command: str) -> None:
    if command in ("init", "setup"):
        return
    explicit = os.environ.get("BEACON_PROJECT_FILE")
    if explicit and Path(explicit).exists():
        return
    if Path(".beacon/project.json").exists():
        return
    root = _find_beacon_root(Path.cwd())
    if root is not None:
        os.chdir(root)


def _add_send_flags(parser, *, with_channel: bool) -> None:
    if with_channel:
        parser.add_argument("--channel", default="")
    parser.add_argument("--payload", default="")
    parser.add_argument("--sender", default="")
    parser.add_argument("--delivery", default="")
    parser.add_argument("--in-reply-to", dest="in_reply_to", default="")
    parser.add_argument("--project", dest="bus_project_id", default="")
    parser.add_argument("--to", dest="bus_to", action="append", default=[])
    parser.add_argument("--action", dest="bus_action", action="append", default=[])
    parser.add_argument("--manual", dest="bus_manual", action="store_true")
    parser.add_argument("--recipient-confirmed", dest="bus_recipient_confirmed",
                        action="store_true")
    parser.add_argument("--to-user", dest="bus_to_user", default="")
    parser.add_argument("--no-envelope", dest="no_envelope", action="store_true")
    parser.add_argument("--json", action="store_true")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="beacon",
        description="Beacon — AI-driven milestone tracker (PowerShell-native dispatch)",
        add_help=False,
    )
    p.add_argument("--version", "-V", action="store_true", help="Show version")
    p.add_argument("--help", "-h", action="store_true", help="Show help")
    p.add_argument("--profile", default="", help="Beacon profile to use (overrides BEACON_PROFILE env)")

    sub = p.add_subparsers(dest="command", metavar="<command>")

    p_init = sub.add_parser("init", help="Initialize .beacon/ in current dir", add_help=False)
    p_init.add_argument("--name")
    p_init.add_argument("--objective")
    p_init.add_argument("--retro-day", dest="retro_day")
    p_init.add_argument("--storage", default="local")
    p_init.add_argument("--profession", default="")
    p_init.add_argument("--plan", action="store_true", dest="plan_only")
    p_init.add_argument(
        "--sensitivity",
        choices=("high", "low"),
        default="high",
        help="disclosure posture: high (default, schema-only T5 replies) "
             "or low (open project, free-text T5 replies)",
    )
    p_init.add_argument("--help", "-h", action="store_true", dest="show_help")

    p_status = sub.add_parser("status", help="Show milestone status", add_help=False)
    p_status.add_argument("--json", action="store_true")
    p_status.add_argument("--all", "-a", action="store_true")
    p_status.add_argument("--ms", action="append", default=[])
    p_status.add_argument("--help", "-h", action="store_true", dest="show_help")

    p_summary = sub.add_parser("summary", help="Update project summary", add_help=False)
    p_summary.add_argument("text", nargs="*")
    p_summary.add_argument("--json", action="store_true")
    p_summary.add_argument("--help", "-h", action="store_true", dest="show_help")

    p_log = sub.add_parser("log", help="Record HEAD commit to active milestone", add_help=False)
    p_log.add_argument("-m", "--ms", dest="ms_id", default="")
    p_log.add_argument("-p", "--progress", default="")
    p_log.add_argument("--json", action="store_true")
    p_log.add_argument("--prepare", action="store_true")
    p_log.add_argument("--finalize", action="store_true")
    p_log.add_argument("--summary", default="")
    p_log.add_argument("--hash", dest="explicit_hash", default="")
    p_log.add_argument("--behavior", default="")
    p_log.add_argument("--resolves", default="")
    p_log.add_argument("message", nargs="?", default="")
    p_log.add_argument("--help", "-h", action="store_true", dest="show_help")

    p_save = sub.add_parser("save", help="Manual progress note", add_help=False)
    p_save.add_argument("description", nargs="?", default="")
    p_save.add_argument("-m", "--ms", dest="ms_id", default="")
    p_save.add_argument("--source", default="")
    p_save.add_argument("--url", default="")
    p_save.add_argument("--revision-id", dest="revision_id", default="")
    p_save.add_argument("--hash", dest="hash", default="")
    p_save.add_argument("-p", "--progress", default="")
    p_save.add_argument("--json", action="store_true")
    p_save.add_argument("--help", "-h", action="store_true", dest="show_help")

    p_account = sub.add_parser(
        "account", aliases=["acc"], help="Sales account operations", add_help=False,
    )
    p_account.add_argument("--help", "-h", action="store_true", dest="show_help")
    account_sub = p_account.add_subparsers(dest="account_cmd", metavar="<subcmd>")

    p_account_add = account_sub.add_parser("add", add_help=False)
    p_account_add.add_argument("name", nargs="?", default="")
    p_account_add.add_argument("--health", default="")

    account_sub.add_parser("list", aliases=["ls"], add_help=False).add_argument(
        "--json", action="store_true"
    )

    p_account_contact = account_sub.add_parser("contact", add_help=False)
    p_account_contact.add_argument("acc_id", nargs="?", default="")
    p_account_contact.add_argument("name", nargs="?", default="")
    p_account_contact.add_argument("extra", nargs="?", default="")
    p_account_contact.add_argument("--role", default="")
    p_account_contact.add_argument("--email", default="")

    p_acc_ts = account_sub.add_parser("transcript-source", add_help=False)
    ts_sub = p_acc_ts.add_subparsers(dest="ts_cmd", metavar="<get|set>")
    p_ts_get = ts_sub.add_parser("get", add_help=False)
    p_ts_get.add_argument("ts_acc_id", nargs="?", default="")
    p_ts_set = ts_sub.add_parser("set", add_help=False)
    p_ts_set.add_argument("ts_acc_id", nargs="?", default="")
    p_ts_set.add_argument("--type", dest="ts_type", default="")
    p_ts_set.add_argument("--folder-id", dest="folder_id", default="")
    p_ts_set.add_argument("--naming", default="")
    p_ts_set.add_argument("--tool", default="")
    p_ts_set.add_argument("--clear", action="store_true")

    p_account_phase = account_sub.add_parser("phase", add_help=False)
    p_account_phase.add_argument("acc_id", nargs="?", default="")
    p_account_phase.add_argument("phase", nargs="?", default="")
    p_account_phase.add_argument("--note", default="")

    p_account_delete = account_sub.add_parser("delete", add_help=False)
    p_account_delete.add_argument("acc_id", nargs="?", default="")
    p_account_delete.add_argument("--force", action="store_true")
    p_account_delete.add_argument("--reason", default="")
    p_account_delete.add_argument("--acknowledge", action="store_true")

    p_account_rename = account_sub.add_parser("rename", add_help=False)
    p_account_rename.add_argument("acc_id", nargs="?", default="")
    p_account_rename.add_argument("name", nargs="?", default="")

    p_account_assign = account_sub.add_parser("assign", add_help=False)
    p_account_assign.add_argument("acc_id", nargs="?", default="")
    p_account_assign.add_argument("assignee", nargs="?", default="")

    p_account_nurturing = account_sub.add_parser("nurturing", add_help=False)
    p_account_nurturing.add_argument("acc_id", nargs="?", default="")
    p_account_nurturing.add_argument("desc", nargs="?", default="")
    p_account_nurturing.add_argument("--deadline", default="")
    p_account_nurturing.add_argument("--ball", default="")

    p_org = sub.add_parser("org", help="Organization (組織) operations", add_help=False)
    p_org.add_argument("--help", "-h", action="store_true", dest="show_help")
    org_sub = p_org.add_subparsers(dest="org_cmd", metavar="<subcmd>")

    p_org_create = org_sub.add_parser("create", add_help=False)
    p_org_create.add_argument("name", nargs="?", default="")
    p_org_create.add_argument("--json", action="store_true")

    p_org_list = org_sub.add_parser("list", aliases=["ls"], add_help=False)
    p_org_list.add_argument("--all", action="store_true")
    p_org_list.add_argument("--json", action="store_true")

    p_org_show = org_sub.add_parser("show", add_help=False)
    p_org_show.add_argument("org_id", nargs="?", default="")
    p_org_show.add_argument("--json", action="store_true")

    p_org_addmember = org_sub.add_parser("add-member", aliases=["invite"], add_help=False)
    p_org_addmember.add_argument("org_id", nargs="?", default="")
    p_org_addmember.add_argument("email", nargs="?", default="")
    p_org_addmember.add_argument("--role", default="")
    p_org_addmember.add_argument("--json", action="store_true")

    p_org_removemember = org_sub.add_parser("remove-member", add_help=False)
    p_org_removemember.add_argument("org_id", nargs="?", default="")
    p_org_removemember.add_argument("member", nargs="?", default="")
    p_org_removemember.add_argument("--json", action="store_true")

    p_org_rehome = org_sub.add_parser("rehome", add_help=False)
    p_org_rehome.add_argument("project_id", nargs="?", default="")
    p_org_rehome.add_argument("--to", dest="to_org", default="")
    p_org_rehome.add_argument("--json", action="store_true")

    p_org_delete = org_sub.add_parser("delete", aliases=["rm"], add_help=False)
    p_org_delete.add_argument("org_id", nargs="?", default="")
    p_org_delete.add_argument("--json", action="store_true")

    p_sales = sub.add_parser("sales", help="Sales team-level operations", add_help=False)
    p_sales.add_argument("--help", "-h", action="store_true", dest="show_help")
    sales_sub = p_sales.add_subparsers(dest="sales_cmd", metavar="<subcmd>")
    p_sales_target = sales_sub.add_parser("target", add_help=False)
    p_sales_target.add_argument("member", nargs="?", default="")
    p_sales_target.add_argument("amount", nargs="?", default="")
    p_sales_target.add_argument("--json", action="store_true")

    p_sid = sales_sub.add_parser("identity", add_help=False)
    p_sid.add_argument("--help", "-h", action="store_true", dest="sid_help")
    sid_sub = p_sid.add_subparsers(dest="id_cmd", metavar="<subcmd>")

    p_sid_add = sid_sub.add_parser("add", add_help=False)
    p_sid_add.add_argument("label", nargs="?", default="")
    p_sid_add.add_argument("--email", default="")

    p_sid_list = sid_sub.add_parser("list", aliases=["ls"], add_help=False)
    p_sid_list.add_argument("--json", action="store_true")

    p_sid_rm = sid_sub.add_parser("remove", aliases=["rm"], add_help=False)
    p_sid_rm.add_argument("label", nargs="?", default="")

    p_sid_route = sid_sub.add_parser("route", add_help=False)
    p_sid_route.add_argument("label", nargs="?", default="")
    p_sid_route.add_argument("--service", default="")
    p_sid_route.add_argument("--namespace", default="")
    p_sid_route.add_argument("--alias", dest="alias_val", default="")

    p_sid_resolve = sid_sub.add_parser("resolve", add_help=False)
    p_sid_resolve.add_argument("label", nargs="?", default="")
    p_sid_resolve.add_argument("--service", default="")

    p_sid_sig = sid_sub.add_parser("signature", add_help=False)
    p_sid_sig.add_argument("label", nargs="?", default="")
    p_sid_sig.add_argument("--signature", default="")
    p_sid_sig.add_argument("--clear", action="store_true")

    p_sid_show = sid_sub.add_parser("show", add_help=False)
    p_sid_show.add_argument("--json", action="store_true")
    p_sid_set = sid_sub.add_parser("set", add_help=False)
    p_sid_set.add_argument("identity", nargs="?", default="")
    p_sid_check = sid_sub.add_parser("check", add_help=False)
    p_sid_check.add_argument("--from", dest="from_addr", default="")
    p_sid_check.add_argument("--label", default="")

    p_sgp = sales_sub.add_parser("gmail-permalink", add_help=False)
    p_sgp.add_argument("--from", dest="from_addr", default="")
    p_sgp.add_argument("--msgid", "--rfc822-msgid", dest="msgid", default="")

    p_srw = sales_sub.add_parser("reply-watch", add_help=False)
    p_srw.add_argument("rw_cmd", nargs="?", default="")

    p_acq = sub.add_parser(
        "acquisition", aliases=["acq"], help="顧客獲得ターゲット operations",
        add_help=False,
    )
    p_acq.add_argument("--help", "-h", action="store_true", dest="show_help")
    acq_sub = p_acq.add_subparsers(dest="acq_cmd", metavar="<subcmd>")
    p_acq_add = acq_sub.add_parser("add", add_help=False)
    p_acq_add.add_argument("title", nargs="?", default="")
    p_acq_add.add_argument("--description", "--desc", dest="description", default="")
    p_acq_add.add_argument("--assignee", default="")
    acq_sub.add_parser("list", aliases=["ls"], add_help=False).add_argument(
        "--json", action="store_true"
    )
    p_acq_status = acq_sub.add_parser("status", add_help=False)
    p_acq_status.add_argument("acq_id", nargs="?", default="")
    p_acq_status.add_argument("status", nargs="?", default="")
    p_acq_status.add_argument("--reason", default="")
    p_acq_status.add_argument("--acknowledge", action="store_true")
    for _iv in ("start", "done"):
        _p = acq_sub.add_parser(_iv, add_help=False)
        _p.add_argument("acq_id", nargs="?", default="")
        if _iv == "done":
            _p.add_argument("--reason", default="")
            _p.add_argument("--acknowledge", action="store_true")
    for _dv in ("delete", "cancel", "rm"):
        _p = acq_sub.add_parser(_dv, add_help=False)
        _p.add_argument("acq_id", nargs="?", default="")
        _p.add_argument("--reason", default="")
        _p.add_argument("--acknowledge", action="store_true")
    p_acq_al = acq_sub.add_parser("attack-list", add_help=False)
    p_acq_al.add_argument("acq_id", nargs="?", default="")
    p_acq_al.add_argument("title", nargs="?", default="")
    p_acq_al.add_argument("--phases", default="")
    p_acq_al.add_argument("--json", action="store_true")
    p_acq_als = acq_sub.add_parser("attack-lists", add_help=False)
    p_acq_als.add_argument("acq_id", nargs="?", default="")
    p_acq_als.add_argument("--json", action="store_true")
    p_acq_alf = acq_sub.add_parser("attack-list-fill", add_help=False)
    p_acq_alf.add_argument("doc_id", nargs="?", default="")
    p_acq_alf.add_argument("--account-phase", dest="account_phase", default="")
    p_acq_alf.add_argument("--assignee", default="")
    p_acq_alf.add_argument("--name-contains", dest="name_contains", default="")
    p_acq_alf.add_argument("--limit", default="")
    p_acq_alf.add_argument("--dry-run", dest="dry_run", action="store_true")
    p_acq_alf.add_argument("--json", action="store_true")
    p_acq_send = acq_sub.add_parser("attack-list-send", add_help=False)
    p_acq_send.add_argument("doc_id", nargs="?", default="")
    p_acq_send.add_argument("--subject", default="")
    p_acq_send.add_argument("--message", default="")
    p_acq_send.add_argument("--message-file", dest="message_file", default="")
    p_acq_send.add_argument("--from-phase", dest="from_phase", default="")
    p_acq_send.add_argument("--limit", default="")
    p_acq_send.add_argument("--confirm", action="store_true")
    p_acq_send.add_argument("--json", action="store_true")
    p_acq_sendrec = acq_sub.add_parser("attack-list-send-record", add_help=False)
    p_acq_sendrec.add_argument("doc_id", nargs="?", default="")
    p_acq_sendrec.add_argument("acc_id", nargs="?", default="")
    p_acq_sendrec.add_argument("--message-id", dest="message_id", default="")
    p_acq_sendrec.add_argument("--message", default="")
    p_acq_sendrec.add_argument("--message-file", dest="message_file", default="")
    p_acq_sendrec.add_argument("--url", default="")
    p_acq_sendrec.add_argument("--subject", default="")
    p_acq_sendrec.add_argument("--json", action="store_true")
    p_acq_await = acq_sub.add_parser("attack-list-awaiting-reply", add_help=False)
    p_acq_await.add_argument("doc_id", nargs="?", default="")
    p_acq_await.add_argument("--json", action="store_true")
    p_acq_reply = acq_sub.add_parser("attack-list-reply-record", add_help=False)
    p_acq_reply.add_argument("doc_id", nargs="?", default="")
    p_acq_reply.add_argument("acc_id", nargs="?", default="")
    p_acq_reply.add_argument("--message-id", dest="message_id", default="")
    p_acq_reply.add_argument("--url", default="")
    p_acq_reply.add_argument("--summary", default="")
    p_acq_reply.add_argument("--json", action="store_true")
    p_acq_promote = acq_sub.add_parser("attack-list-promote", add_help=False)
    p_acq_promote.add_argument("doc_id", nargs="?", default="")
    p_acq_promote.add_argument("acc_id", nargs="?", default="")
    p_acq_promote.add_argument("--title", default="")
    p_acq_promote.add_argument("--json", action="store_true")

    p_deadline = sub.add_parser(
        "deadline", help="職種横断で期日 到達/超過 の work item を surface",
        add_help=False,
    )
    p_deadline.add_argument("--help", "-h", action="store_true", dest="show_help")
    deadline_sub = p_deadline.add_subparsers(dest="deadline_cmd", metavar="<subcmd>")
    deadline_sub.add_parser("due", add_help=False).add_argument(
        "--json", action="store_true"
    )

    p_opp = sub.add_parser(
        "opportunity", aliases=["opp"], help="Sales opportunity operations",
        add_help=False,
    )
    p_opp.add_argument("--help", "-h", action="store_true", dest="show_help")
    opp_sub = p_opp.add_subparsers(dest="opp_cmd", metavar="<subcmd>")

    p_opp_add = opp_sub.add_parser("add", add_help=False)
    p_opp_add.add_argument("title", nargs="?", default="")
    p_opp_add.add_argument("--account", default="")
    p_opp_add.add_argument("--phase", default="")
    p_opp_add.add_argument("--goal", default="")
    p_opp_add.add_argument("--probability", default="")
    p_opp_add.add_argument("--deadline", default="")
    p_opp_add.add_argument("--ball", default="")

    opp_sub.add_parser("list", aliases=["ls"], add_help=False).add_argument(
        "--json", action="store_true"
    )

    p_opp_desc = opp_sub.add_parser("describe", aliases=["desc"], add_help=False)
    p_opp_desc.add_argument("opp_id", nargs="?", default="")
    p_opp_desc.add_argument("description", nargs="?", default="")

    p_opp_phase = opp_sub.add_parser("phase", add_help=False)
    p_opp_phase.add_argument("opp_id", nargs="?", default="")
    p_opp_phase.add_argument("phase", nargs="?", default="")
    p_opp_phase.add_argument("--note", default="")

    p_opp_activity = opp_sub.add_parser("activity", add_help=False)
    p_opp_activity.add_argument("opp_id", nargs="?", default="")
    p_opp_activity.add_argument("desc", nargs="?", default="")
    p_opp_activity.add_argument("--deadline", default="")
    p_opp_activity.add_argument("--ball", default="")
    p_opp_activity.add_argument("--reason", default="")
    p_opp_activity.add_argument("--outcome", default="")
    p_opp_activity.add_argument("--acknowledge", action="store_true")
    p_opp_activity.add_argument("--description", "--desc", dest="description", default="")

    p_opp_contract = opp_sub.add_parser("contract", add_help=False)
    p_opp_contract.add_argument("verb", nargs="?", default="")
    p_opp_contract.add_argument("a1", nargs="?", default="")
    p_opp_contract.add_argument("a2", nargs="?", default="")
    p_opp_contract.add_argument("--gating", action="store_true")
    p_opp_contract.add_argument("--ref", default="")
    p_opp_contract.add_argument("--date", default="")
    p_opp_contract.add_argument("--reason", default="")
    p_opp_contract.add_argument("--acknowledge", action="store_true")
    p_opp_contract.add_argument("--all", action="store_true")
    p_opp_contract.add_argument("--json", action="store_true")

    p_opp_delete = opp_sub.add_parser("delete", add_help=False)
    p_opp_delete.add_argument("opp_id", nargs="?", default="")
    p_opp_delete.add_argument("--reason", default="")
    p_opp_delete.add_argument("--acknowledge", action="store_true")

    p_opp_assign = opp_sub.add_parser("assign", add_help=False)
    p_opp_assign.add_argument("opp_id", nargs="?", default="")
    p_opp_assign.add_argument("assignee", nargs="?", default="")

    p_opp_amount = opp_sub.add_parser("amount", add_help=False)
    p_opp_amount.add_argument("opp_id", nargs="?", default="")
    p_opp_amount.add_argument("amount", nargs="?", default="")

    p_opp_deadline = opp_sub.add_parser("deadline", add_help=False)
    p_opp_deadline.add_argument("opp_id", nargs="?", default="")
    p_opp_deadline.add_argument("date", nargs="?", default="")
    p_opp_deadline.add_argument("--clear", action="store_true")

    p_opp_phase_prob = opp_sub.add_parser("phase-prob", add_help=False)
    p_opp_phase_prob.add_argument("phase", nargs="?", default="")
    p_opp_phase_prob.add_argument("prob", nargs="?", default="")

    p_opp_td = opp_sub.add_parser("transition-date", aliases=["td"], add_help=False)
    p_opp_td.add_argument("opp_id", nargs="?", default="")
    p_opp_td.add_argument("date", nargs="?", default="")
    p_opp_td.add_argument("--note", default="")
    p_opp_td.add_argument("--clear", action="store_true")

    p_opp_anchor = opp_sub.add_parser("anchor", add_help=False)
    p_opp_anchor.add_argument("opp_id", nargs="?", default="")
    p_opp_anchor.add_argument("work_item_id", nargs="?", default="")

    p_opp_judge = opp_sub.add_parser("judge", add_help=False)
    p_opp_judge.add_argument("opp_id", nargs="?", default="")
    p_opp_judge.add_argument("decision", nargs="?", default="")
    p_opp_judge.add_argument("arg", nargs="?", default="")
    p_opp_judge.add_argument("--note", default="")

    p_opp_rename = opp_sub.add_parser("rename", add_help=False)
    p_opp_rename.add_argument("opp_id", nargs="?", default="")
    p_opp_rename.add_argument("title", nargs="?", default="")

    opp_sub.add_parser("due", add_help=False).add_argument(
        "--json", action="store_true"
    )

    p_comm = sub.add_parser(
        "communication", aliases=["comm"], help="Sales communication (証跡) operations",
        add_help=False,
    )
    p_comm.add_argument("--help", "-h", action="store_true", dest="show_help")
    comm_sub = p_comm.add_subparsers(dest="comm_cmd", metavar="<subcmd>")

    p_comm_add = comm_sub.add_parser("add", add_help=False)
    p_comm_add.add_argument("target_id", nargs="?", default="")
    p_comm_add.add_argument("summary", nargs="?", default="")
    p_comm_add.add_argument("--direction", default="")
    p_comm_add.add_argument("--channel", default="")
    p_comm_add.add_argument("--source-ref", dest="source_ref", default="")
    p_comm_add.add_argument("--source-url", dest="source_url", default="")
    p_comm_add.add_argument("--body", default="")
    p_comm_add.add_argument("--occurred", default="")

    p_comm_list = comm_sub.add_parser("list", aliases=["ls"], add_help=False)
    p_comm_list.add_argument("target_id", nargs="?", default="")
    p_comm_list.add_argument("--json", action="store_true")

    p_comm_cancel = comm_sub.add_parser("cancel", add_help=False)
    p_comm_cancel.add_argument("comm_id", nargs="?", default="")
    p_comm_cancel.add_argument("--reason", default="")
    p_comm_cancel.add_argument("--acknowledge", action="store_true")

    p_comm_retarget = comm_sub.add_parser("retarget", add_help=False)
    p_comm_retarget.add_argument("comm_id", nargs="?", default="")
    p_comm_retarget.add_argument("new_target", nargs="?", default="")
    p_comm_retarget.add_argument("--reason", default="")

    p_mtg = sub.add_parser(
        "meeting", aliases=["mtg"], help="Sales meeting (面談) operations",
        add_help=False,
    )
    p_mtg.add_argument("--help", "-h", action="store_true", dest="show_help")
    mtg_sub = p_mtg.add_subparsers(dest="mtg_cmd", metavar="<subcmd>")

    p_mtg_sched = mtg_sub.add_parser("schedule", add_help=False)
    p_mtg_sched.add_argument("opp_id", nargs="?", default="")
    p_mtg_sched.add_argument("--at", default="")
    p_mtg_sched.add_argument("--end", default="")
    p_mtg_sched.add_argument("--location", default="")
    p_mtg_sched.add_argument("--event-id", dest="event_id", default="")
    p_mtg_sched.add_argument("--calendar-ns", dest="calendar_ns", default="")
    p_mtg_sched.add_argument("--calendar-account", dest="calendar_account", default="")
    p_mtg_sched.add_argument("--set-transition", dest="set_transition", action="store_true")

    p_mtg_resched = mtg_sub.add_parser("reschedule", add_help=False)
    p_mtg_resched.add_argument("mtg_id", nargs="?", default="")
    p_mtg_resched.add_argument("--at", default="")
    p_mtg_resched.add_argument("--end", default="")
    p_mtg_resched.add_argument("--event-id", dest="event_id", default="")
    p_mtg_resched.add_argument("--calendar-ns", dest="calendar_ns", default="")
    p_mtg_resched.add_argument("--calendar-account", dest="calendar_account", default="")
    p_mtg_resched.add_argument("--set-transition", dest="set_transition", action="store_true")

    p_mtg_end = mtg_sub.add_parser("end", add_help=False)
    p_mtg_end.add_argument("mtg_id", nargs="?", default="")

    p_mtg_cancel = mtg_sub.add_parser("cancel", add_help=False)
    p_mtg_cancel.add_argument("mtg_id", nargs="?", default="")
    p_mtg_cancel.add_argument("--reason", default="")
    p_mtg_cancel.add_argument("--acknowledge", action="store_true")

    p_mtg_list = mtg_sub.add_parser("list", aliases=["ls"], add_help=False)
    p_mtg_list.add_argument("opp_id", nargs="?", default="")
    p_mtg_list.add_argument("--json", action="store_true")

    p_mtg_ended = mtg_sub.add_parser("ended", add_help=False)
    p_mtg_ended.add_argument("--now", default="")
    p_mtg_ended.add_argument("--json", action="store_true")
    p_mtg_list_ended = mtg_sub.add_parser("list-ended", add_help=False)
    p_mtg_list_ended.add_argument("--now", default="")
    p_mtg_list_ended.add_argument("--json", action="store_true")

    p_phase = sub.add_parser(
        "phase", help="Sales phase funnel vocabulary", add_help=False,
    )
    p_phase.add_argument("--help", "-h", action="store_true", dest="show_help")
    phase_sub = p_phase.add_subparsers(dest="phase_cmd", metavar="<subcmd>")

    phase_sub.add_parser("list", add_help=False).add_argument(
        "--json", action="store_true"
    )
    p_phase_add = phase_sub.add_parser("add", add_help=False)
    p_phase_add.add_argument("funnel", nargs="?", default="")
    p_phase_add.add_argument("name", nargs="?", default="")
    p_phase_add.add_argument("--index", "--at", dest="index", default="")
    p_phase_rename = phase_sub.add_parser("rename", add_help=False)
    p_phase_rename.add_argument("funnel", nargs="?", default="")
    p_phase_rename.add_argument("old", nargs="?", default="")
    p_phase_rename.add_argument("new", nargs="?", default="")
    p_phase_move = phase_sub.add_parser("move", add_help=False)
    p_phase_move.add_argument("funnel", nargs="?", default="")
    p_phase_move.add_argument("name", nargs="?", default="")
    p_phase_move.add_argument("index", nargs="?", default="")
    p_phase_remove = phase_sub.add_parser(
        "remove", aliases=["delete", "rm"], add_help=False
    )
    p_phase_remove.add_argument("funnel", nargs="?", default="")
    p_phase_remove.add_argument("name", nargs="?", default="")

    p_watch = sub.add_parser(
        "watch", help="Arm/inspect reply watches on work items", add_help=False,
    )
    p_watch.add_argument("--help", "-h", action="store_true", dest="show_help")
    watch_sub = p_watch.add_subparsers(dest="watch_cmd", metavar="<subcmd>")

    p_watch_set = watch_sub.add_parser("set", add_help=False)
    p_watch_set.add_argument("wi_id", nargs="?", default="")
    p_watch_set.add_argument("--channel", default="")
    p_watch_set.add_argument("--thread", default="")
    p_watch_set.add_argument("--cadence", default="")
    p_watch_list = watch_sub.add_parser("list", aliases=["ls"], add_help=False)
    p_watch_list.add_argument("--json", action="store_true")
    p_watch_list.add_argument("--awaiting", action="store_true")
    p_watch_clear = watch_sub.add_parser("clear", add_help=False)
    p_watch_clear.add_argument("wi_id", nargs="?", default="")

    p_sync = sub.add_parser("sync", help="Auto-sync recent git commits", add_help=False)
    p_sync.add_argument("--help", "-h", action="store_true", dest="show_help")

    p_task = sub.add_parser("task", help="Task operations", add_help=False)
    p_task.add_argument("--help", "-h", action="store_true", dest="show_help")
    task_sub = p_task.add_subparsers(dest="task_cmd", metavar="<subcmd>")

    p_task_add = task_sub.add_parser("add", add_help=False)
    p_task_add.add_argument("description", nargs="?", default=None)
    p_task_add.add_argument("-m", "--ms", dest="ms_id", default=None)
    p_task_add.add_argument("-t", "--type", dest="entry_type", default=None)
    p_task_add.add_argument("-d", "--detail", default=None)
    p_task_add.add_argument("--from", dest="requested_by", default=None)
    p_task_add.add_argument("--priority", default=None,
                            choices=_PRIORITY_CHOICES)
    p_task_add.add_argument("--untriaged", action="store_true",
                            dest="allow_untriaged")
    p_task_add.add_argument("--motivation", "--why", dest="motivation", default=None)
    p_task_add.add_argument(
        "--acceptance-criteria", "--ac", dest="acceptance_criteria", default=None
    )
    p_task_add.add_argument("--deadline", "--due", dest="deadline", default=None)

    p_task_done = task_sub.add_parser("done", add_help=False)
    p_task_done.add_argument("entry_id", nargs="?", default="")
    p_task_done.add_argument("-p", "--progress", default="")
    p_task_done.add_argument("-r", "--reason", default=None)
    p_task_done.add_argument("--outcome", default="")
    p_task_done.add_argument("--acknowledge", action="store_true")
    p_task_done.add_argument("--decided-by", dest="decided_by", default="")
    p_task_done.add_argument("--evidence", dest="evidence", action="append", default=None)
    p_task_done.add_argument("--ac-verdict", dest="ac_verdicts",
                             action="append", default=[])
    p_task_done.add_argument("--ac-waive", dest="ac_waive", default="")

    p_task_list = task_sub.add_parser("list", aliases=["ls"], add_help=False)
    p_task_list.add_argument("-m", "--ms", dest="ms_id", default="")
    p_task_list.add_argument("--json", action="store_true")
    p_task_list.add_argument("--all", "-a", action="store_true")
    p_task_list.add_argument("--type", "-t", dest="type_filter", default="")

    p_task_next = task_sub.add_parser("next", add_help=False)
    p_task_next.add_argument("-m", "--ms", dest="ms_id", default="")
    p_task_next.add_argument("--json", action="store_true")

    p_task_show = task_sub.add_parser("show", add_help=False)
    p_task_show.add_argument("entry_id", nargs="?", default="")
    p_task_show.add_argument("--json", action="store_true")

    p_task_detail = task_sub.add_parser("detail", add_help=False)
    p_task_detail.add_argument("entry_id", nargs="?", default="")
    p_task_detail.add_argument("detail_text", nargs="?", default="")

    p_task_update = task_sub.add_parser("update", add_help=False)
    p_task_update.add_argument("entry_id", nargs="?", default="")
    p_task_update.add_argument("--json", action="store_true")
    p_task_update.add_argument("--description", default="")
    p_task_update.add_argument("--status", default="")
    p_task_update.add_argument("-d", "--detail", default="")
    p_task_update.add_argument("-m", "--ms", dest="ms_id", default="")
    p_task_update.add_argument("--motivation", "--why", dest="motivation", default="")
    p_task_update.add_argument(
        "--acceptance-criteria", "--ac", dest="acceptance_criteria", default=""
    )
    p_task_update.add_argument("--behavior", default="")
    p_task_update.add_argument("--priority", "-p", default="",
                               choices=_PRIORITY_CHOICES)
    p_task_update.add_argument("--deadline", "--due", dest="deadline", default="")

    p_task_cancel = task_sub.add_parser("cancel", add_help=False)
    p_task_cancel.add_argument("entry_id", nargs="?", default="")
    p_task_cancel.add_argument("-r", "--reason", default="")
    p_task_cancel.add_argument("--acknowledge", action="store_true")

    p_task_delete = task_sub.add_parser("delete", add_help=False)
    p_task_delete.add_argument("entry_id", nargs="?", default="")
    p_task_delete.add_argument("--json", action="store_true")

    p_ms = sub.add_parser("milestone", aliases=["ms"], help="Milestone operations", add_help=False)
    p_ms.add_argument("--help", "-h", action="store_true", dest="show_help")
    ms_sub = p_ms.add_subparsers(dest="ms_cmd", metavar="<subcmd>")

    p_ms_add = ms_sub.add_parser("add", add_help=False)
    p_ms_add.add_argument("title", nargs="?", default="")
    p_ms_add.add_argument("-d", dest="target_date", default="")
    p_ms_add.add_argument(
        "--description", "--desc", dest="description", default=""
    )
    p_ms_add.add_argument("--priority", default="",
                          choices=_PRIORITY_CHOICES)
    p_ms_add.add_argument("--untriaged", action="store_true",
                          dest="allow_untriaged")
    p_ms_add.add_argument("--objective", default="")
    p_ms_add.add_argument(
        "--acceptance-criteria", "--ac", dest="acceptance_criteria", default=""
    )
    p_ms_add.add_argument("--owner", default="")
    p_ms_add.add_argument("--assignee", default="")

    p_ms_list = ms_sub.add_parser("list", aliases=["ls"], add_help=False)
    p_ms_list.add_argument("--json", action="store_true")
    p_ms_list.add_argument("--all", "-a", action="store_true")
    p_ms_list.add_argument("--ms", action="append", default=[])

    p_ms_start = ms_sub.add_parser("start", add_help=False)
    p_ms_start.add_argument("ms_id", nargs="?", default="")
    p_ms_start.add_argument("--no-branch", dest="no_branch", action="store_true")
    p_ms_start.add_argument("--no-assignee", dest="no_assignee", action="store_true")

    p_ms_done = ms_sub.add_parser("done", aliases=["close"], add_help=False)
    p_ms_done.add_argument("ms_id", nargs="?", default="")
    p_ms_done.add_argument("-r", "--reason", default=None)
    p_ms_done.add_argument("--acknowledge", action="store_true")

    p_ms_join = ms_sub.add_parser("join", add_help=False)
    p_ms_join.add_argument("ms_id", nargs="?", default="")
    p_ms_join.add_argument("--checkout", dest="checkout", action="store_true")

    p_ms_observe = ms_sub.add_parser("observe", add_help=False)
    p_ms_observe.add_argument("ms_id", nargs="?", default="")
    p_ms_observe.add_argument("-r", "--reason", default=None)
    p_ms_observe.add_argument("--acknowledge", action="store_true")

    p_ms_show = ms_sub.add_parser("show", add_help=False)
    p_ms_show.add_argument("ms_id", nargs="?", default="")
    p_ms_show.add_argument("--json", action="store_true")

    p_ms_update = ms_sub.add_parser("update", add_help=False)
    p_ms_update.add_argument("ms_id", nargs="?", default="")
    p_ms_update.add_argument("--json", action="store_true")
    p_ms_update.add_argument("--title", default="")
    p_ms_update.add_argument("-p", "--progress", default="")
    p_ms_update.add_argument("--target-date", dest="target_date", default="")
    p_ms_update.add_argument("--status", default="")
    p_ms_update.add_argument(
        "--description", "--desc", dest="description", default=""
    )
    p_ms_update.add_argument("--priority", default="",
                             choices=_PRIORITY_CHOICES)
    p_ms_update.add_argument("--objective", default="")
    p_ms_update.add_argument(
        "--acceptance-criteria", "--ac", dest="acceptance_criteria", default=""
    )
    p_ms_update.add_argument("--owner", default="")
    p_ms_update.add_argument("--assignee", default="")
    p_ms_update.add_argument("-r", "--reason", default="")

    p_ms_graph = ms_sub.add_parser("graph", add_help=False)
    p_ms_graph.add_argument("--json", action="store_true")

    p_ms_workspace = ms_sub.add_parser("workspace", add_help=False)
    p_ms_workspace.add_argument("ms_id", nargs="?", default="")
    p_ms_workspace.add_argument("--executor", default="")
    p_ms_workspace.add_argument("--workspace", "--dir", dest="workspace", default="")
    p_ms_workspace.add_argument("--clear", action="store_true")
    p_ms_workspace.add_argument("--no-git", dest="no_git", action="store_true")
    p_ms_workspace.add_argument("--json", action="store_true")

    p_ms_wscleanup = ms_sub.add_parser("workspace-cleanup", add_help=False)
    p_ms_wscleanup.add_argument("ms_id", nargs="?", default="")
    p_ms_wscleanup.add_argument("--merge-to", dest="merge_to", default="")
    p_ms_wscleanup.add_argument("--json", action="store_true")

    p_ms_purge = ms_sub.add_parser("purge", add_help=False)
    p_ms_purge.add_argument("ms_id", nargs="?", default="")
    p_ms_purge.add_argument("-r", "--reason", default="")
    p_ms_purge.add_argument("--index", default="")
    p_ms_purge.add_argument("--json", action="store_true")

    p_doc = sub.add_parser("doc", aliases=["document"], help="Document operations", add_help=False)
    p_doc.add_argument("--help", "-h", action="store_true", dest="show_help")
    doc_sub = p_doc.add_subparsers(dest="doc_cmd", metavar="<subcmd>")

    p_doc_add = doc_sub.add_parser("add", add_help=False)
    p_doc_add.add_argument("title", nargs="?", default="")
    p_doc_add.add_argument("--id", dest="doc_id", default="")
    p_doc_add.add_argument("--scope", "-s", dest="scope", default="")
    p_doc_add.add_argument("--ms", dest="doc_ms", default="")
    p_doc_add.add_argument("--op", dest="doc_op", default="")
    p_doc_add.add_argument("--json", action="store_true")
    p_doc_add.add_argument("--content", default="")
    p_doc_add.add_argument("--stdin", action="store_true")
    p_doc_add.add_argument("--bus-origin", dest="bus_origin",
                           action="store_true")

    p_doc_list = doc_sub.add_parser("list", aliases=["ls"], add_help=False)
    p_doc_list.add_argument("--json", action="store_true")
    p_doc_list.add_argument("--scope", "-s", dest="scope", default="")
    p_doc_list.add_argument("--ms", dest="doc_ms", default="")
    p_doc_list.add_argument("--op", dest="doc_op", default="")
    p_doc_list.add_argument("--trek", dest="doc_trek", default="")
    p_doc_list.add_argument(
        "--target", dest="doc_target", default="",
        help="filter docs by Target id, or 'root' for the project-wide rollup "
             "(child-Target docs + project-level docs)")

    p_doc_show = doc_sub.add_parser("show", aliases=["get"], add_help=False)
    p_doc_show.add_argument("doc_id", nargs="?", default="")
    p_doc_show.add_argument("--json", action="store_true")

    p_doc_update = doc_sub.add_parser("update", add_help=False)
    p_doc_update.add_argument("doc_id", nargs="?", default="")
    p_doc_update.add_argument("--content", default="")
    p_doc_update.add_argument("--title", default="")
    p_doc_update.add_argument("--scope", "-s", dest="scope", default="")
    p_doc_update.add_argument("--ms", dest="doc_ms", default="")
    p_doc_update.add_argument("--op", dest="doc_op", default="")
    p_doc_update.add_argument("--target", dest="doc_target", default=None)
    p_doc_update.add_argument("--json", action="store_true")
    p_doc_update.add_argument("--stdin", action="store_true")
    p_doc_update.add_argument("--bus-origin", dest="bus_origin",
                              action="store_true")

    p_doc_delete = doc_sub.add_parser("delete", aliases=["rm"], add_help=False)
    p_doc_delete.add_argument("doc_id", nargs="?", default="")
    p_doc_delete.add_argument("--json", action="store_true")

    p_doc_table = doc_sub.add_parser("table", add_help=False)
    p_doc_table.add_argument("table_cmd", nargs="?", default="")
    p_doc_table.add_argument("rest", nargs="*")
    p_doc_table.add_argument("--columns", default="")
    p_doc_table.add_argument("--cells", default="")
    p_doc_table.add_argument("--title", default="")
    p_doc_table.add_argument("--value", dest="cell_value", default=None)
    p_doc_table.add_argument("--scope", "-s", dest="scope", default="")
    p_doc_table.add_argument("--ms", dest="doc_ms", default="")
    p_doc_table.add_argument("--op", dest="doc_op", default="")
    p_doc_table.add_argument("--target", dest="doc_target", default="")
    p_doc_table.add_argument("--id", dest="table_doc_id", default="")
    p_doc_table.add_argument("--json", action="store_true")

    p_note = sub.add_parser("note", help="Session note operations", add_help=False)
    p_note.add_argument("text_or_sub", nargs="?", default="")
    p_note.add_argument("--context", default="")
    p_note.add_argument("--json", action="store_true")
    p_note.add_argument("--bus-origin", dest="bus_origin",
                        action="store_true")
    p_note.add_argument("--yes", "-y", "--confirm", dest="assume_yes",
                        action="store_true")
    p_note.add_argument("--include-other-sessions", dest="note_all",
                        action="store_true")
    p_note.add_argument("--all", dest="note_list_all", action="store_true")
    p_note.add_argument("--since-days", dest="since_days", default="")
    p_note.add_argument("--limit", dest="limit", default="")
    p_note.add_argument("--include-untagged", dest="include_untagged",
                        action="store_true")
    p_note.add_argument("--since-min", dest="since_min", default="")
    p_note.add_argument("--help", "-h", action="store_true", dest="show_help")

    p_tool = sub.add_parser("tool", aliases=["tools"],
                            help="Declare / read the project's tool ledger",
                            add_help=False)
    p_tool.add_argument("tool_cmd", nargs="?", default="")
    p_tool.add_argument("name", nargs="?", default="")
    p_tool.add_argument("--purpose", default="")
    p_tool.add_argument("--effect", default="")
    p_tool.add_argument("--record", dest="record", default="")
    p_tool.add_argument("--no-record", dest="no_record", default="")
    p_tool.add_argument("--grain", default="")
    p_tool.add_argument("--summary", default="")
    p_tool.add_argument("--target", default="")
    p_tool.add_argument("--url", default="")
    p_tool.add_argument("--no-ledger-check", dest="no_ledger_check",
                        action="store_true")
    p_tool.add_argument("--undecided", action="store_true")
    p_tool.add_argument("--clear", action="store_true")
    p_tool.add_argument("--json", action="store_true")
    p_tool.add_argument("--help", "-h", action="store_true", dest="show_help")

    p_decision = sub.add_parser("decision", help="Record an AI decision to the decision arm",
                                add_help=False)
    p_decision.add_argument("decision_cmd", nargs="?", default="")
    p_decision.add_argument("ref", nargs="?", default="")
    p_decision.add_argument("--file", action="append", default=[])
    p_decision.add_argument("--supersedes", default="")
    p_decision.add_argument("--what", default="")
    p_decision.add_argument("--kind", default="")
    p_decision.add_argument("--rationale", "--reason", dest="rationale", default="")
    p_decision.add_argument("--decided-by", dest="decided_by", default="")
    p_decision.add_argument("--evidence", action="append", default=[])
    p_decision.add_argument("--related-task", dest="related_task", default="")
    p_decision.add_argument("--related-target", dest="related_target", default="")
    p_decision.add_argument("--limit", default="")
    p_decision.add_argument("--session", default="")
    p_decision.add_argument("--target", default="")
    p_decision.add_argument("--json", action="store_true")
    p_decision.add_argument("--help", "-h", action="store_true", dest="show_help")

    p_scenario = sub.add_parser("scenario",
                                help="Scenario asset operations (run/save/list)",
                                add_help=False)
    p_scenario.add_argument("scenario_cmd", nargs="?", default="")
    p_scenario.add_argument("path", nargs="?", default="")
    p_scenario.add_argument("-m", "--ms", dest="ms", default="")
    p_scenario.add_argument("--attainment", action="store_true")
    p_scenario.add_argument("--json", action="store_true")
    p_scenario.add_argument("--help", "-h", action="store_true", dest="show_help")

    p_trigger = sub.add_parser("trigger", help="Trigger queue operations", add_help=False)
    p_trigger.add_argument("--help", "-h", action="store_true", dest="show_help")
    trigger_sub = p_trigger.add_subparsers(dest="trigger_cmd", metavar="<subcmd>")

    p_trig_fire = trigger_sub.add_parser("fire", add_help=False)
    p_trig_fire.add_argument("name", nargs="?", default="")
    p_trig_fire.add_argument("message", nargs="?", default="")

    trigger_sub.add_parser("check", add_help=False)

    p_trig_clear = trigger_sub.add_parser("clear", add_help=False)
    p_trig_clear.add_argument("name", nargs="?", default="")

    p_recap = sub.add_parser("recap", help="What progressed in a period",
                             add_help=False)
    p_recap.add_argument("--help", "-h", action="store_true", dest="show_help")
    recap_sub = p_recap.add_subparsers(dest="recap_cmd")

    p_recap_targets = recap_sub.add_parser("targets", add_help=False)
    p_recap_targets.add_argument("--project", dest="recap_project", default="")
    p_recap_targets.add_argument("--since", dest="recap_since", default="")
    p_recap_targets.add_argument("--from", dest="from_date", default="")
    p_recap_targets.add_argument("--to", dest="to_date", default="")
    p_recap_targets.add_argument("--evidence", dest="recap_evidence", default="")
    p_recap_targets.add_argument("--limit", default="")
    p_recap_targets.add_argument("--json", action="store_true")
    p_recap_targets.add_argument("--help", "-h", action="store_true", dest="show_help")

    p_recap_projects = recap_sub.add_parser("projects", add_help=False)
    p_recap_projects.add_argument("--project", dest="recap_project", default="")
    p_recap_projects.add_argument("--since", dest="recap_since", default="")
    p_recap_projects.add_argument("--from", dest="from_date", default="")
    p_recap_projects.add_argument("--to", dest="to_date", default="")
    p_recap_projects.add_argument("--limit", default="")
    p_recap_projects.add_argument("--json", action="store_true")
    p_recap_projects.add_argument("--help", "-h", action="store_true", dest="show_help")

    p_search = sub.add_parser("search", help="Unified search", add_help=False)
    p_search.add_argument("query", nargs="?", default="")
    p_search.add_argument("-m", "--ms", dest="ms_id", default="")
    p_search.add_argument("-o", "--op", dest="op_id", default="")
    p_search.add_argument("--id", dest="entry_id", default="")
    p_search.add_argument("--scope", default="")
    p_search.add_argument("--assignee", default="")
    p_search.add_argument("--owner", default="")
    p_search.add_argument("--from", dest="from_date", default="")
    p_search.add_argument("--to", dest="to_date", default="")
    p_search.add_argument("--type", default="")
    p_search.add_argument("--status", default="")
    p_search.add_argument("--priority", default="")
    p_search.add_argument("--limit", default="")
    p_search.add_argument("--offset", default="")
    p_search.add_argument("--json", action="store_true")
    p_search.add_argument("--help", "-h", action="store_true", dest="show_help")

    p_cycle = sub.add_parser("cycle", help="Cycle status", add_help=False)
    p_cycle.add_argument("--help", "-h", action="store_true", dest="show_help")
    cycle_sub = p_cycle.add_subparsers(dest="cycle_cmd", metavar="<subcmd>")
    p_cycle_status = cycle_sub.add_parser("status", add_help=False)
    p_cycle_status.add_argument("--json", action="store_true")

    p_push = sub.add_parser("push", help="Push log", add_help=False)
    p_push.add_argument("--help", "-h", action="store_true", dest="show_help")
    push_sub = p_push.add_subparsers(dest="push_cmd", metavar="<subcmd>")

    p_push_record = push_sub.add_parser("record", add_help=False)
    p_push_record.add_argument("--prepare", action="store_true")
    p_push_record.add_argument("--finalize", action="store_true")
    p_push_record.add_argument("--from", dest="from_hash", default="")
    p_push_record.add_argument("--to", dest="to_hash", default="")
    p_push_record.add_argument("--branch", default="")
    p_push_record.add_argument("--desc", default="")
    p_push_record.add_argument("-m", "--ms", dest="ms_id", default="")

    p_push_list = push_sub.add_parser("list", add_help=False)
    p_push_list.add_argument("--json", action="store_true")

    p_deploy = sub.add_parser("deploy", help="Deploy log", add_help=False)
    p_deploy.add_argument("--help", "-h", action="store_true", dest="show_help")
    deploy_sub = p_deploy.add_subparsers(dest="deploy_cmd", metavar="<subcmd>")

    p_dep_record = deploy_sub.add_parser("record", add_help=False)
    p_dep_record.add_argument("--prepare", action="store_true")
    p_dep_record.add_argument("--finalize", action="store_true")
    p_dep_record.add_argument("--revision", default="")
    p_dep_record.add_argument("--semver", default="")
    p_dep_record.add_argument("--desc", default="")
    p_dep_record.add_argument("--hash", dest="hash", default="")
    p_dep_record.add_argument("--date", default="")
    p_dep_record.add_argument("--insert-before", dest="insert_before", default="")
    p_dep_record.add_argument("--type", default="")
    p_dep_record.add_argument("--env", default="")

    p_dep_list = deploy_sub.add_parser("list", add_help=False)
    p_dep_list.add_argument("--env", default="")
    p_dep_list.add_argument("--json", action="store_true")

    p_entry = sub.add_parser("entry", help="Entry operations", add_help=False)
    p_entry.add_argument("--help", "-h", action="store_true", dest="show_help")
    entry_sub = p_entry.add_subparsers(dest="entry_cmd", metavar="<subcmd>")
    p_entry_move = entry_sub.add_parser("move", add_help=False)
    p_entry_move.add_argument("entry_id", nargs="?", default="")
    p_entry_move.add_argument("-t", "--task", dest="task_id", default="")
    p_entry_move.add_argument("-m", "--ms", dest="ms_id", default="")

    p_entry_purge = entry_sub.add_parser("purge", add_help=False)
    p_entry_purge.add_argument("entry_id", nargs="?", default="")
    p_entry_purge.add_argument("-r", "--reason", default="")
    p_entry_purge.add_argument("--index", default="")
    p_entry_purge.add_argument("--json", action="store_true")

    p_op = sub.add_parser(
        "operation", help="Operation operations (purge, envelope verify)",
        add_help=False,
    )
    p_op.add_argument("--help", "-h", action="store_true", dest="show_help")
    op_sub = p_op.add_subparsers(dest="op_cmd", metavar="<subcmd>")
    p_op_purge = op_sub.add_parser("purge", add_help=False)
    p_op_purge.add_argument("op_id", nargs="?", default="")
    p_op_purge.add_argument("-r", "--reason", default="")
    p_op_purge.add_argument("--index", default="")
    p_op_purge.add_argument("--json", action="store_true")

    p_op_envelope = op_sub.add_parser("envelope", add_help=False)
    p_op_envelope_sub = p_op_envelope.add_subparsers(
        dest="op_envelope_cmd", metavar="<subcmd>"
    )
    p_op_envelope_verify = p_op_envelope_sub.add_parser("verify", add_help=False)
    p_op_envelope_verify.add_argument("op_id", nargs="?", default="")
    p_op_envelope_verify.add_argument("action", nargs="?", default="")
    p_op_envelope_verify.add_argument("--json", action="store_true")


    p_trek_removed = sub.add_parser("trek", add_help=False)
    p_trek_removed.add_argument("rest", nargs=argparse.REMAINDER)

    sub.add_parser("doctor", add_help=False)
    p_view = sub.add_parser("view", add_help=False)
    p_view.add_argument("--port", default="")
    p_view.add_argument("--no-open", dest="view_no_open", action="store_true")
    p_view.add_argument("--host", default="")
    p_view.add_argument("--expose", dest="view_expose", action="store_true")
    p_view.add_argument("--json", action="store_true")
    p_view.add_argument("--no-reuse", dest="view_no_reuse", action="store_true")
    p_view.add_argument("--idle-timeout", dest="view_idle_timeout", default="")
    p_project = sub.add_parser("project", add_help=False)
    p_project.add_argument("--help", "-h", action="store_true", dest="show_help")
    project_sub = p_project.add_subparsers(dest="project_cmd", metavar="<subcmd>")
    project_sub.add_parser("archive", add_help=False)
    project_sub.add_parser("unarchive", add_help=False)
    project_sub.add_parser("dump", add_help=False)

    p_skill = sub.add_parser("skill", help="Skill operations", add_help=False)
    p_skill.add_argument("--help", "-h", action="store_true", dest="show_help")
    skill_sub = p_skill.add_subparsers(dest="skill_cmd", metavar="<subcmd>")
    p_skill_install = skill_sub.add_parser("install", add_help=False)
    p_skill_install.add_argument("--force", action="store_true")
    p_skill_install.add_argument("--adopt", action="store_true")
    p_skill_install.add_argument("--dry-run", action="store_true", dest="dry_run")
    p_skill_install.add_argument("--prune", action="store_true")
    p_skill_install.add_argument("--json", action="store_true")
    p_skill_install.add_argument("--target", choices=("claude", "codex", "both"), default="")
    p_skill_install.add_argument("--name", default="")
    p_skill_install.add_argument("--settings-path", dest="settings_path", default="")

    p_session = sub.add_parser("session", help="Session id / lifecycle", add_help=False)
    p_session.add_argument("--help", "-h", action="store_true", dest="show_help")
    session_sub = p_session.add_subparsers(dest="session_cmd", metavar="<subcmd>")
    session_sub.add_parser("id", add_help=False)

    p_session_focus = session_sub.add_parser("focus", add_help=False)
    p_session_focus.add_argument("text", nargs="?", default="")
    p_session_focus.add_argument("--clear", action="store_true",
                                  help="Clear current intent text")
    p_session_focus.add_argument("--show", action="store_true",
                                  help="Show current intent (read-only)")
    p_session_focus.add_argument("--json", action="store_true")

    p_session_attention = session_sub.add_parser("attention", add_help=False)
    p_session_attention.add_argument("--set", dest="attention_set",
                                      choices=["true", "false"], default="")
    p_session_attention.add_argument("--json", action="store_true")

    p_session_working = session_sub.add_parser("working", add_help=False)
    p_session_working.add_argument("--target", dest="working_target", default="")
    p_session_working.add_argument("--title", dest="working_title", default="")
    p_session_working.add_argument("--show", action="store_true",
                                    help="Show current working_target (read-only)")
    p_session_working.add_argument("--clear", action="store_true",
                                    help="Clear the declared working_target")
    p_session_working.add_argument("--json", action="store_true")

    p_session_end = session_sub.add_parser("end", add_help=False)
    p_session_end.add_argument("--summary", default="")
    p_session_end.add_argument("--session-id", dest="session_id", default="")
    p_session_end.add_argument("--bus-origin", dest="bus_origin",
                                action="store_true",
                                help="Refuse the write (poisoning defense, e-1293)")
    p_session_end.add_argument("--json", action="store_true")

    p_session_rescue = session_sub.add_parser("rescue", add_help=False)
    p_session_rescue.add_argument("--json", action="store_true")

    p_session_fork = session_sub.add_parser("fork", add_help=False)
    p_session_fork.add_argument("ms_id_or_list", nargs="?", default="",
                                 help="Target ms-id, or literal 'list' / 'cleanup'")
    p_session_fork.add_argument("fork_path", nargs="?", default="",
                                 help="With 'cleanup': the worktree path to remove")
    p_session_fork.add_argument("--force", action="store_true")
    p_session_fork.add_argument("--json", action="store_true")

    p_session_log = session_sub.add_parser("log", add_help=False)
    p_session_log_sub = p_session_log.add_subparsers(
        dest="session_log_cmd", metavar="<list|handoff|show>"
    )
    p_session_log_list = p_session_log_sub.add_parser(
        "list", aliases=["ls"], add_help=False
    )
    p_session_log_list.add_argument("--limit", default="0")
    p_session_log_list.add_argument("--json", action="store_true")
    p_session_log_handoff = p_session_log_sub.add_parser(
        "handoff", add_help=False)
    p_session_log_handoff.add_argument("--json", action="store_true")
    p_session_log_show = p_session_log_sub.add_parser(
        "show", aliases=["get"], add_help=False
    )
    p_session_log_show.add_argument("session_id", nargs="?", default="")
    p_session_log_show.add_argument("--json", action="store_true")

    p_profile = sub.add_parser(
        "profile",
        help="Beacon profile management (e-1461)",
        add_help=False,
    )
    p_profile.add_argument("--help", "-h", action="store_true", dest="show_help")
    profile_sub = p_profile.add_subparsers(dest="profile_cmd", metavar="<subcmd>")
    p_profile_list = profile_sub.add_parser("list", add_help=False)
    p_profile_list.add_argument("--json", action="store_true")

    p_sessions = sub.add_parser(
        "sessions",
        help="Cross-project session directory (e-1587)",
        add_help=False,
    )
    p_sessions.add_argument("--help", "-h", action="store_true", dest="show_help")
    p_sessions.add_argument("list_arg", nargs="?", default="")
    p_sessions.add_argument("--live", action="store_true")
    p_sessions.add_argument("--healthy", action="store_true")
    p_sessions.add_argument("--since-min", dest="since_min", default="5")
    p_sessions.add_argument("--machine", default="")
    p_sessions.add_argument("--agent", default="")
    p_sessions.add_argument("--json", action="store_true")

    p_channel = sub.add_parser("channel", help="Claude Code Channel install", add_help=False)
    p_channel.add_argument("--help", "-h", action="store_true", dest="show_help")
    channel_sub = p_channel.add_subparsers(dest="channel_cmd", metavar="<subcmd>")
    channel_sub.add_parser("install", add_help=False)

    p_deliverable = sub.add_parser(
        "deliverable", aliases=["deliverables"], add_help=False,
        help="Project's produced-value (deliverable) projection",
    )
    p_deliverable.add_argument("--help", "-h", action="store_true",
                               dest="show_help")
    deliverable_sub = p_deliverable.add_subparsers(
        dest="deliverable_cmd", metavar="<subcmd>")
    p_deliverable_list = deliverable_sub.add_parser(
        "list", aliases=["ls"], add_help=False)
    p_deliverable_list.add_argument(
        "--resolve", action="store_true", dest="deliverable_resolve")
    p_deliverable_list.add_argument("--json", action="store_true")

    p_retro = sub.add_parser(
        "retro", help="Weekly retrospective (prepare/save/done)", add_help=False,
    )
    p_retro.add_argument("--help", "-h", action="store_true", dest="show_help")
    p_retro.add_argument("--prepare", action="store_true", dest="retro_prepare_flag")
    p_retro.add_argument("--catch-up", action="store_true", dest="retro_catch_up")
    p_retro.add_argument("--since", default="")
    p_retro.add_argument("--until", default="")
    retro_sub = p_retro.add_subparsers(dest="retro_cmd", metavar="<subcmd>")
    p_retro_save = retro_sub.add_parser("save", add_help=False)
    p_retro_save.add_argument("--week", default="")
    p_retro_save.add_argument("--content", default="")
    p_retro_save.add_argument("--stdin", action="store_true")
    p_retro_save.add_argument("--json", action="store_true")
    retro_sub.add_parser("done", add_help=False)

    p_stop = sub.add_parser("stop", help="Broadcast STOP signal (Andon cord)", add_help=False)
    p_stop.add_argument("--help", "-h", action="store_true", dest="show_help")
    stop_sub = p_stop.add_subparsers(dest="stop_cmd", metavar="<subcmd>")
    p_stop_scoped = stop_sub.add_parser("scoped", add_help=False)
    p_stop_scoped.add_argument("--target", default="")
    p_stop_scoped.add_argument("--reason", default="")
    p_stop_scoped.add_argument("--reason-kind", dest="reason_kind", default="")
    p_stop_scoped.add_argument("--machine-reason", dest="machine_reason", default="")
    p_stop_scoped.add_argument("--json", action="store_true")
    p_stop_global = stop_sub.add_parser("global", add_help=False)
    p_stop_global.add_argument("--reason", default="")
    p_stop_global.add_argument("--reason-kind", dest="reason_kind", default="")
    p_stop_global.add_argument("--machine-reason", dest="machine_reason", default="")
    p_stop_global.add_argument("--json", action="store_true")
    p_stop_status = stop_sub.add_parser("status", add_help=False)
    p_stop_status.add_argument("--json", action="store_true")

    p_resume = sub.add_parser("resume", help="Clear a STOP signal", add_help=False)
    p_resume.add_argument("--help", "-h", action="store_true", dest="show_help")
    resume_sub = p_resume.add_subparsers(dest="resume_cmd", metavar="<subcmd>")
    p_resume_scoped = resume_sub.add_parser("scoped", add_help=False)
    p_resume_scoped.add_argument("--target", default="")
    p_resume_scoped.add_argument("--reason", default="")
    p_resume_scoped.add_argument("--json", action="store_true")
    p_resume_global = resume_sub.add_parser("global", add_help=False)
    p_resume_global.add_argument("--reason", default="")
    p_resume_global.add_argument("--json", action="store_true")

    p_rollback = sub.add_parser(
        "rollback", help="Safe-boundary rollback (e-1647)", add_help=False,
    )
    p_rollback.add_argument("--help", "-h", action="store_true", dest="show_help")
    p_rollback.add_argument("--commits", default="0")
    p_rollback.add_argument("--reason", default="")
    p_rollback.add_argument("--dry-run", dest="dry_run", action="store_true")
    p_rollback.add_argument(
        "--no-record", dest="no_record", action="store_true",
    )
    p_rollback.add_argument("--json", action="store_true")

    p_claim = sub.add_parser("claim", help="Claim primitives", add_help=False)
    p_claim.add_argument("--help", "-h", action="store_true", dest="show_help")
    claim_sub = p_claim.add_subparsers(dest="claim_cmd", metavar="<subcmd>")
    for _cs in ("request", "handoff", "post"):
        _pc = claim_sub.add_parser(_cs, add_help=False)
        _pc.add_argument("--target", default="")
        _pc.add_argument("--intent", default="")
        _pc.add_argument("--to", default="")
        _pc.add_argument("--expires-at", dest="expires_at", default="")
        _pc.add_argument("--json", action="store_true")
    p_claim_respond = claim_sub.add_parser("respond", add_help=False)
    p_claim_respond.add_argument("claim_id", nargs="?", default="")
    p_claim_respond.add_argument("--accept", action="store_true")
    p_claim_respond.add_argument("--decline", action="store_true")
    p_claim_respond.add_argument("--reason", default="")
    p_claim_respond.add_argument("--json", action="store_true")
    p_claim_release = claim_sub.add_parser("release", add_help=False)
    p_claim_release.add_argument("claim_id", nargs="?", default="")
    p_claim_release.add_argument("--outcome", default="")
    p_claim_release.add_argument("--reason", default="")
    p_claim_release.add_argument("--json", action="store_true")
    p_claim_list = claim_sub.add_parser("list", aliases=["ls"], add_help=False)
    p_claim_list.add_argument("--mine", action="store_true")
    p_claim_list.add_argument("--target", default="")
    p_claim_list.add_argument("--json", action="store_true")

    p_stuck = sub.add_parser(
        "stuck", help="STUCK signal detector", add_help=False,
    )
    p_stuck.add_argument("--help", "-h", action="store_true", dest="show_help")
    stuck_sub = p_stuck.add_subparsers(dest="stuck_cmd", metavar="<subcmd>")
    p_stuck_check = stuck_sub.add_parser("check", add_help=False)
    p_stuck_check.add_argument(
        "--telemetry-inline", dest="telemetry_inline", default="",
    )
    p_stuck_check.add_argument(
        "--telemetry-file", dest="telemetry_file", default="",
    )
    p_stuck_check.add_argument(
        "--timeout-minutes", dest="timeout_minutes", default="",
    )
    p_stuck_check.add_argument(
        "--dry-run", dest="dry_run", action="store_true",
    )
    p_stuck_check.add_argument("--json", action="store_true")

    p_morning = sub.add_parser(
        "morning", help="Overnight briefing", add_help=False,
    )
    p_morning.add_argument("--help", "-h", action="store_true", dest="show_help")
    p_morning.add_argument(
        "--since-hours", dest="since_hours", default="",
    )
    p_morning.add_argument(
        "--events-file", dest="events_file", default="",
    )
    p_morning.add_argument(
        "--no-doc", dest="no_doc", action="store_true",
    )
    p_morning.add_argument("--json", action="store_true")

    p_attention = sub.add_parser(
        "attention", help="Session roster grouped by target (--attention-only for 要対応)",
        add_help=False,
    )
    p_attention.add_argument("--help", "-h", action="store_true", dest="show_help")
    p_attention.add_argument("--all-projects", dest="all_projects", action="store_true")
    p_attention.add_argument("--attention-only", dest="attention_only",
                             action="store_true")
    p_attention.add_argument("--scope", dest="scope", default="self",
                             choices=["self", "team"])
    p_attention.add_argument("--root", dest="root_target", default="")
    p_attention.add_argument("--json", action="store_true")

    p_monitor = sub.add_parser(
        "monitor",
        help="Context-usage Stop hook (e-854)",
        add_help=False,
    )
    p_monitor.add_argument("--help", "-h", action="store_true", dest="show_help")
    monitor_sub = p_monitor.add_subparsers(dest="monitor_cmd", metavar="<subcmd>")
    p_monitor_ctx = monitor_sub.add_parser("context", add_help=False)
    p_monitor_ctx.add_argument("--dry-run", action="store_true", dest="dry_run")

    p_bus = sub.add_parser("bus", help="Bus / event channel ops", add_help=False)
    p_bus.add_argument("--help", "-h", action="store_true", dest="show_help")
    bus_sub = p_bus.add_subparsers(dest="bus_cmd", metavar="<subcmd>")

    p_bus_send = bus_sub.add_parser("send", add_help=False)
    p_bus_send.add_argument("--help", "-h", action="store_true", dest="show_help")
    _add_send_flags(p_bus_send, with_channel=True)

    p_bus_listen = bus_sub.add_parser("listen", add_help=False)
    p_bus_listen.add_argument("--help", "-h", action="store_true", dest="show_help")
    p_bus_listen.add_argument("--recipient", default="")
    p_bus_listen.add_argument("--channel", default="")
    p_bus_listen.add_argument("--interval", default="")
    p_bus_listen.add_argument("--auto-ack", dest="auto_ack", action="store_true")
    p_bus_listen.add_argument("--once", action="store_true")
    p_bus_listen.add_argument("--project", dest="bus_project_id", default="")

    p_bus_receive = bus_sub.add_parser("receive", add_help=False)
    p_bus_receive.add_argument("--help", "-h", action="store_true", dest="show_help")
    p_bus_receive.add_argument("--recipient", default="")
    p_bus_receive.add_argument("--channel", default="")
    p_bus_receive.add_argument("--interval", default="")
    p_bus_receive.add_argument("--timeout", default="")
    p_bus_receive.add_argument("--auto-ack", dest="auto_ack", action="store_true")
    p_bus_receive.add_argument("--project", dest="bus_project_id", default="")

    p_bus_ack = bus_sub.add_parser("ack", add_help=False)
    p_bus_ack.add_argument("--help", "-h", action="store_true", dest="show_help")
    p_bus_ack.add_argument("--recipient", default="")
    p_bus_ack.add_argument("--last-seen-at", dest="last_seen_at", default="")
    p_bus_ack.add_argument("--project", dest="bus_project_id", default="")
    p_bus_ack.add_argument("--event", dest="bus_ack_event_id", default="")
    p_bus_ack.add_argument("--json", action="store_true")

    p_bus_status = bus_sub.add_parser("status", add_help=False)
    p_bus_status.add_argument("--help", "-h", action="store_true", dest="show_help")
    p_bus_status.add_argument("event_id", nargs="?", default="")
    p_bus_status.add_argument("--project", dest="bus_project_id", default="")
    p_bus_status.add_argument("--json", action="store_true")

    p_bus_cc = bus_sub.add_parser("consent-check", add_help=False)
    p_bus_cc.add_argument("--help", "-h", action="store_true", dest="show_help")
    p_bus_cc.add_argument("--to", dest="cc_to", default="")
    p_bus_cc.add_argument("--channel", dest="cc_channel", default="")
    p_bus_cc.add_argument("--in-reply-to", dest="cc_in_reply_to", default="")
    p_bus_cc.add_argument("--json", action="store_true")

    p_bus_dir = bus_sub.add_parser("directory", aliases=["dir"], add_help=False)
    p_bus_dir.add_argument("--help", "-h", action="store_true", dest="show_help")
    p_bus_dir.add_argument("--user", default="")
    p_bus_dir.add_argument("--machine", default="")
    p_bus_dir.add_argument("--agent", default="")
    p_bus_dir.add_argument("--live", action="store_true")
    p_bus_dir.add_argument("--since-min", dest="since_min", default="")
    p_bus_dir.add_argument("--healthy", action="store_true")
    p_bus_dir.add_argument("--project", dest="bus_project_id", default="")
    p_bus_dir.add_argument("--json", action="store_true")

    p_bus_budget = bus_sub.add_parser("budget", add_help=False)
    p_bus_budget.add_argument("--help", "-h", action="store_true", dest="show_help")
    bus_budget_sub = p_bus_budget.add_subparsers(dest="bus_budget_cmd", metavar="<subcmd>")
    p_bus_budget_grant = bus_budget_sub.add_parser("grant", add_help=False)
    p_bus_budget_grant.add_argument("--turns", "-n", dest="turns", default="")
    p_bus_budget_grant.add_argument("--json", action="store_true")
    p_bus_budget_show = bus_budget_sub.add_parser("show", add_help=False)
    p_bus_budget_show.add_argument("--json", action="store_true")
    bus_budget_sub.add_parser("clear", add_help=False)

    p_dm = sub.add_parser("dm", help="DM approval ops (ms-70)", add_help=False)
    p_dm.add_argument("--help", "-h", action="store_true", dest="show_help")
    dm_sub = p_dm.add_subparsers(dest="dm_cmd", metavar="<subcmd>")

    p_dm_respond = dm_sub.add_parser("respond", add_help=False)
    p_dm_respond.add_argument("--help", "-h", action="store_true", dest="show_help")
    p_dm_respond.add_argument("respond_args", nargs="*", default=[])
    p_dm_respond.add_argument("--project", dest="dm_project_id", default="")
    p_dm_respond.add_argument("--json", action="store_true")

    p_dm_send = dm_sub.add_parser("send", add_help=False)
    p_dm_send.add_argument("--help", "-h", action="store_true", dest="show_help")
    _add_send_flags(p_dm_send, with_channel=False)

    p_dm_audit = dm_sub.add_parser("audit", add_help=False)
    p_dm_audit.add_argument("--help", "-h", action="store_true", dest="show_help")
    p_dm_audit.add_argument("project_id", nargs="?", default="")
    p_dm_audit.add_argument("--limit", default="")
    p_dm_audit.add_argument("--project", dest="dm_project_id", default="")
    p_dm_audit.add_argument("--json", action="store_true")

    p_dm_log = dm_sub.add_parser("log", add_help=False)
    p_dm_log.add_argument("--help", "-h", action="store_true", dest="show_help")
    p_dm_log.add_argument("project_id", nargs="?", default="")
    p_dm_log.add_argument("--limit", default="")
    p_dm_log.add_argument("--project", dest="dm_project_id", default="")
    p_dm_log.add_argument("--json", action="store_true")

    p_dm_sent = dm_sub.add_parser("sent", add_help=False)
    p_dm_sent.add_argument("--help", "-h", action="store_true", dest="show_help")
    p_dm_sent.add_argument("--limit", default="")
    p_dm_sent.add_argument("--project", dest="dm_project_id", default="")
    p_dm_sent.add_argument("--json", action="store_true")

    p_dm_show = dm_sub.add_parser("show", add_help=False)
    p_dm_show.add_argument("--help", "-h", action="store_true", dest="show_help")
    p_dm_show.add_argument("dm_event_id", nargs="?", default="")
    p_dm_show.add_argument("--json", action="store_true")

    p_auth = sub.add_parser("auth", help="Cloud authentication", add_help=False)
    p_auth.add_argument("--help", "-h", action="store_true", dest="show_help")
    auth_sub = p_auth.add_subparsers(dest="auth_cmd", metavar="<subcmd>")
    p_auth_login = auth_sub.add_parser("login", add_help=False)
    p_auth_login.add_argument("--dev", action="store_true", dest="auth_dev")
    p_auth_login.add_argument("--email", dest="auth_email", default="")
    p_auth_login.add_argument("--name", dest="auth_name", default="")
    auth_sub.add_parser("logout", add_help=False)
    auth_sub.add_parser("status", add_help=False)

    p_cloud = sub.add_parser("cloud", help="Cloud project navigation", add_help=False)
    p_cloud.add_argument("--help", "-h", action="store_true", dest="show_help")
    cloud_sub = p_cloud.add_subparsers(dest="cloud_cmd", metavar="<subcmd>")
    cloud_sub.add_parser("list", add_help=False)
    cloud_sub.add_parser("status", add_help=False)
    p_cloud_off = cloud_sub.add_parser("off", add_help=False)
    p_cloud_off.add_argument("--confirm", default="",
                             help="cloud project_id (exact match required)")
    p_cloud_join = cloud_sub.add_parser("join", add_help=False)
    p_cloud_join.add_argument("project_id", nargs="?", default="")
    p_cloud_open = cloud_sub.add_parser("open", add_help=False)
    p_cloud_open.add_argument("project_id", nargs="?", default="")
    p_cloud_open.add_argument("--no-browser", action="store_true",
                              help="Don't auto-launch the browser/desktop UI")
    p_cloud_ui = cloud_sub.add_parser("upload-initial", add_help=False)
    p_cloud_ui.add_argument("--force", "-f", action="store_true",
                            help="re-upload even if a cloud copy already exists")
    p_cloud_mfl = cloud_sub.add_parser("migrate-from-local", add_help=False)
    p_cloud_mfl.add_argument("--confirm", default="",
                             help="cloud project_id (exact match required)")
    p_cloud_mfl.add_argument("--force-after-review", "--force",
                             dest="force", action="store_true",
                             help="proceed after reviewing the pre-flight report")

    p_pr = sub.add_parser("pr", help="Pull-request operations", add_help=False)
    p_pr.add_argument("--help", "-h", action="store_true", dest="show_help")
    pr_sub = p_pr.add_subparsers(dest="pr_cmd", metavar="<subcmd>")

    p_pr_show = pr_sub.add_parser("show", add_help=False)
    p_pr_show.add_argument("ident", nargs="?", default="")
    p_pr_show.add_argument("--json", action="store_true")

    p_pr_add = pr_sub.add_parser("add", add_help=False)
    p_pr_add.add_argument("url", nargs="?", default="")
    p_pr_add.add_argument("-m", "--ms", dest="ms_id", default="")
    p_pr_add.add_argument("--intent", default="")
    p_pr_add.add_argument("--author", default="")
    p_pr_add.add_argument("--json", action="store_true")

    p_pr_close = pr_sub.add_parser("close", add_help=False)
    p_pr_close.add_argument("entry_id", nargs="?", default="")
    p_pr_close.add_argument("--json", action="store_true")

    p_pr_approve = pr_sub.add_parser("approve", add_help=False)
    p_pr_approve.add_argument("entry_id", nargs="?", default="")
    p_pr_approve.add_argument("--rationale", default="")
    p_pr_approve.add_argument("--evidence", default="")
    p_pr_approve.add_argument("--json", action="store_true")

    p_pr_reject = pr_sub.add_parser("reject", add_help=False)
    p_pr_reject.add_argument("entry_id", nargs="?", default="")
    p_pr_reject.add_argument("--rationale", default="")
    p_pr_reject.add_argument("--evidence", default="")
    p_pr_reject.add_argument("--json", action="store_true")

    p_pr_create = pr_sub.add_parser("create", add_help=False)
    p_pr_create.add_argument("-m", "--ms", dest="ms_id", default="")
    p_pr_create.add_argument("--intent", default="")
    p_pr_create.add_argument("gh_args", nargs=argparse.REMAINDER)

    p_pr_rr = pr_sub.add_parser("request-review", add_help=False)
    p_pr_rr.add_argument("entry_id", nargs="?", default="")
    p_pr_rr.add_argument("--json", action="store_true")

    p_pr_rc = pr_sub.add_parser("request-changes", add_help=False)
    p_pr_rc.add_argument("entry_id", nargs="?", default="")
    p_pr_rc.add_argument("--rationale", default="")
    p_pr_rc.add_argument("--evidence", default="")
    p_pr_rc.add_argument("--json", action="store_true")

    pr_sub.add_parser("review", add_help=False)

    p_pr_merge = pr_sub.add_parser("merge", add_help=False)
    p_pr_merge.add_argument("entry_id", nargs="?", default="")
    p_pr_merge.add_argument("--skip-reviews", dest="skip_reviews", default=None)
    p_pr_merge.add_argument("--json", action="store_true")

    p_issue = sub.add_parser("issue", help="GitHub Issue import", add_help=False)
    p_issue.add_argument("--help", "-h", action="store_true", dest="show_help")
    issue_sub = p_issue.add_subparsers(dest="issue_cmd", metavar="<subcmd>")

    p_issue_import = issue_sub.add_parser("import", add_help=False)
    p_issue_import.add_argument("issue_number", nargs="?", default="")
    p_issue_import.add_argument("-m", "--ms", dest="ms_id", default="")
    p_issue_import.add_argument("--json", action="store_true")

    p_issue_sync = issue_sub.add_parser("sync", add_help=False)
    p_issue_sync.add_argument("-m", "--ms", dest="ms_id", default="")

    p_issue_list = issue_sub.add_parser("list", add_help=False)
    p_issue_list.add_argument("--json", action="store_true")

    p_member = sub.add_parser("member", help="Project member management", add_help=False)
    p_member.add_argument("--help", "-h", action="store_true", dest="show_help")
    member_sub = p_member.add_subparsers(dest="member_cmd", metavar="<subcmd>")

    p_member_add = member_sub.add_parser("add", add_help=False)
    p_member_add.add_argument("member_id", nargs="?", default="")
    p_member_add.add_argument("--name", dest="member_name", default="")
    p_member_add.add_argument("--email", dest="member_email", default="")
    p_member_add.add_argument(
        "--role", dest="member_role", default="contributor"
    )
    p_member_add.add_argument("--json", action="store_true")

    for alias in ("list", "ls"):
        p_member_list = member_sub.add_parser(alias, add_help=False)
        p_member_list.add_argument("--json", action="store_true")

    for alias in ("remove", "rm"):
        p_member_remove = member_sub.add_parser(alias, add_help=False)
        p_member_remove.add_argument("member_id", nargs="?", default="")
        p_member_remove.add_argument("-r", "--reason", default="")
        p_member_remove.add_argument("--json", action="store_true")

    p_member_role = member_sub.add_parser("role", add_help=False)
    p_member_role.add_argument("member_id", nargs="?", default="")
    p_member_role.add_argument("new_role", nargs="?", default="")

    sub.add_parser("help", add_help=False)

    return p


def _handle_init(root: Path, args: argparse.Namespace) -> int:
    if args.show_help:
        _print_init_help()
        return 0

    if getattr(args, "plan_only", False):
        prof = getattr(args, "profession", "") or "dev"
        return _run_commands_py(root, "onboarding_plan", {"BEACON_PROFESSION": prof})

    project_file = os.environ.get("BEACON_PROJECT_FILE", ".beacon/project.json")
    if Path(project_file).exists():
        print(".beacon/project.json already exists.")
        return 1

    try:
        cwd = Path.cwd()
    except OSError:
        cwd = None
    home = Path(os.path.expanduser("~"))
    if cwd is not None and cwd == home and not (args.name and args.objective):
        _eprint(
            "Refusing to initialise beacon in your home directory. "
            "Pass --name and --objective explicitly if this is intentional."
        )
        return 1

    name = args.name or ""
    objective = args.objective or ""
    retro_day = args.retro_day or "friday"

    if (not name or not objective) and sys.stdin.isatty():
        print("Beacon - Project Initialization")
        print("================================")
        if not name:
            name = input("Project name: ").strip()
        if not objective:
            objective = input("Project objective: ").strip()
        if not args.retro_day:
            print("Weekly retro day (1=Mon ... 7=Sun) [5]:")
            raw = input("> ").strip() or "5"
            mapping = {
                "1": "monday",
                "2": "tuesday",
                "3": "wednesday",
                "4": "thursday",
                "5": "friday",
                "6": "saturday",
                "7": "sunday",
            }
            retro_day = mapping.get(raw, "friday")

    if not name or not objective:
        _eprint(
            "Error: --name and --objective are required when running "
            "non-interactively (e.g. PowerShell pipelines or CI)."
        )
        return 2

    env = {
        "BEACON_NAME": name,
        "BEACON_OBJECTIVE": objective,
        "BEACON_RETRO_DAY": retro_day,
        "BEACON_SENSITIVITY": getattr(args, "sensitivity", "high") or "high",
    }
    profession = getattr(args, "profession", "") or ""
    if profession:
        env["BEACON_PROFESSION"] = profession
    rc = _run_commands_py(root, "init", env)
    if rc != 0:
        return rc

    if args.storage == "cloud":
        _run_commands_py(root, "cloud_push", {})
        print("Cloud mode enabled.")
    return 0


def _print_init_help() -> None:
    print(
        "Usage: beacon init [--name NAME] [--objective TEXT] "
        "[--retro-day mon|tue|...|sun|monday|...] [--storage local|cloud] "
        "[--sensitivity high|low]"
    )


def _handle_status(root: Path, args: argparse.Namespace) -> int:
    if args.show_help:
        print("Usage: beacon status [--json] [--all] [--ms <ms-id>]...")
        return 0
    if (rc := _ensure_project()) is not None:
        return rc
    env = {
        "BEACON_JSON": "1" if args.json else "",
        "BEACON_ALL": "1" if args.all else "",
        "BEACON_MS_FILTER": ",".join(args.ms) if args.ms else "",
    }
    return _run_commands_py(root, "milestone_list", env)


def _handle_summary(root: Path, args: argparse.Namespace) -> int:
    if args.show_help:
        print("Usage: beacon summary \"text\" [--json]")
        return 0
    if (rc := _ensure_project()) is not None:
        return rc
    env = {
        "BEACON_SUMMARY_TEXT": " ".join(args.text) if args.text else "",
        "BEACON_JSON": "1" if args.json else "",
    }
    return _run_commands_py(root, "summary", env)


def _handle_log(root: Path, args: argparse.Namespace) -> int:
    if args.show_help:
        print(
            "Usage: beacon log [-m MS] [-p PROG] [--json] [--prepare|--finalize] "
            "[--summary TEXT] [--hash REF] [--behavior TEXT] [--resolves IDS]"
        )
        return 0
    if (rc := _ensure_project()) is not None:
        return rc

    invocation_cwd = str(get_invocation_cwd())
    git_C = ["git", "-C", invocation_cwd]

    try:
        subprocess.check_output(
            git_C + ["rev-parse", "--is-inside-work-tree"],
            stderr=subprocess.STDOUT,
        )
    except (FileNotFoundError, subprocess.CalledProcessError):
        print("Error: Not a git repository")
        return 1

    custom_summary = args.summary or args.message or ""
    target_ref = args.explicit_hash or "HEAD"
    try:
        commit_hash = subprocess.check_output(
            git_C + ["rev-parse", "--short", target_ref], text=True, encoding="utf-8"
        ).strip()
        commit_msg = subprocess.check_output(
            git_C + ["log", "-1", "--pretty=%s", target_ref], text=True, encoding="utf-8"
        ).strip()
        commit_date = subprocess.check_output(
            git_C + ["log", "-1", "--pretty=%ci", target_ref], text=True, encoding="utf-8"
        ).strip().split(" ", 1)[0]
    except subprocess.CalledProcessError as exc:
        _eprint(f"Error: git lookup for {target_ref} failed: {exc}")
        return 1

    mode = "prepare" if args.prepare else ("finalize" if args.finalize else "normal")
    if mode != "finalize":
        try:
            changed = subprocess.check_output(
                git_C + ["-c", "core.quotepath=false",
                         "diff-tree", "--no-commit-id", "--name-only", "-r", target_ref],
                text=True,
                encoding="utf-8",
            ).strip().splitlines()
        except subprocess.CalledProcessError:
            changed = []
        if changed and all(p.startswith(".beacon/") for p in changed):
            print(f"Skipped: commit {commit_hash} only changes .beacon/ (avoiding infinite loop)")
            return 0

    env = {
        "BEACON_HASH": commit_hash,
        "BEACON_MESSAGE": commit_msg,
        "BEACON_DATE": commit_date,
        "BEACON_SUMMARY": custom_summary,
        "BEACON_MS_ID": args.ms_id or "",
        "BEACON_PROGRESS": args.progress or "",
        "BEACON_JSON": "1" if args.json else "",
        "BEACON_BEHAVIOR": args.behavior or "",
        "BEACON_RESOLVES": args.resolves or "",
    }
    if mode == "prepare":
        return _run_commands_py(root, "log_prepare", env)
    if mode == "finalize":
        env["BEACON_NEW_SUMMARY"] = os.environ.get("BEACON_NEW_SUMMARY", custom_summary)
        return _run_commands_py(root, "log_finalize", env)
    return _run_commands_py(root, "log", env)


def _handle_save(root: Path, args: argparse.Namespace) -> int:
    if args.show_help:
        print("Usage: beacon save \"desc\" [-m MS] [--source S] [--url U] "
              "[--revision-id R] [--hash H] [-p PROG] [--json]")
        return 0
    if (rc := _ensure_project()) is not None:
        return rc
    env = {
        "BEACON_DESCRIPTION": args.description or "",
        "BEACON_MS_ID": args.ms_id or "",
        "BEACON_SOURCE": args.source or "manual",
        "BEACON_URL": args.url or "",
        "BEACON_REVISION_ID": args.revision_id or "",
        "BEACON_HASH": args.hash or "",
        "BEACON_PROGRESS": args.progress or "",
        "BEACON_DATE": _today(),
        "BEACON_JSON": "1" if args.json else "",
    }
    return _run_commands_py(root, "save", env)


def _handle_account(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or args.account_cmd is None:
        print("Usage: beacon account [add|list|contact|phase|delete] [options]")
        return 0 if args.show_help else 2
    if (rc := _ensure_project()) is not None:
        return rc

    cmd = args.account_cmd
    if cmd == "add":
        if not args.name:
            print('Usage: beacon account add "<name>" [--health <text>]')
            return 1
        env = {
            "BEACON_ACCOUNT_NAME": args.name or "",
            "BEACON_ACCOUNT_HEALTH": args.health or "",
        }
        return _run_commands_py(root, "account_add", env)
    if cmd in ("list", "ls"):
        env = {"BEACON_JSON": "1" if args.json else ""}
        return _run_commands_py(root, "account_list", env)
    if cmd == "contact":
        acc_id, name = args.acc_id or "", args.name or ""
        if acc_id == "add":
            acc_id, name = name, (args.extra or "")
        if not acc_id or not name:
            print("Usage: beacon account contact add <acc-id> <name> "
                  "[--role <text>] [--email <text>]")
            return 1
        env = {
            "BEACON_ACCOUNT_ID": acc_id,
            "BEACON_CONTACT_NAME": name,
            "BEACON_CONTACT_ROLE": args.role or "",
            "BEACON_CONTACT_EMAIL": args.email or "",
        }
        return _run_commands_py(root, "account_contact", env)
    if cmd == "phase":
        if not args.acc_id or not args.phase:
            print("Usage: beacon account phase <acc-id> <phase> [--note <text>]")
            return 1
        env = {
            "BEACON_ACCOUNT_ID": args.acc_id or "",
            "BEACON_PHASE": args.phase or "",
            "BEACON_PHASE_NOTE": args.note or "",
        }
        return _run_commands_py(root, "account_phase", env)
    if cmd == "transcript-source":
        ts = args.ts_cmd
        if ts == "get":
            if not args.ts_acc_id:
                print("Usage: beacon account transcript-source get <acc-id>")
                return 1
            return _run_commands_py(root, "sales_account_transcript_source_get",
                                    {"BEACON_ACCOUNT_ID": args.ts_acc_id})
        if ts == "set":
            if not args.ts_acc_id:
                print("Usage: beacon account transcript-source set <acc-id> "
                      "(--type <meet_calendar|drive_folder|external|manual> "
                      "[--folder-id <id>] [--naming <pattern>] [--tool <name>] | --clear)")
                return 1
            return _run_commands_py(root, "sales_account_transcript_source_set", {
                "BEACON_ACCOUNT_ID": args.ts_acc_id,
                "BEACON_TS_TYPE": args.ts_type,
                "BEACON_TS_FOLDER_ID": args.folder_id,
                "BEACON_TS_NAMING": args.naming,
                "BEACON_TS_TOOL": args.tool,
                "BEACON_TS_CLEAR": "1" if args.clear else ""})
        print("Usage: beacon account transcript-source get|set <acc-id> ...")
        return 1
    if cmd == "delete":
        if not args.acc_id:
            print("Usage: beacon account delete <acc-id> [--force] "
                  "(--reason <text> | --acknowledge)")
            return 1
        env = {
            "BEACON_ACCOUNT_ID": args.acc_id or "",
            "BEACON_FORCE": "1" if args.force else "",
            "BEACON_REASON": getattr(args, "reason", "") or "",
            "BEACON_ACKNOWLEDGE": ("1" if getattr(args, "acknowledge", False)
                                   else ""),
        }
        return _run_commands_py(root, "account_delete", env)
    if cmd == "rename":
        if not args.acc_id or not args.name:
            print("Usage: beacon account rename <acc-id> <new-name>")
            return 1
        env = {
            "BEACON_ACCOUNT_ID": args.acc_id or "",
            "BEACON_ACCOUNT_NAME": args.name or "",
        }
        return _run_commands_py(root, "account_rename", env)
    if cmd == "assign":
        if not args.acc_id:
            print("Usage: beacon account assign <acc-id> <user>")
            return 1
        env = {
            "BEACON_ACCOUNT_ID": args.acc_id or "",
            "BEACON_ASSIGNEE": args.assignee or "",
        }
        return _run_commands_py(root, "account_assign", env)
    if cmd == "nurturing":
        if not args.acc_id or not args.desc:
            print("Usage: beacon account nurturing <acc-id> <desc> "
                  "[--deadline <date>] [--ball self|counterpart]")
            return 1
        env = {
            "BEACON_ACCOUNT_ID": args.acc_id or "",
            "BEACON_NURTURING_DESC": args.desc or "",
            "BEACON_NURTURING_DEADLINE": args.deadline or "",
            "BEACON_NURTURING_BALL": args.ball or "",
        }
        return _run_commands_py(root, "account_nurturing", env)
    print("Usage: beacon account "
          "[add|list|contact|phase|delete|rename|assign|nurturing] [options]")
    return 2


def _handle_org(root: Path, args: argparse.Namespace) -> int:
    _USAGE = ("Usage: beacon org "
              "[create|list|show|add-member|remove-member|rehome|delete] [options]")
    if args.show_help or args.org_cmd is None:
        print(_USAGE)
        return 0 if args.show_help else 2
    cmd = args.org_cmd
    if cmd == "create":
        if not args.name:
            print('Usage: beacon org create "<名前>" [--json]')
            return 1
        env = {"BEACON_ORG_NAME": args.name or "",
               "BEACON_JSON": "1" if args.json else ""}
        return _run_commands_py(root, "org_create", env)
    if cmd in ("list", "ls"):
        env = {"BEACON_JSON": "1" if args.json else "",
               "BEACON_ORG_ALL": "1" if args.all else ""}
        return _run_commands_py(root, "org_list", env)
    if cmd == "show":
        if not args.org_id:
            print("Usage: beacon org show <org-id> [--json]")
            return 1
        env = {"BEACON_ORG_ID": args.org_id or "",
               "BEACON_JSON": "1" if args.json else ""}
        return _run_commands_py(root, "org_show", env)
    if cmd in ("add-member", "invite"):
        if not args.org_id or not args.email:
            print("Usage: beacon org add-member <org-id> <email> "
                  "[--role member|admin] [--json]")
            return 1
        env = {"BEACON_ORG_ID": args.org_id or "",
               "BEACON_ORG_EMAIL": args.email or "",
               "BEACON_ORG_ROLE": args.role or "",
               "BEACON_JSON": "1" if args.json else ""}
        return _run_commands_py(root, "org_add_member", env)
    if cmd == "remove-member":
        if not args.org_id or not args.member:
            print("Usage: beacon org remove-member <org-id> <email-or-userid> [--json]")
            return 1
        env = {"BEACON_ORG_ID": args.org_id or "",
               "BEACON_ORG_MEMBER": args.member or "",
               "BEACON_JSON": "1" if args.json else ""}
        return _run_commands_py(root, "org_remove_member", env)
    if cmd == "rehome":
        if not args.project_id or not args.to_org:
            print("Usage: beacon org rehome <project-id> --to <org-id> [--json]")
            return 1
        env = {"BEACON_ORG_REHOME_PROJECT": args.project_id or "",
               "BEACON_ORG_REHOME_TARGET": args.to_org or "",
               "BEACON_JSON": "1" if args.json else ""}
        return _run_commands_py(root, "org_rehome", env)
    if cmd in ("delete", "rm"):
        if not args.org_id:
            print("Usage: beacon org delete <org-id> [--json]")
            return 1
        env = {"BEACON_ORG_ID": args.org_id or "",
               "BEACON_JSON": "1" if args.json else ""}
        return _run_commands_py(root, "org_delete", env)
    print(_USAGE)
    return 2


def _handle_acquisition(root: Path, args: argparse.Namespace) -> int:
    _ACQ_USAGE = ("Usage: beacon acquisition "
                  "[add|list|attack-list|attack-lists|attack-list-fill|"
                  "attack-list-send|attack-list-send-record|attack-list-awaiting-reply|"
                  "attack-list-reply-record|attack-list-promote|status|delete] [options]")
    if args.show_help or args.acq_cmd is None:
        print(_ACQ_USAGE)
        return 0 if args.show_help else 2
    if (rc := _ensure_project()) is not None:
        return rc
    cmd = args.acq_cmd
    if cmd == "add":
        if not args.title:
            print('Usage: beacon acquisition add "<title>" '
                  '[--description <text>] [--assignee <user>]')
            return 1
        env = {
            "BEACON_ACQ_TITLE": args.title or "",
            "BEACON_ACQ_DESCRIPTION": args.description or "",
            "BEACON_ACQ_ASSIGNEE": args.assignee or "",
        }
        return _run_commands_py(root, "acquisition_add", env)
    if cmd in ("list", "ls"):
        return _run_commands_py(root, "acquisition_list",
                                {"BEACON_JSON": "1" if args.json else ""})
    if cmd == "status":
        if not args.acq_id or not args.status:
            print("Usage: beacon acquisition status <acq-id> "
                  "<todo|in_progress|done> "
                  "[(--reason <text> | --acknowledge)  ※done のときのみ]")
            return 1
        _given = bool(getattr(args, "reason", "")) or bool(
            getattr(args, "acknowledge", False))
        env = {"BEACON_ACQ_ID": args.acq_id or "",
               "BEACON_ACQ_STATUS": args.status or "",
               "BEACON_REASON": getattr(args, "reason", "") or "",
               "BEACON_ACKNOWLEDGE": ("1" if getattr(args, "acknowledge", False)
                                      else ""),
               "BEACON_AUDIT_FLAG_GIVEN": "1" if _given else ""}
        return _run_commands_py(root, "acquisition_status", env)
    if cmd in ("start", "done"):
        if not args.acq_id:
            _audit = (" (--reason <text> | --acknowledge)" if cmd == "done" else "")
            print(f"Usage: beacon acquisition {cmd} <acq-id>{_audit}")
            return 1
        fixed_status = "in_progress" if cmd == "start" else "done"
        _given = bool(getattr(args, "reason", "")) or bool(
            getattr(args, "acknowledge", False))
        env = {"BEACON_ACQ_ID": args.acq_id or "",
               "BEACON_ACQ_STATUS": fixed_status,
               "BEACON_REASON": getattr(args, "reason", "") or "",
               "BEACON_ACKNOWLEDGE": ("1" if getattr(args, "acknowledge", False)
                                      else ""),
               "BEACON_AUDIT_FLAG_GIVEN": "1" if _given else ""}
        return _run_commands_py(root, "acquisition_status", env)
    if cmd in ("delete", "cancel", "rm"):
        if not args.acq_id:
            print("Usage: beacon acquisition delete <acq-id> "
                  "(--reason <text> | --acknowledge)")
            return 1
        reason = getattr(args, "reason", "") or ""
        acknowledge = getattr(args, "acknowledge", False)
        return _run_commands_py(root, "acquisition_delete",
                                {"BEACON_ACQ_ID": args.acq_id,
                                 "BEACON_REASON": reason,
                                 "BEACON_ACKNOWLEDGE": "1" if acknowledge else ""})
    if cmd == "attack-list":
        if not args.acq_id or not args.title:
            print('Usage: beacon acquisition attack-list <acq-id> "<title>" '
                  '[--phases a,b,c] [--json]')
            return 1
        env = {"BEACON_ACQ_ID": args.acq_id, "BEACON_ACQ_LIST_TITLE": args.title,
               "BEACON_ACQ_LIST_PHASES": args.phases or "",
               "BEACON_JSON": "1" if args.json else ""}
        return _run_commands_py(root, "acquisition_attach_list", env)
    if cmd == "attack-lists":
        if not args.acq_id:
            print("Usage: beacon acquisition attack-lists <acq-id> [--json]")
            return 1
        return _run_commands_py(root, "acquisition_lists",
                                {"BEACON_ACQ_ID": args.acq_id,
                                 "BEACON_JSON": "1" if args.json else ""})
    if cmd == "attack-list-fill":
        if not args.doc_id:
            print('Usage: beacon acquisition attack-list-fill '
                  '<attack-list-doc-id> [--account-phase 未接触] [--assignee <u>] '
                  '[--name-contains <s>] [--limit N] [--dry-run] [--json]')
            return 1
        env = {"BEACON_DOC_ID": args.doc_id,
               "BEACON_FILL_PHASE": args.account_phase or "",
               "BEACON_FILL_ASSIGNEE": args.assignee or "",
               "BEACON_FILL_NAME": args.name_contains or "",
               "BEACON_FILL_LIMIT": args.limit or "",
               "BEACON_DRY_RUN": "1" if args.dry_run else "",
               "BEACON_JSON": "1" if args.json else ""}
        return _run_commands_py(root, "acquisition_attack_list_fill", env)
    if cmd == "attack-list-send":
        if not args.doc_id:
            print('Usage: beacon acquisition attack-list-send '
                  '<attack-list-doc-id> [--subject <s>] '
                  '[--message-file <f> | --message <body>] [--from-phase <name>] '
                  '[--limit N] [--confirm] [--json]')
            return 1
        message = args.message or ""
        if args.message_file and not message:
            try:
                with open(args.message_file, encoding="utf-8") as f:
                    message = f.read()
            except OSError as e:
                print(f"Error: --message-file 読み込み失敗: {e}")
                return 1
        env = {"BEACON_DOC_ID": args.doc_id,
               "BEACON_SEND_SUBJECT": args.subject or "",
               "BEACON_SEND_MESSAGE": message,
               "BEACON_SEND_FROM_PHASE": args.from_phase or "",
               "BEACON_SEND_LIMIT": args.limit or "",
               "BEACON_CONFIRM": "1" if args.confirm else "",
               "BEACON_JSON": "1" if args.json else ""}
        return _run_commands_py(root, "acquisition_attack_list_send", env)
    if cmd == "attack-list-send-record":
        if not args.doc_id or not args.acc_id:
            print('Usage: beacon acquisition attack-list-send-record '
                  '<attack-list-doc-id> <acc-id> --message-id <id> '
                  '[--url <permalink>] [--subject <s>] [--json]')
            return 1
        rec_message = args.message or ""
        if args.message_file and not rec_message:
            try:
                with open(args.message_file, encoding="utf-8") as f:
                    rec_message = f.read()
            except OSError as e:
                print(f"Error: --message-file 読み込み失敗: {e}")
                return 1
        env = {"BEACON_DOC_ID": args.doc_id, "BEACON_SEND_ACC_ID": args.acc_id,
               "BEACON_SEND_MESSAGE_ID": args.message_id or "",
               "BEACON_SEND_MESSAGE": rec_message,
               "BEACON_SEND_URL": args.url or "",
               "BEACON_SEND_SUBJECT": args.subject or "",
               "BEACON_JSON": "1" if args.json else ""}
        return _run_commands_py(root, "acquisition_attack_list_send_record", env)
    if cmd == "attack-list-awaiting-reply":
        if not args.doc_id:
            print("Usage: beacon acquisition attack-list-awaiting-reply "
                  "<attack-list-doc-id> [--json]")
            return 1
        return _run_commands_py(root, "acquisition_attack_list_awaiting_reply",
                                {"BEACON_DOC_ID": args.doc_id,
                                 "BEACON_JSON": "1" if args.json else ""})
    if cmd == "attack-list-reply-record":
        if not args.doc_id or not args.acc_id:
            print('Usage: beacon acquisition attack-list-reply-record '
                  '<attack-list-doc-id> <acc-id> [--message-id <id>] '
                  '[--url <link>] [--summary <s>] [--json]')
            return 1
        env = {"BEACON_DOC_ID": args.doc_id, "BEACON_SEND_ACC_ID": args.acc_id,
               "BEACON_SEND_MESSAGE_ID": args.message_id or "",
               "BEACON_SEND_URL": args.url or "",
               "BEACON_COMM_SUMMARY": args.summary or "",
               "BEACON_JSON": "1" if args.json else ""}
        return _run_commands_py(root, "acquisition_attack_list_reply_record", env)
    if cmd == "attack-list-promote":
        if not args.doc_id or not args.acc_id:
            print('Usage: beacon acquisition attack-list-promote '
                  '<attack-list-doc-id> <acc-id> [--title <商談名>] [--json]')
            return 1
        env = {"BEACON_DOC_ID": args.doc_id, "BEACON_SEND_ACC_ID": args.acc_id,
               "BEACON_OPP_TITLE": args.title or "",
               "BEACON_JSON": "1" if args.json else ""}
        return _run_commands_py(root, "acquisition_attack_list_promote", env)
    print(_ACQ_USAGE)
    return 2


def _handle_opportunity(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or args.opp_cmd is None:
        print("Usage: beacon opportunity [add|list|phase|activity|delete] [options]")
        return 0 if args.show_help else 2
    if (rc := _ensure_project()) is not None:
        return rc

    cmd = args.opp_cmd
    if cmd == "add":
        if not args.title:
            print('Usage: beacon opportunity add "<title>" [--account <acc-id>] '
                  "[--phase <p>] [--goal <n>] [--probability <n>] "
                  "[--deadline <date>] [--ball self|counterpart]")
            return 1
        env = {
            "BEACON_OPP_TITLE": args.title or "",
            "BEACON_OPP_ACCOUNT": args.account or "",
            "BEACON_OPP_PHASE": args.phase or "",
            "BEACON_OPP_GOAL": args.goal or "",
            "BEACON_OPP_PROBABILITY": args.probability or "",
            "BEACON_OPP_DEADLINE": args.deadline or "",
            "BEACON_OPP_BALL": args.ball or "",
        }
        return _run_commands_py(root, "opportunity_add", env)
    if cmd in ("list", "ls"):
        env = {"BEACON_JSON": "1" if args.json else ""}
        return _run_commands_py(root, "opportunity_list", env)
    if cmd in ("describe", "desc"):
        if not args.opp_id:
            print("Usage: beacon opportunity describe <opp-id> <text>   "
                  "(背景/経緯/メモ; 空文字でクリア)")
            return 1
        env = {"BEACON_OPP_ID": args.opp_id or "",
               "BEACON_OPP_DESCRIPTION": args.description or ""}
        return _run_commands_py(root, "opportunity_describe", env)
    if cmd == "phase":
        if not args.opp_id or not args.phase:
            print("Usage: beacon opportunity phase <opp-id> <phase> [--note <text>]")
            return 1
        env = {
            "BEACON_OPP_ID": args.opp_id or "",
            "BEACON_PHASE": args.phase or "",
            "BEACON_PHASE_NOTE": args.note or "",
        }
        return _run_commands_py(root, "opportunity_phase", env)
    if cmd == "activity":
        verb = args.opp_id
        if verb in ("done", "cancel", "update"):
            act_id = args.desc
            if not act_id:
                print(f"Usage: beacon opportunity activity {verb} <act-id>"
                      + (" (--reason <text> | --acknowledge) [--outcome <text>]"
                         if verb in ("done", "cancel") else "")
                      + (" [--deadline <date>] [--ball self|counterpart] [--description <text>]"
                         if verb == "update" else ""))
                return 1
            if verb == "done":
                return _run_commands_py(root, "activity_done", {
                    "BEACON_ACT_ID": act_id, "BEACON_ACT_STATUS": "done",
                    "BEACON_REASON": args.reason or "",
                    "BEACON_OUTCOME": args.outcome or "",
                    "BEACON_ACKNOWLEDGE": "1" if args.acknowledge else ""})
            if verb == "cancel":
                return _run_commands_py(root, "activity_cancel", {
                    "BEACON_ACT_ID": act_id, "BEACON_REASON": args.reason or "",
                    "BEACON_OUTCOME": args.outcome or "",
                    "BEACON_ACKNOWLEDGE": "1" if args.acknowledge else ""})
            _stray = [f for f, on in (("--reason", bool(args.reason)),
                                      ("--acknowledge", args.acknowledge),
                                      ("--outcome", bool(args.outcome))) if on]
            if _stray:
                print(f"Error: opportunity activity update は {', '.join(_stray)} を"
                      "受け付けません (属性の書き換えは終端遷移ではないので監査の"
                      "理由を取りません)。\n"
                      "  終わらせる / 取り消すなら: beacon opportunity activity "
                      "done|cancel <act-id> (--reason <text> | --acknowledge)",
                      file=sys.stderr)
                return 2
            return _run_commands_py(root, "activity_update", {
                "BEACON_ACT_ID": act_id,
                "BEACON_ACTIVITY_DEADLINE": args.deadline or "",
                "BEACON_ACTIVITY_BALL": args.ball or "",
                "BEACON_ACTIVITY_DESC": args.description or "",
            })
        if not args.opp_id or not args.desc:
            print("Usage: beacon opportunity activity <opp-id> <desc> "
                  "[--deadline <date>] [--ball self|counterpart]  "
                  "(also: done|cancel|update <act-id>)")
            return 1
        _stray = [f for f, on in (("--reason", bool(args.reason)),
                                  ("--acknowledge", args.acknowledge),
                                  ("--outcome", bool(args.outcome))) if on]
        if _stray:
            print(f"Error: opportunity activity の追加形は {', '.join(_stray)} を"
                  "受け付けません (監査のフラグは終端動詞のもの)。\n"
                  "  活動を終わらせる: beacon opportunity activity done <act-id> "
                  "(--reason <text> | --acknowledge) [--outcome <text>]\n"
                  "  活動を取り消す:   beacon opportunity activity cancel <act-id> "
                  "(--reason <text> | --acknowledge) [--outcome <text>]",
                  file=sys.stderr)
            return 2
        env = {
            "BEACON_OPP_ID": args.opp_id or "",
            "BEACON_ACTIVITY_DESC": args.desc or "",
            "BEACON_ACTIVITY_DEADLINE": args.deadline or "",
            "BEACON_ACTIVITY_BALL": args.ball or "",
        }
        return _run_commands_py(root, "opportunity_activity", env)
    if cmd == "contract":
        verb = args.verb
        _flag_set = {
            "--gating": args.gating,
            "--ref": bool(args.ref),
            "--date": bool(args.date),
            "--reason": bool(args.reason),
            "--acknowledge": args.acknowledge,
            "--all": args.all,
            "--json": args.json,
        }
        _allowed_flags = {
            "add": {"--gating", "--ref"},
            "sign": {"--date", "--ref"},
            "list": {"--all", "--json"},
            "ls": {"--all", "--json"},
            "cancel": {"--reason"},
        }
        if verb in _allowed_flags:
            _stray = [f for f, on in _flag_set.items()
                      if on and f not in _allowed_flags[verb]]
            if _stray:
                _ok = ", ".join(sorted(_allowed_flags[verb])) or "なし"
                _why = ""
                if verb == "cancel" and "--acknowledge" in _stray:
                    _why = ("\n  契約の取消は理由を省けません (他の終端動詞が持つ "
                            "--acknowledge の免除経路を、この verb だけ持ちません)。"
                            "--reason \"<理由>\" を渡してください。")
                print(f"Error: contract {verb} は {', '.join(_stray)} を受け付けません "
                      f"(この verb で使えるフラグ: {_ok})。{_why}", file=sys.stderr)
                return 2
        if verb == "add":
            if not args.a1 or not args.a2:
                print('Usage: beacon opportunity contract add <opp-id> "<desc>" '
                      "[--gating] [--ref <url>]")
                print("         --gating   この契約は成約の前提 (本契約: 覚書/業務委託/"
                      "法人契約)。省略時は前提でない (NDA 等)。")
                return 1
            return _run_commands_py(root, "opportunity_contract_add", {
                "BEACON_OPP_ID": args.a1,
                "BEACON_CONTRACT_DESC": args.a2,
                "BEACON_CONTRACT_GATING": "1" if args.gating else "",
                "BEACON_CONTRACT_REF": args.ref or "",
            })
        if verb == "sign":
            if not args.a1:
                print("Usage: beacon opportunity contract sign <ctr-id> "
                      "[--date <YYYY-MM-DD>] [--ref <url>]")
                return 1
            return _run_commands_py(root, "opportunity_contract_sign", {
                "BEACON_CONTRACT_ID": args.a1,
                "BEACON_CONTRACT_DATE": args.date or "",
                "BEACON_CONTRACT_REF": args.ref or "",
            })
        if verb in ("list", "ls"):
            if not args.a1:
                print("Usage: beacon opportunity contract list <opp-id> [--all] [--json]")
                return 1
            return _run_commands_py(root, "opportunity_contract_list", {
                "BEACON_OPP_ID": args.a1,
                "BEACON_JSON": "1" if args.json else "",
                "BEACON_ALL": "1" if args.all else "",
            })
        if verb == "cancel":
            if not args.a1:
                print("Usage: beacon opportunity contract cancel <ctr-id> [--reason <text>]")
                return 1
            return _run_commands_py(root, "opportunity_contract_cancel", {
                "BEACON_CONTRACT_ID": args.a1,
                "BEACON_REASON": args.reason or "",
            })
        print('Usage: beacon opportunity contract add <opp-id> "<desc>" [--gating] [--ref <url>]')
        print("       beacon opportunity contract sign <ctr-id> [--date <YYYY-MM-DD>] [--ref <url>]")
        print("       beacon opportunity contract list <opp-id> [--all] [--json]")
        print("       beacon opportunity contract cancel <ctr-id> [--reason <text>]")
        return 1
    if cmd == "delete":
        if not args.opp_id:
            print("Usage: beacon opportunity delete <opp-id> "
                  "(--reason <text> | --acknowledge)")
            return 1
        env = {"BEACON_OPP_ID": args.opp_id or "",
               "BEACON_REASON": args.reason or "",
               "BEACON_ACKNOWLEDGE": "1" if args.acknowledge else ""}
        return _run_commands_py(root, "opportunity_delete", env)
    if cmd == "assign":
        if not args.opp_id:
            print("Usage: beacon opportunity assign <opp-id> <user>")
            return 1
        env = {
            "BEACON_OPP_ID": args.opp_id or "",
            "BEACON_ASSIGNEE": args.assignee or "",
        }
        return _run_commands_py(root, "opportunity_assign", env)
    if cmd == "amount":
        if not args.opp_id or not args.amount:
            print("Usage: beacon opportunity amount <opp-id> <amount>")
            return 1
        env = {
            "BEACON_OPP_ID": args.opp_id or "",
            "BEACON_OPP_AMOUNT": args.amount or "",
        }
        return _run_commands_py(root, "opportunity_amount", env)
    if cmd == "deadline":
        usage = ("Usage: beacon opportunity deadline <opp-id> (<YYYY-MM-DD> | --clear)"
                 "   # 商談自身の期日 (前進ゲートの判定日 = transition-date とは別物)")
        if args.clear and args.date:
            print("Error: <YYYY-MM-DD> と --clear は排他です (期日を設定する か "
                  "クリアする かのどちらか一方)。", file=sys.stderr)
            print(usage, file=sys.stderr)
            return 2
        if not args.opp_id or (not args.date and not args.clear):
            print(usage)
            return 1
        env = {
            "BEACON_OPP_ID": args.opp_id or "",
            "BEACON_OPP_DEADLINE": "" if args.clear else (args.date or ""),
        }
        return _run_commands_py(root, "opportunity_deadline", env)
    if cmd == "phase-prob":
        if not args.phase or not args.prob:
            print("Usage: beacon opportunity phase-prob <phase> <n>")
            return 1
        env = {
            "BEACON_PHASE_NAME": args.phase or "",
            "BEACON_PHASE_PROB": args.prob or "",
        }
        return _run_commands_py(root, "opportunity_phase_prob", env)
    if cmd in ("transition-date", "td"):
        if args.clear and args.date:
            print("Error: <YYYY-MM-DD> と --clear は排他です (遷移日を設定する か "
                  "クリアする かのどちらか一方)。", file=sys.stderr)
            return 2
        date = "" if args.clear else (args.date or "")
        if not args.opp_id or (not date and not args.clear):
            print("Usage: beacon opportunity transition-date <opp-id> "
                  "(<YYYY-MM-DD> | --clear) [--note <text>]")
            return 1
        env = {
            "BEACON_OPP_ID": args.opp_id or "",
            "BEACON_TRANSITION_DATE": date,
            "BEACON_PHASE_NOTE": args.note or "",
        }
        return _run_commands_py(root, "opportunity_transition_date", env)
    if cmd == "anchor":
        if not args.opp_id or not args.work_item_id:
            print("Usage: beacon opportunity anchor <opp-id> <work-item-id>  "
                  "(work-item = mtg-/act-)")
            return 1
        env = {
            "BEACON_OPP_ID": args.opp_id or "",
            "BEACON_WORK_ITEM_ID": args.work_item_id or "",
        }
        return _run_commands_py(root, "opportunity_anchor", env)
    if cmd == "rename":
        if not args.opp_id or not args.title:
            print("Usage: beacon opportunity rename <opp-id> <new-title>")
            return 1
        env = {"BEACON_OPP_ID": args.opp_id or "", "BEACON_TITLE": args.title or ""}
        return _run_commands_py(root, "opportunity_rename", env)
    if cmd == "judge":
        if not args.opp_id or not args.decision:
            print("Usage: beacon opportunity judge <opp-id> advance|retry|terminal "
                  "[<date|terminal-phase>] [--note <text>]")
            return 1
        env = {
            "BEACON_OPP_ID": args.opp_id or "",
            "BEACON_JUDGE_DECISION": args.decision or "",
            "BEACON_JUDGE_ARG": args.arg or "",
            "BEACON_PHASE_NOTE": args.note or "",
        }
        return _run_commands_py(root, "opportunity_judge", env)
    if cmd == "due":
        env = {"BEACON_JSON": "1" if args.json else ""}
        return _run_commands_py(root, "opportunity_due", env)
    print("Usage: beacon opportunity "
          "[add|list|phase|activity|delete|assign|amount|phase-prob|"
          "transition-date|anchor|judge|due] [options]")
    return 2


def _handle_deadline(root: Path, args: argparse.Namespace) -> int:
    cmd = getattr(args, "deadline_cmd", None)
    if args.show_help or cmd is None:
        print("Usage: beacon deadline due [--json]")
        return 0 if args.show_help else 2
    if cmd == "due":
        env = {"BEACON_JSON": "1" if args.json else ""}
        return _run_commands_py(root, "deadline_due", env)
    print("Usage: beacon deadline [due] [--json]")
    return 2


def _handle_communication(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or args.comm_cmd is None:
        print("Usage: beacon communication [add|list] [options]")
        return 0 if args.show_help else 2
    if (rc := _ensure_project()) is not None:
        return rc

    cmd = args.comm_cmd
    if cmd == "add":
        if not args.target_id or not args.summary or not args.direction:
            print("Usage: beacon communication add <target-id> <summary> "
                  "--direction inbound|outbound "
                  "[--channel email|slack|meeting|calendar|phone|other] "
                  "[--source-ref <id>] [--source-url <link>] [--body <multi-line-digest>] "
                  "[--occurred <datetime>]")
            return 1
        env = {
            "BEACON_COMM_TARGET": args.target_id or "",
            "BEACON_COMM_SUMMARY": args.summary or "",
            "BEACON_COMM_DIRECTION": args.direction or "",
            "BEACON_COMM_CHANNEL": args.channel or "",
            "BEACON_COMM_SOURCE_REF": args.source_ref or "",
            "BEACON_COMM_SOURCE_URL": args.source_url or "",
            "BEACON_COMM_BODY": args.body or "",
            "BEACON_COMM_OCCURRED": args.occurred or "",
        }
        return _run_commands_py(root, "communication_add", env)
    if cmd in ("list", "ls"):
        if not args.target_id:
            print("Usage: beacon communication list <target-id> [--json]")
            return 1
        env = {
            "BEACON_COMM_TARGET": args.target_id or "",
            "BEACON_JSON": "1" if args.json else "",
        }
        return _run_commands_py(root, "communication_list", env)
    if cmd == "cancel":
        if not args.comm_id:
            print("Usage: beacon communication cancel <comm-id> [--reason <text>]")
            return 1
        env = {
            "BEACON_COMM_ID": args.comm_id or "",
            "BEACON_REASON": args.reason or "",
            "BEACON_ACKNOWLEDGE": "1" if args.acknowledge else "",
        }
        return _run_commands_py(root, "communication_cancel", env)
    if cmd == "retarget":
        if not args.comm_id or not args.new_target:
            print("Usage: beacon communication retarget <comm-id> "
                  "<new-target: opp-|acc-|act-|nrt-> [--reason <text>]")
            return 1
        env = {
            "BEACON_COMM_ID": args.comm_id or "",
            "BEACON_COMM_TARGET": args.new_target or "",
            "BEACON_COMM_REASON": args.reason or "",
        }
        return _run_commands_py(root, "communication_retarget", env)
    print("Usage: beacon communication [add|list|cancel|retarget] [options]")
    return 2


_SALES_USAGE = (
    "Usage: beacon sales target <user> <amount> | list\n"
    "       beacon sales identity add|list|remove|route|resolve|signature|"
    "show|set|check ...\n"
    "       beacon sales gmail-permalink --from <address> --msgid <rfc822 Message-ID>\n"
    "       beacon sales reply-watch ensure")

_SALES_IDENTITY_USAGE = (
    "Usage: beacon sales identity "
    "[add <label> --email <address> | list [--json] | remove <label> | "
    "route <label> --service <svc> --namespace <ns> [--alias <account>] | "
    "resolve [<label>] --service <svc> | "
    "signature <label> (--signature <text> | --clear) | "
    "show [--json] | set <label|email> | check --from <address> [--label <label>]]"
    "\n  注: 顧客ごとの議事録取得元は beacon account transcript-source (= 顧客の設定)。")


def _handle_sales(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or args.sales_cmd is None:
        print(_SALES_USAGE)
        return 0 if args.show_help else 2
    if (rc := _ensure_project()) is not None:
        return rc
    if args.sales_cmd == "target":
        if (args.member or "") == "list":
            env = {"BEACON_JSON": "1" if args.json else ""}
            return _run_commands_py(root, "sales_target_list", env)
        if not args.member:
            print("Usage: beacon sales target <user> <amount> | list")
            return 1
        env = {
            "BEACON_TARGET_MEMBER": args.member or "",
            "BEACON_TARGET_AMOUNT": args.amount or "",
        }
        return _run_commands_py(root, "sales_target", env)
    if args.sales_cmd == "identity":
        idc = args.id_cmd
        if getattr(args, "sid_help", False) or idc is None:
            print(_SALES_IDENTITY_USAGE)
            return 0 if getattr(args, "sid_help", False) else 2
        if idc == "add":
            if not args.label or not args.email:
                print("Usage: beacon sales identity add <label> --email <address>")
                return 1
            return _run_commands_py(root, "sales_account_add", {
                "BEACON_SEND_LABEL": args.label, "BEACON_SEND_EMAIL": args.email})
        if idc in ("list", "ls"):
            return _run_commands_py(root, "sales_account_list", {
                "BEACON_JSON": "1" if args.json else ""})
        if idc in ("remove", "rm"):
            if not args.label:
                print("Usage: beacon sales identity remove <label>")
                return 1
            return _run_commands_py(root, "sales_account_remove", {
                "BEACON_SEND_LABEL": args.label})
        if idc == "route":
            if not args.label or not args.service or not args.namespace:
                print("Usage: beacon sales identity route <label> --service "
                      "<gmail|calendar|drive> --namespace <ns> [--alias <account>]")
                return 1
            return _run_commands_py(root, "sales_account_route", {
                "BEACON_SEND_LABEL": args.label,
                "BEACON_SEND_SERVICE": args.service,
                "BEACON_SEND_NAMESPACE": args.namespace,
                "BEACON_SEND_ALIAS": args.alias_val})
        if idc == "resolve":
            if not args.service:
                print("Usage: beacon sales identity resolve [<label>] --service "
                      "<gmail|calendar|drive>   (<label> 省略時は既定の送信 identity)")
                return 1
            return _run_commands_py(root, "sales_account_resolve", {
                "BEACON_SEND_LABEL": args.label, "BEACON_SEND_SERVICE": args.service})
        if idc == "signature":
            if not args.label:
                print("Usage: beacon sales identity signature <label> "
                      "(--signature <text> | --clear)")
                return 1
            return _run_commands_py(root, "sales_account_signature", {
                "BEACON_SEND_LABEL": args.label,
                "BEACON_SEND_SIGNATURE": args.signature,
                "BEACON_SEND_SIGNATURE_CLEAR": "1" if args.clear else ""})
        if idc == "show":
            return _run_commands_py(root, "sales_identity_show", {
                "BEACON_JSON": "1" if args.json else ""})
        if idc == "set":
            if not args.identity:
                print("Usage: beacon sales identity set <label|email>")
                return 1
            return _run_commands_py(root, "sales_identity_set", {
                "BEACON_SEND_IDENTITY": args.identity})
        if idc == "check":
            if not args.from_addr:
                print("Usage: beacon sales identity check --from <address> [--label <label>]")
                return 1
            return _run_commands_py(root, "sales_identity_check", {
                "BEACON_SEND_FROM": args.from_addr, "BEACON_SEND_LABEL": args.label})
        print(_SALES_IDENTITY_USAGE)
        return 2
    if args.sales_cmd == "gmail-permalink":
        if not args.from_addr:
            print("Usage: beacon sales gmail-permalink --from <address> "
                  "--msgid <rfc822 Message-ID>")
            return 1
        return _run_commands_py(root, "sales_gmail_permalink", {
            "BEACON_SEND_FROM": args.from_addr, "BEACON_RFC822_MSGID": args.msgid})
    if args.sales_cmd == "reply-watch":
        if args.rw_cmd != "ensure":
            print("Usage: beacon sales reply-watch ensure   "
                  "(返信ウォッチャーを回す Operation を用意する; 冪等)")
            return 2
        return _run_commands_py(root, "sales_reply_watch_op_ensure", {})
    print(_SALES_USAGE)
    return 2


def _handle_meeting(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or args.mtg_cmd is None:
        print("Usage: beacon meeting [schedule|reschedule|end|cancel|list|ended] [options]")
        return 0 if args.show_help else 2
    if (rc := _ensure_project()) is not None:
        return rc

    cmd = args.mtg_cmd
    if cmd == "schedule":
        if not args.opp_id or not args.at:
            print("Usage: beacon meeting schedule <opp-id> --at <datetime> "
                  "[--end <datetime>] [--location <text>] [--event-id <id>] "
                  "[--calendar-ns <ns>] [--calendar-account <acct>] [--set-transition]")
            return 1
        env = {
            "BEACON_MTG_OPP": args.opp_id or "",
            "BEACON_MTG_AT": args.at or "",
            "BEACON_MTG_END": args.end or "",
            "BEACON_MTG_LOCATION": args.location or "",
            "BEACON_MTG_EVENT_ID": args.event_id or "",
            "BEACON_MTG_CAL_NS": args.calendar_ns or "",
            "BEACON_MTG_CAL_ACCT": args.calendar_account or "",
            "BEACON_MTG_SET_TRANSITION": "1" if args.set_transition else "",
        }
        return _run_commands_py(root, "meeting_schedule", env)
    if cmd == "reschedule":
        if not args.mtg_id or not args.at:
            print("Usage: beacon meeting reschedule <mtg-id> --at <datetime> "
                  "[--end <datetime>] [--event-id <id>] [--calendar-ns <ns>] "
                  "[--calendar-account <acct>] [--set-transition]")
            return 1
        env = {
            "BEACON_MTG_ID": args.mtg_id or "",
            "BEACON_MTG_AT": args.at or "",
            "BEACON_MTG_END": args.end or "",
            "BEACON_MTG_EVENT_ID": args.event_id or "",
            "BEACON_MTG_CAL_NS": args.calendar_ns or "",
            "BEACON_MTG_CAL_ACCT": args.calendar_account or "",
            "BEACON_MTG_SET_TRANSITION": "1" if args.set_transition else "",
        }
        return _run_commands_py(root, "meeting_reschedule", env)
    if cmd == "end":
        if not args.mtg_id:
            print("Usage: beacon meeting end <mtg-id>")
            return 1
        return _run_commands_py(root, "meeting_end", {"BEACON_MTG_ID": args.mtg_id or ""})
    if cmd == "cancel":
        if not args.mtg_id:
            print("Usage: beacon meeting cancel <mtg-id> "
                  "(--reason <text> | --acknowledge)")
            return 1
        return _run_commands_py(root, "meeting_cancel", {
            "BEACON_MTG_ID": args.mtg_id or "",
            "BEACON_REASON": args.reason or "",
            "BEACON_ACKNOWLEDGE": "1" if args.acknowledge else "",
        })
    if cmd in ("list", "ls"):
        env = {"BEACON_MTG_OPP": args.opp_id or "", "BEACON_JSON": "1" if args.json else ""}
        return _run_commands_py(root, "meeting_list", env)
    if cmd in ("list-ended", "ended"):
        if cmd == "ended":
            print("Note: 'beacon meeting ended' は 'beacon meeting list-ended' に改名"
                  "されました (e-3909: 書く end と読む ended の紛らわしさ解消)。"
                  "ended は当面 alias として動きます。", file=sys.stderr)
        env = {"BEACON_MTG_NOW": args.now or "", "BEACON_JSON": "1" if args.json else ""}
        return _run_commands_py(root, "meeting_ended", env)
    print("Usage: beacon meeting [schedule|reschedule|end|cancel|list [<opp-id>]|list-ended] [options]")
    return 2


_PHASE_USAGE = ("Usage: beacon phase "
                "[list [--json] | add <funnel> <name> [--index N] | "
                "rename <funnel> <old> <new> | move <funnel> <name> <index> | "
                "remove <funnel> <name>]   (<funnel> = account|opportunity|prospect)")


def _handle_phase(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or args.phase_cmd is None:
        print(_PHASE_USAGE)
        return 0 if args.show_help else 2
    if (rc := _ensure_project()) is not None:
        return rc

    cmd = args.phase_cmd
    if cmd == "list":
        env = {"BEACON_JSON": "1" if args.json else ""}
        return _run_commands_py(root, "phase_list", env)
    if cmd == "add":
        if not args.funnel or not args.name:
            print("Usage: beacon phase add <account|opportunity|prospect> "
                  "<name> [--index N]")
            return 1
        env = {"BEACON_FUNNEL_KIND": args.funnel or "",
               "BEACON_PHASE_NAME": args.name or "",
               "BEACON_PHASE_INDEX": args.index or ""}
        return _run_commands_py(root, "phase_add", env)
    if cmd == "rename":
        if not args.funnel or not args.old or not args.new:
            print("Usage: beacon phase rename <account|opportunity|prospect> "
                  "<old> <new>")
            return 1
        env = {"BEACON_FUNNEL_KIND": args.funnel or "",
               "BEACON_PHASE_OLD": args.old or "",
               "BEACON_PHASE_NEW": args.new or ""}
        return _run_commands_py(root, "phase_rename", env)
    if cmd == "move":
        if not args.funnel or not args.name or not args.index:
            print("Usage: beacon phase move <account|opportunity|prospect> "
                  "<name> <index>")
            return 1
        env = {"BEACON_FUNNEL_KIND": args.funnel or "",
               "BEACON_PHASE_NAME": args.name or "",
               "BEACON_PHASE_INDEX": args.index or ""}
        return _run_commands_py(root, "phase_move", env)
    if cmd in ("remove", "delete", "rm"):
        if not args.funnel or not args.name:
            print("Usage: beacon phase remove <account|opportunity|prospect> "
                  "<name>")
            return 1
        env = {"BEACON_FUNNEL_KIND": args.funnel or "",
               "BEACON_PHASE_NAME": args.name or ""}
        return _run_commands_py(root, "phase_remove", env)
    print(_PHASE_USAGE)
    return 2


_WATCH_USAGE = (
    "Usage: beacon watch "
    "[set <work-item-id> --channel <ch> [--thread <ref>] [--cadence <min>] | "
    "list [--awaiting] [--json] | clear <work-item-id>]")


def _handle_watch(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or args.watch_cmd is None:
        print(_WATCH_USAGE)
        return 0 if args.show_help else 2
    if (rc := _ensure_project()) is not None:
        return rc

    cmd = args.watch_cmd
    if cmd == "set":
        if not args.wi_id or not args.channel:
            print("Usage: beacon watch set <work-item-id> --channel <ch> "
                  "[--thread <ref>] [--cadence <minutes; default 60>]")
            return 1
        env = {"BEACON_WATCH_TARGET": args.wi_id or "",
               "BEACON_WATCH_CHANNEL": args.channel or "",
               "BEACON_WATCH_THREAD": args.thread or "",
               "BEACON_WATCH_CADENCE": args.cadence or ""}
        return _run_commands_py(root, "watch_set", env)
    if cmd in ("list", "ls"):
        env = {"BEACON_JSON": "1" if args.json else "",
               "BEACON_WATCH_AWAITING": "1" if args.awaiting else ""}
        return _run_commands_py(root, "watch_list", env)
    if cmd == "clear":
        if not args.wi_id:
            print("Usage: beacon watch clear <work-item-id>")
            return 1
        return _run_commands_py(root, "watch_clear",
                                {"BEACON_WATCH_TARGET": args.wi_id or ""})
    print(_WATCH_USAGE)
    return 2


def _handle_sync(root: Path, args: argparse.Namespace) -> int:
    if args.show_help:
        print("Usage: beacon sync")
        return 0
    if (rc := _ensure_project()) is not None:
        return rc
    return _run_commands_py(root, "sync", {})


def _handle_task(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or args.task_cmd is None:
        print(
            "Usage: beacon task [add|done|list|show|detail|update|cancel|delete] "
            "[options]"
        )
        return 0 if args.show_help else 2
    if (rc := _ensure_project()) is not None:
        return rc

    cmd = args.task_cmd
    if cmd == "add":
        env: Dict[str, str] = {"BEACON_DATE": _today()}
        if args.description is not None:
            env["BEACON_DESCRIPTION"] = args.description
        if args.ms_id is not None:
            env["BEACON_MS_ID"] = args.ms_id
        env["BEACON_TYPE"] = args.entry_type if args.entry_type else "task"
        if args.detail is not None:
            env["BEACON_DETAIL"] = args.detail
        if args.requested_by is not None:
            env["BEACON_REQUESTED_BY"] = args.requested_by
        if args.priority is not None:
            env["BEACON_PRIORITY"] = args.priority
        if args.allow_untriaged:
            env["BEACON_ALLOW_UNTRIAGED"] = "1"
        if args.motivation is not None:
            env["BEACON_MOTIVATION"] = args.motivation
        if args.acceptance_criteria is not None:
            env["BEACON_ACCEPTANCE_CRITERIA"] = args.acceptance_criteria
        if args.deadline is not None:
            env["BEACON_DEADLINE"] = args.deadline
        return _run_commands_py(root, "task_add", env)

    if cmd == "done":
        if not args.entry_id:
            print("Usage: beacon task done <entry-id> "
                  "(--reason <text> | --acknowledge) [-p <progress>] [--outcome <text>]")
            return 1
        env = {
            "BEACON_ENTRY_ID": args.entry_id,
            "BEACON_PROGRESS": args.progress or "",
            "BEACON_DECIDED_BY": args.decided_by or "",
            "BEACON_DONE_EVIDENCE": "\n".join(args.evidence or []),
            "BEACON_OUTCOME": args.outcome or "",
        }
        if args.reason is not None:
            env["BEACON_REASON"] = args.reason
        if args.acknowledge:
            env["BEACON_ACKNOWLEDGE"] = "1"
        if args.ac_verdicts:
            env["BEACON_AC_VERDICTS"] = "\n".join(args.ac_verdicts)
        if args.ac_waive:
            env["BEACON_AC_WAIVE"] = args.ac_waive
        return _run_commands_py(root, "task_done", env)

    if cmd in ("list", "ls"):
        env = {
            "BEACON_MS_ID": args.ms_id or "",
            "BEACON_JSON": "1" if args.json else "",
            "BEACON_ALL": "1" if args.all else "",
            "BEACON_TYPE_FILTER": args.type_filter or "",
        }
        return _run_commands_py(root, "task_list", env)

    if cmd == "next":
        env = {
            "BEACON_MS_ID": args.ms_id or "",
            "BEACON_JSON": "1" if args.json else "",
        }
        return _run_commands_py(root, "task_next", env)

    if cmd == "show":
        if not args.entry_id:
            print("Usage: beacon task show <entry-id> [--json]")
            return 1
        env = {
            "BEACON_ENTRY_ID": args.entry_id,
            "BEACON_JSON": "1" if args.json else "",
        }
        return _run_commands_py(root, "task_show", env)

    if cmd == "detail":
        if not args.entry_id:
            print("Usage: beacon task detail <entry-id> [detail-text]")
            return 1
        env = {
            "BEACON_ENTRY_ID": args.entry_id,
            "BEACON_DETAIL": args.detail_text or "",
        }
        return _run_commands_py(root, "task_detail", env)

    if cmd == "update":
        if not args.entry_id:
            print(
                "Usage: beacon task update <entry-id> [--description D] "
                "[--status S] [--detail D] [--ms MS] "
                "[--motivation TEXT] [--acceptance-criteria TEXT] "
                "[--behavior TEXT] [--priority P] [--json]"
            )
            return 1
        env = {
            "BEACON_ENTRY_ID": args.entry_id,
            "BEACON_JSON": "1" if args.json else "",
            "BEACON_DESCRIPTION": args.description or "",
            "BEACON_STATUS": args.status or "",
            "BEACON_DETAIL": args.detail or "",
            "BEACON_MS_ID": args.ms_id or "",
            "BEACON_MOTIVATION": args.motivation or "",
            "BEACON_ACCEPTANCE_CRITERIA": args.acceptance_criteria or "",
            "BEACON_BEHAVIOR": args.behavior or "",
            "BEACON_PRIORITY": args.priority or "",
            "BEACON_DEADLINE": args.deadline or "",
        }
        return _run_commands_py(root, "task_update", env)

    if cmd == "cancel":
        if not args.entry_id:
            print("Usage: beacon task cancel <entry-id> "
                  "(--reason <text> | --acknowledge)")
            return 1
        env = {
            "BEACON_ENTRY_ID": args.entry_id,
            "BEACON_REASON": args.reason or "",
            "BEACON_ACKNOWLEDGE": "1" if args.acknowledge else "",
        }
        return _run_commands_py(root, "task_cancel", env)

    if cmd == "delete":
        if not args.entry_id:
            print("Usage: beacon task delete <entry-id> [--json]")
            return 1
        env = {
            "BEACON_ENTRY_ID": args.entry_id,
            "BEACON_JSON": "1" if args.json else "",
        }
        return _run_commands_py(root, "task_delete", env)

    print(f"Unknown task subcommand: {cmd}")
    return 1


def _handle_milestone(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or args.ms_cmd is None:
        print(
            "Usage: beacon milestone "
            "[add|list|start|done|close|observe|show|update|graph|workspace|"
            "workspace-cleanup] [options]"
        )
        return 0 if args.show_help else 2
    cmd = args.ms_cmd
    if cmd == "purge":
        return _purge_dispatch(
            root, "milestone_purge", id_value=args.ms_id, id_env="BEACON_MS_ID",
            reason=args.reason, index=args.index, json_flag=args.json,
            usage="beacon milestone purge <ms-id> --reason <text> [--index <n>] [--json]",
        )

    if (rc := _ensure_project()) is not None:
        return rc

    if cmd == "add":
        env = {
            "BEACON_TITLE": args.title or "",
            "BEACON_TARGET_DATE": args.target_date or "",
            "BEACON_DESCRIPTION": args.description or "",
            "BEACON_PRIORITY": args.priority or "",
            "BEACON_OBJECTIVE": args.objective or "",
            "BEACON_ACCEPTANCE_CRITERIA": args.acceptance_criteria or "",
            "BEACON_OWNER": args.owner or "",
            "BEACON_ASSIGNEE": args.assignee or "",
        }
        if args.allow_untriaged:
            env["BEACON_ALLOW_UNTRIAGED"] = "1"
        return _run_commands_py(root, "milestone_add", env)

    if cmd in ("list", "ls"):
        return _run_commands_py(root, "milestone_list", {
            "BEACON_JSON": "1" if getattr(args, "json", False) else "",
            "BEACON_ALL": "1" if getattr(args, "all", False) else "",
            "BEACON_MS_FILTER": ",".join(getattr(args, "ms", []) or []),
        })

    if cmd == "start":
        if not args.ms_id:
            print("Usage: beacon milestone start <ms-id> [--no-branch] [--no-assignee]")
            return 1
        env = {
            "BEACON_MS_ID": args.ms_id,
            "BEACON_NO_BRANCH": "1" if getattr(args, "no_branch", False) else "",
            "BEACON_NO_ASSIGNEE": "1" if getattr(args, "no_assignee", False) else "",
        }
        return _run_commands_py(root, "milestone_start", env)

    if cmd in ("done", "close"):
        if not args.ms_id:
            print("Usage: beacon milestone done <ms-id> (--reason <text> | --acknowledge)")
            return 1
        env = {"BEACON_MS_ID": args.ms_id}
        if args.reason is not None:
            env["BEACON_REASON"] = args.reason
        if args.acknowledge:
            env["BEACON_ACKNOWLEDGE"] = "1"
        return _run_commands_py(root, "milestone_done", env)

    if cmd == "join":
        if not args.ms_id:
            print("Usage: beacon milestone join <ms-id> [--checkout]")
            return 1
        env = {
            "BEACON_MS_ID": args.ms_id,
            "BEACON_CHECKOUT": "1" if getattr(args, "checkout", False) else "",
        }
        return _run_commands_py(root, "milestone_join", env)

    if cmd == "observe":
        if not args.ms_id:
            print("Usage: beacon milestone observe <ms-id> (--reason <text> | --acknowledge)")
            return 1
        env = {"BEACON_MS_ID": args.ms_id}
        if args.reason is not None:
            env["BEACON_REASON"] = args.reason
        if args.acknowledge:
            env["BEACON_ACKNOWLEDGE"] = "1"
        return _run_commands_py(root, "milestone_observe", env)

    if cmd == "show":
        if not args.ms_id:
            print("Usage: beacon milestone show <ms-id> [--json]")
            return 1
        env = {
            "BEACON_MS_ID": args.ms_id,
            "BEACON_JSON": "1" if args.json else "",
        }
        return _run_commands_py(root, "milestone_show", env)

    if cmd == "update":
        if not args.ms_id:
            print("Usage: beacon milestone update <ms-id> [--title T] ...")
            return 1
        env = {
            "BEACON_MS_ID": args.ms_id,
            "BEACON_JSON": "1" if args.json else "",
            "BEACON_TITLE": args.title or "",
            "BEACON_PROGRESS": args.progress or "",
            "BEACON_TARGET_DATE": args.target_date or "",
            "BEACON_STATUS": args.status or "",
            "BEACON_DESCRIPTION": args.description or "",
            "BEACON_PRIORITY": args.priority or "",
            "BEACON_OBJECTIVE": args.objective or "",
            "BEACON_ACCEPTANCE_CRITERIA": args.acceptance_criteria or "",
            "BEACON_OWNER": args.owner or "",
            "BEACON_ASSIGNEE": args.assignee or "",
            "BEACON_REASON": args.reason or "",
        }
        return _run_commands_py(root, "milestone_update", env)

    if cmd == "graph":
        return _run_commands_py(
            root, "milestone_graph", {"BEACON_JSON": "1" if args.json else ""}
        )

    if cmd == "workspace":
        if not args.ms_id:
            print(
                "Usage: beacon milestone workspace <ms-id> "
                "[--executor ai|human] [--dir <path>] [--clear] [--no-git] [--json]"
            )
            return 1
        env = {
            "BEACON_MS_ID": args.ms_id,
            "BEACON_EXECUTOR": args.executor or "",
            "BEACON_WORKSPACE": args.workspace or "",
            "BEACON_CLEAR": "1" if args.clear else "",
            "BEACON_NO_GIT": "1" if args.no_git else "",
            "BEACON_JSON": "1" if args.json else "",
        }
        return _run_commands_py(root, "milestone_workspace", env)

    if cmd == "workspace-cleanup":
        if not args.ms_id:
            print(
                "Usage: beacon milestone workspace-cleanup <ms-id> "
                "[--merge-to <branch>] [--json]"
            )
            return 1
        env = {
            "BEACON_MS_ID": args.ms_id,
            "BEACON_MERGE_TO": args.merge_to or "",
            "BEACON_JSON": "1" if args.json else "",
        }
        return _run_commands_py(root, "milestone_workspace_cleanup", env)

    print(f"Unknown milestone subcommand: {cmd}")
    return 1


def _handle_doc(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or args.doc_cmd is None:
        print(
            "Usage: beacon doc [add|list|show|update|delete] [options]"
        )
        return 0 if args.show_help else 2
    if (rc := _ensure_project()) is not None:
        return rc

    cmd = args.doc_cmd
    if cmd == "add":
        if not args.title:
            print(
                "Usage: beacon doc add \"title\" [--scope core|spec|memo|retro|report] "
                "[--ms ms-id] [--op op-id] [--id slug] [--content text] [--json] "
                "[--bus-origin]\n"
                "  --bus-origin: refuse the write (persistence poisoning defense, "
                "ms-54 / e-1293)"
            )
            return 1
        env = {
            "BEACON_TITLE": args.title,
            "BEACON_DOC_ID": args.doc_id or "",
            "BEACON_CONTENT": args.content or "",
            "BEACON_SCOPE": args.scope or "",
            "BEACON_MS": args.doc_ms or "",
            "BEACON_OP": args.doc_op or "",
            "BEACON_JSON": "1" if args.json else "",
            "BEACON_BUS_ORIGIN": "1" if getattr(args, "bus_origin", False) else "",
        }
        return _run_commands_py(root, "doc_add", env)

    if cmd in ("list", "ls"):
        env = {
            "BEACON_JSON": "1" if args.json else "",
            "BEACON_SCOPE": args.scope or "",
            "BEACON_MS": args.doc_ms or "",
            "BEACON_OP": args.doc_op or "",
            "BEACON_TREK_ID": getattr(args, "doc_trek", "") or "",
            "BEACON_TARGET": getattr(args, "doc_target", "") or "",
        }
        return _run_commands_py(root, "doc_list", env)

    if cmd in ("show", "get"):
        if not args.doc_id:
            print("Usage: beacon doc show <doc-id> [--json]")
            return 1
        env = {
            "BEACON_DOC_ID": args.doc_id,
            "BEACON_JSON": "1" if args.json else "",
        }
        return _run_commands_py(root, "doc_show", env)

    if cmd == "update":
        if not args.doc_id:
            print(
                "Usage: beacon doc update <doc-id> [--title text] "
                "[--scope ...] [--ms ms-id] [--op op-id] [--content text] [--json] "
                "[--bus-origin]\n"
                "  --bus-origin: refuse the write (persistence poisoning defense, "
                "ms-54 / e-1293)"
            )
            return 1
        _doc_target = getattr(args, "doc_target", None)
        env = {
            "BEACON_DOC_ID": args.doc_id,
            "BEACON_TITLE": args.title or "",
            "BEACON_CONTENT": args.content or "",
            "BEACON_SCOPE": args.scope or "",
            "BEACON_MS": args.doc_ms or "",
            "BEACON_OP": args.doc_op or "",
            "BEACON_TARGET": _doc_target or "",
            "BEACON_TARGET_SET": "1" if _doc_target is not None else "",
            "BEACON_JSON": "1" if args.json else "",
            "BEACON_BUS_ORIGIN": "1" if getattr(args, "bus_origin", False) else "",
        }
        return _run_commands_py(root, "doc_update", env)

    if cmd in ("delete", "rm"):
        if not args.doc_id:
            print("Usage: beacon doc delete <doc-id>")
            return 1
        env = {
            "BEACON_DOC_ID": args.doc_id,
            "BEACON_JSON": "1" if args.json else "",
        }
        return _run_commands_py(root, "doc_delete", env)

    if cmd == "table":
        return _handle_doc_table(root, args)

    print(f"Unknown doc subcommand: {cmd}")
    return 1


def _handle_doc_table(root: Path, args: argparse.Namespace) -> int:
    sub = (args.table_cmd or "").strip()
    rest = list(args.rest or [])
    json_flag = "1" if args.json else ""

    if sub == "create":
        title = args.title or (rest[0] if rest else "")
        if not title or not args.columns:
            print("Usage: beacon doc table create \"title\" --columns '<json>' "
                  "[--scope ...] [--ms|--op|--target id] [--id slug] [--json]")
            return 1
        env = {
            "BEACON_TITLE": title, "BEACON_COLUMNS": args.columns,
            "BEACON_DOC_ID": args.table_doc_id or "", "BEACON_SCOPE": args.scope or "",
            "BEACON_MS": args.doc_ms or "", "BEACON_OP": args.doc_op or "",
            "BEACON_TARGET": args.doc_target or "", "BEACON_JSON": json_flag,
        }
        return _run_commands_py(root, "doc_table_create", env)

    if sub == "add-row":
        doc_id = args.table_doc_id or (rest[0] if rest else "")
        if not doc_id or not args.cells:
            print("Usage: beacon doc table add-row <doc-id> --cells '<json>' [--json]")
            return 1
        env = {"BEACON_DOC_ID": doc_id, "BEACON_CELLS": args.cells,
               "BEACON_JSON": json_flag}
        return _run_commands_py(root, "doc_table_add_row", env)

    if sub == "set-cell":
        doc_id = args.table_doc_id or (rest[0] if rest else "")
        row_id = rest[1] if len(rest) > 1 else ""
        col = rest[2] if len(rest) > 2 else ""
        value_set = args.cell_value is not None or len(rest) > 3
        value = (args.cell_value if args.cell_value is not None
                 else (rest[3] if len(rest) > 3 else ""))
        if not (doc_id and row_id and col):
            print("Usage: beacon doc table set-cell <doc-id> <row-id> <col-key> "
                  "<value> [--json]")
            return 1
        env = {"BEACON_DOC_ID": doc_id, "BEACON_ROW_ID": row_id,
               "BEACON_COL_KEY": col, "BEACON_VALUE": value,
               "BEACON_VALUE_SET": "1" if value_set else "",
               "BEACON_JSON": json_flag}
        return _run_commands_py(root, "doc_table_set_cell", env)

    if sub == "rm-row":
        doc_id = args.table_doc_id or (rest[0] if rest else "")
        row_id = rest[1] if len(rest) > 1 else ""
        if not (doc_id and row_id):
            print("Usage: beacon doc table rm-row <doc-id> <row-id> [--json]")
            return 1
        env = {"BEACON_DOC_ID": doc_id, "BEACON_ROW_ID": row_id,
               "BEACON_JSON": json_flag}
        return _run_commands_py(root, "doc_table_rm_row", env)

    if sub == "show":
        doc_id = args.table_doc_id or (rest[0] if rest else "")
        if not doc_id:
            print("Usage: beacon doc table show <doc-id> [--json]")
            return 1
        env = {"BEACON_DOC_ID": doc_id, "BEACON_JSON": json_flag}
        return _run_commands_py(root, "doc_table_show", env)

    print("Usage: beacon doc table [create|add-row|set-cell|rm-row|show]")
    return 2


def _handle_note(root: Path, args: argparse.Namespace) -> int:
    if args.show_help:
        print(
            "Usage: beacon note \"<text>\" [--context \"<label>\"] [--bus-origin]\n"
            "       beacon note list [--json] [--all] [--since-days <N>] [--limit <N>]\n"
            "       beacon note clear --yes [--include-other-sessions]\n"
            "       beacon note reap --yes [--include-untagged] [--since-min <N>]\n"
            "       beacon note restore\n"
            "       beacon note purge-probes [--confirm]   (-y / --yes も可)\n"
            "  --bus-origin: refuse the write (persistence poisoning defense, ms-54 / e-1293)"
        )
        return 0
    if (rc := _ensure_project()) is not None:
        return rc

    sub = args.text_or_sub
    if sub == "list":
        env = {
            "BEACON_JSON": "1" if args.json else "",
            "BEACON_NOTE_LIST_ALL": "1" if getattr(args, "note_list_all", False) else "",
            "BEACON_NOTE_LIST_SINCE_DAYS": str(
                getattr(args, "since_days", "") or ""),
            "BEACON_NOTE_LIST_LIMIT": str(getattr(args, "limit", "") or ""),
        }
        return _run_commands_py(root, "note_list", env)
    if sub == "reap":
        return _run_commands_py(
            root, "note_reap",
            {"BEACON_NOTE_REAP_YES": "1" if args.assume_yes else "",
             "BEACON_NOTE_REAP_UNTAGGED": "1" if getattr(args, "include_untagged", False) else "",
             "BEACON_NOTE_REAP_SINCE_MIN": str(getattr(args, "since_min", "") or "")},
        )
    if sub == "clear":
        return _run_commands_py(
            root, "note_clear",
            {"BEACON_NOTE_CLEAR_YES": "1" if args.assume_yes else "",
             "BEACON_NOTE_CLEAR_ALL": "1" if getattr(args, "note_all", False) else ""},
        )
    if sub == "restore":
        return _run_commands_py(root, "note_restore", {})
    if sub == "purge-probes":
        return _run_commands_py(
            root, "note_purge_probes",
            {"BEACON_NOTE_PURGE_CONFIRM": "1" if args.assume_yes else ""},
        )
    if not sub:
        print(
            "Usage: beacon note \"<text>\" [--context \"<label>\"] [--bus-origin]\n"
            "       beacon note list [--json] [--all] [--since-days <N>] [--limit <N>]\n"
            "       beacon note clear --yes [--include-other-sessions]\n"
            "       beacon note reap --yes [--include-untagged] [--since-min <N>]\n"
            "       beacon note restore\n"
            "       beacon note purge-probes [--confirm]   (-y / --yes も可)\n"
            "  --bus-origin: refuse the write (persistence poisoning defense, ms-54 / e-1293)"
        )
        return 1
    env = {
        "BEACON_NOTE_TEXT": sub,
        "BEACON_NOTE_CONTEXT": args.context or "",
        "BEACON_BUS_ORIGIN": "1" if getattr(args, "bus_origin", False) else "",
    }
    return _run_commands_py(root, "note_add", env)


_DECISION_USAGE = (
    "Usage: beacon decision record --what \"<決定>\" --evidence \"<link>\" [--rationale \"<なぜ>\"]\n"
    "                              [--kind log-backstop] [--decided-by <enum>]\n"
    "                              (--decided-by 省略時はセッション種別から導出:\n"
    "                               人間端末なら human-delegated、それ以外は autonomous-AI)\n"
    "                              [--related-task e-XXX] [--related-target ms-XX] [--file <path> [--supersedes <dec-xxxxxxxx>]] [--json]\n"
    "                              (--file を付けると、そのファイルの実装の理由として記録する。--rationale が要る。--supersedes は、古くなった理由を置き換える)\n"
    "       beacon decision list [--kind <kind>] [--session <sid>] [--target <id>] [--file <path>] [--limit N] [--json]\n"
    "       beacon decision show <dec-xxxxxxxx> [--json]  (短い ID やテスト名から 1 件引く)\n"
    "  --evidence は複数回指定可。decided_by を立てる一級決定は evidence 必須。\n"
    "  --session / --target は『このセッション / この作業対象で下した判断』に絞る (ms-164)。"
)


_TOOL_USAGE = (
    "Usage: beacon tool add <道具名> --purpose \"<何のために使うか>\" --effect <read-only|state-change|outward>\n"
    "                        [--record <save|evidence> [--grain <each|turn>] | --no-record \"<記録しない理由>\"] [--json]\n"
    "                        (--record / --no-record を省くと記録先は『未判断』として載る\n"
    "                         = 黙って『記録しない』にはならない)\n"
    "       beacon tool list [--undecided] [--json]\n"
    "       beacon tool show <道具名> [--json]\n"
    "       beacon tool remove <道具名> [--json]\n"
    "       beacon tool lookup \"<用途>\" [--json]          (用途から道具を引く; ms-180 e-7006)\n"
    "       beacon tool used <道具名> [--summary \"<1 回分>\"] [--record <save|evidence>]\n"
    "                        [--target <id>] [--url <url>] [--no-ledger-check] [--json]\n"
    "                        (利用 1 回を証跡として記録する職種中立の口; ms-180 e-7004)\n"
    "       beacon tool unregistered [--clear] [--json]  (台帳に無いまま使われた道具; ms-180 e-7002)\n"
    "  真値は .beacon/tools.json (ローカル)。読み取りはネットワークを伴わず、クラウドへは\n"
    "  一方向ミラー (doc: tool-ledger) として同期する。Bash / Write / Edit / WebFetch / Task は\n"
    "  read-only として登録できない (ms-169 の承認ゲートがこの判定に依っているため)。"
)


_TOOL_SUBCOMMAND_FLAGS = {
    "add": {"purpose", "effect", "record", "grain", "no_record"},
    "list": {"undecided"},
    "ls": {"undecided"},
    "show": set(),
    "remove": set(),
    "rm": set(),
    "lookup": set(),
    "used": {"summary", "record", "target", "url", "no_ledger_check"},
    "unregistered": {"clear"},
}

_TOOL_FLAG_SPELLING = {
    "purpose": "--purpose", "effect": "--effect", "record": "--record",
    "grain": "--grain", "no_record": "--no-record", "undecided": "--undecided",
    "clear": "--clear", "summary": "--summary", "target": "--target",
    "url": "--url", "no_ledger_check": "--no-ledger-check",
}


def _tool_flags_given(args: argparse.Namespace) -> set:
    given = set()
    for dest in _TOOL_FLAG_SPELLING:
        value = getattr(args, dest, None)
        if value not in (None, "", False):
            given.add(dest)
    return given


def _handle_tool(root: Path, args: argparse.Namespace) -> int:
    if args.show_help:
        print(_TOOL_USAGE)
        return 0
    if (rc := _ensure_project()) is not None:
        return rc
    json_flag = "1" if args.json else ""
    subc = args.tool_cmd
    allowed = _TOOL_SUBCOMMAND_FLAGS.get(subc)
    if allowed is not None:
        stray = sorted(_tool_flags_given(args) - allowed)
        if stray:
            names = ", ".join(_TOOL_FLAG_SPELLING[d] for d in stray)
            print(f"Error: {names} は 'beacon tool {subc}' では使えません。",
                  file=sys.stderr)
            print(_TOOL_USAGE, file=sys.stderr)
            return 2
    if subc == "add":
        return _run_commands_py(root, "tool_add", {
            "BEACON_TOOL_NAME": args.name or "",
            "BEACON_TOOL_PURPOSE": args.purpose or "",
            "BEACON_TOOL_EFFECT": args.effect or "",
            "BEACON_TOOL_RECORD": args.record or "",
            "BEACON_TOOL_NO_RECORD": args.no_record or "",
            "BEACON_TOOL_GRAIN": args.grain or "",
            "BEACON_JSON": json_flag,
        })
    if subc in ("list", "ls"):
        return _run_commands_py(root, "tool_list", {
            "BEACON_TOOL_UNDECIDED": "1" if args.undecided else "",
            "BEACON_JSON": json_flag,
        })
    if subc == "show":
        return _run_commands_py(root, "tool_show", {
            "BEACON_TOOL_NAME": args.name or "", "BEACON_JSON": json_flag})
    if subc in ("remove", "rm"):
        return _run_commands_py(root, "tool_remove", {
            "BEACON_TOOL_NAME": args.name or "", "BEACON_JSON": json_flag})
    if subc == "lookup":
        return _run_commands_py(root, "tool_lookup", {
            "BEACON_TOOL_QUERY": args.name or "", "BEACON_JSON": json_flag})
    if subc == "used":
        return _run_commands_py(root, "tool_used", {
            "BEACON_TOOL_NAME": args.name or "",
            "BEACON_TOOL_SUMMARY": args.summary or "",
            "BEACON_TOOL_RECORD": args.record or "",
            "BEACON_TOOL_TARGET": args.target or "",
            "BEACON_TOOL_URL": args.url or "",
            "BEACON_TOOL_NO_LEDGER_CHECK": "1" if args.no_ledger_check else "",
            "BEACON_JSON": json_flag,
        })
    if subc == "unregistered":
        return _run_commands_py(root, "tool_unregistered", {
            "BEACON_TOOL_CLEAR": "1" if args.clear else "",
            "BEACON_JSON": json_flag})
    print(_TOOL_USAGE)
    return 1


def _handle_decision(root: Path, args: argparse.Namespace) -> int:
    if args.show_help:
        print(_DECISION_USAGE)
        return 0
    if (rc := _ensure_project()) is not None:
        return rc
    if args.decision_cmd == "record":
        env = {
            "BEACON_DECISION_WHAT": args.what or "",
            "BEACON_DECISION_KIND": args.kind or "",
            "BEACON_DECISION_RATIONALE": args.rationale or "",
            "BEACON_DECISION_DECIDED_BY": args.decided_by or "",
            "BEACON_DECISION_EVIDENCE": "\n".join(args.evidence or []),
            "BEACON_DECISION_RELATED_TASK": args.related_task or "",
            "BEACON_DECISION_RELATED_TARGET": args.related_target or "",
            "BEACON_DECISION_SUPERSEDES": args.supersedes or "",
            "BEACON_DECISION_FILE": "\n".join(args.file or []),
            "BEACON_JSON": "1" if args.json else "",
        }
        return _run_commands_py(root, "decision_record", env)
    if args.decision_cmd == "list":
        env = {
            "BEACON_DECISION_KIND": args.kind or "",
            "BEACON_DECISION_LIMIT": args.limit or "",
            "BEACON_DECISION_SESSION": args.session or "",
            "BEACON_DECISION_TARGET": args.target or "",
            "BEACON_DECISION_FILE": "\n".join(args.file or []),
            "BEACON_JSON": "1" if args.json else "",
        }
        return _run_commands_py(root, "decision_list", env)
    if args.decision_cmd == "show":
        return _run_commands_py(root, "decision_show", {
            "BEACON_DECISION_REF": args.ref or "",
            "BEACON_JSON": "1" if args.json else "",
        })
    print(_DECISION_USAGE)
    return 1


_SCENARIO_USAGE = (
    "Usage: beacon scenario run <scenario.json> [--json]\n"
    "       beacon scenario save <scenario.json> [--json]   # input must be JSON\n"
    "       beacon scenario list [--ms <ms-id>] [--json]\n"
    "       beacon scenario replay [--ms <ms-id>] [--attainment] [--json]\n"
    "         (default: CI regression, exit 1 on failure; --attainment: evidence only, exit 0)"
)


def _handle_scenario(root: Path, args: argparse.Namespace) -> int:
    if args.show_help:
        print(_SCENARIO_USAGE)
        return 0
    if (rc := _ensure_project()) is not None:
        return rc
    subc = args.scenario_cmd
    json_flag = "1" if args.json else ""
    if subc == "run":
        if not args.path:
            print(_SCENARIO_USAGE)
            return 2
        return _run_commands_py(root, "scenario_run",
                                {"BEACON_SCENARIO_PATH": args.path,
                                 "BEACON_JSON": json_flag})
    if subc == "save":
        if not args.path:
            print(_SCENARIO_USAGE)
            return 2
        return _run_commands_py(root, "scenario_save",
                                {"BEACON_SCENARIO_PATH": args.path,
                                 "BEACON_JSON": json_flag})
    if subc in ("list", "ls"):
        return _run_commands_py(root, "scenario_list",
                                {"BEACON_SCENARIO_MS": args.ms or "",
                                 "BEACON_JSON": json_flag})
    if subc == "replay":
        return _run_commands_py(root, "scenario_replay",
                                {"BEACON_SCENARIO_MS": args.ms or "",
                                 "BEACON_SCENARIO_ATTAINMENT":
                                     "1" if getattr(args, "attainment", False) else "",
                                 "BEACON_JSON": json_flag})
    if subc:
        print(f"Error: unknown scenario subcommand: '{subc}' "
              "(expected run|save|list|replay)")
    print(_SCENARIO_USAGE)
    return 1


def _handle_trigger(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or args.trigger_cmd is None:
        print("Usage: beacon trigger [fire|check|clear] <name> [message]")
        return 0 if args.show_help else 2
    if (rc := _ensure_project()) is not None:
        return rc

    cmd = args.trigger_cmd
    if cmd == "fire":
        env = {
            "BEACON_TRIGGER_NAME": args.name or "",
            "BEACON_TRIGGER_MESSAGE": args.message or "",
        }
        return _run_commands_py(root, "trigger_fire", env)
    if cmd == "check":
        return _run_commands_py(root, "trigger_check", {})
    if cmd == "clear":
        env = {"BEACON_TRIGGER_NAME": args.name or ""}
        return _run_commands_py(root, "trigger_clear", env)
    return 1


_SINCE_FORMS_FALLBACK = (
    "today", "yesterday", "this-week", "last-week", "this-month",
    "<N>d", "<N>w", "<N>h", "<N>m", "YYYY-MM-DD",
    "YYYY-MM-DD..YYYY-MM-DD",
)


def _ensure_lib_on_path() -> None:
    import sys as _sys
    _lib_path = str(Path(__file__).resolve().parents[1] / "lib")
    if _lib_path not in _sys.path:
        _sys.path.insert(0, _lib_path)


def _since_forms() -> tuple:
    try:
        _ensure_lib_on_path()
        import date_window as _dw
        return tuple(_dw.SINCE_FORMS)
    except Exception:
        return _SINCE_FORMS_FALLBACK


_RECAP_USAGE = (
    "Usage:\n"
    "  beacon recap projects [--since <period>] [--from A --to B] [--limit N] [--json]\n"
    "      Which of your projects moved in the period (movers only).\n"
    "  beacon recap targets  [--project <id>] [--since <period>] [--from A --to B]\n"
    "                        [--evidence N] [--limit N] [--json]\n"
    "      Which Targets of one project progressed, and the evidence.\n"
    "      --project reads another project without changing directory.\n"
    "\n"
    "  <period>: today | yesterday | this-week | last-week | this-month |\n"
    "            Nd | Nw | Nh | Nm | YYYY-MM-DD | YYYY-MM-DD..YYYY-MM-DD\n"
    "            (default: 7d; --since and --from/--to are mutually exclusive)"
)


def _handle_recap(root: Path, args: argparse.Namespace) -> int:
    recap_cmd = getattr(args, "recap_cmd", None)
    if args.show_help or recap_cmd is None:
        print(_RECAP_USAGE)
        return 0
    if (rc := _ensure_project()) is not None:
        return rc
    env = {
        "BEACON_SINCE": getattr(args, "recap_since", "") or "",
        "BEACON_FROM": getattr(args, "from_date", "") or "",
        "BEACON_TO": getattr(args, "to_date", "") or "",
        "BEACON_LIMIT": getattr(args, "limit", "") or "",
        "BEACON_JSON": "1" if getattr(args, "json", False) else "",
    }
    if recap_cmd == "targets":
        env["BEACON_RECAP_PROJECT"] = getattr(args, "recap_project", "") or ""
        env["BEACON_EVIDENCE"] = getattr(args, "recap_evidence", "") or ""
        return _run_commands_py(root, "recap_targets", env)
    if recap_cmd == "projects":
        stray = getattr(args, "recap_project", "") or ""
        if stray:
            print("beacon recap projects: --project is not accepted (it "
                  "already spans every project you own). Use: beacon recap "
                  f"targets --project {stray}", file=sys.stderr)
            return 1
        return _run_commands_py(root, "recap_projects", env)
    print(_RECAP_USAGE)
    return 1


def _handle_search(root: Path, args: argparse.Namespace) -> int:
    if args.show_help:
        print("Usage: beacon search \"query\" [--ms id] [--op id] [--scope ...] [--json] ...")
        return 0
    if (rc := _ensure_project()) is not None:
        return rc
    env = {
        "BEACON_QUERY": args.query or "",
        "BEACON_MS_ID": args.ms_id or "",
        "BEACON_OPERATION_ID": args.op_id or "",
        "BEACON_ENTRY_ID": args.entry_id or "",
        "BEACON_SCOPE": args.scope or "",
        "BEACON_ASSIGNEE": args.assignee or "",
        "BEACON_OWNER": args.owner or "",
        "BEACON_FROM": args.from_date or "",
        "BEACON_TO": args.to_date or "",
        "BEACON_TYPE": args.type or "",
        "BEACON_STATUS": args.status or "",
        "BEACON_PRIORITY": args.priority or "",
        "BEACON_LIMIT": args.limit or "",
        "BEACON_OFFSET": args.offset or "",
        "BEACON_JSON": "1" if args.json else "",
    }
    return _run_commands_py(root, "search", env)


def _handle_cycle(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or args.cycle_cmd is None:
        print("Usage: beacon cycle status [--json]")
        return 0 if args.show_help else 2
    if (rc := _ensure_project()) is not None:
        return rc
    if args.cycle_cmd == "status":
        env = {"BEACON_JSON": "1" if args.json else ""}
        return _run_commands_py(root, "cycle_status", env)
    return 1


def _handle_push(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or args.push_cmd is None:
        print(
            "Usage: beacon push record [--from <hash>] [--to <hash>] "
            "[--desc <text>] [-m <ms-id>]\n"
            "       beacon push list [--json]"
        )
        return 0 if args.show_help else 2
    if (rc := _ensure_project()) is not None:
        return rc

    if args.push_cmd == "record":
        mode = "prepare" if args.prepare else ("finalize" if args.finalize else "")
        env = {
            "BEACON_MODE": mode,
            "BEACON_FROM": args.from_hash or "",
            "BEACON_TO": args.to_hash or "",
            "BEACON_BRANCH": args.branch or "",
            "BEACON_DESCRIPTION": args.desc or "",
            "BEACON_MS": args.ms_id or "",
        }
        return _run_commands_py(root, "push_record", env)
    if args.push_cmd == "list":
        env = {"BEACON_JSON": "1" if args.json else ""}
        return _run_commands_py(root, "push_list", env)
    return 1


def _handle_deploy(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or args.deploy_cmd is None:
        print(
            "Usage: beacon deploy record [--env <env>] [--revision <rev>] "
            "[--semver <v1.0.0>] [--desc <text>]\n"
            "       beacon deploy list [--env <env>] [--json]"
        )
        return 0 if args.show_help else 2
    if (rc := _ensure_project()) is not None:
        return rc
    if args.deploy_cmd == "record":
        mode = "prepare" if args.prepare else ("finalize" if args.finalize else "")
        env = {
            "BEACON_MODE": mode,
            "BEACON_REVISION": args.revision or "",
            "BEACON_SEMVER": args.semver or "",
            "BEACON_DESCRIPTION": args.desc or "",
            "BEACON_HASH": args.hash or "",
            "BEACON_DATE": args.date or "",
            "BEACON_INSERT_BEFORE": args.insert_before or "",
            "BEACON_TYPE": args.type or "",
            "BEACON_ENVIRONMENT": args.env or "",
        }
        return _run_commands_py(root, "deploy_record", env)
    if args.deploy_cmd == "list":
        env = {
            "BEACON_JSON": "1" if args.json else "",
            "BEACON_ENVIRONMENT": args.env or "",
        }
        return _run_commands_py(root, "deploy_list", env)
    return 1


def _handle_entry(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or args.entry_cmd is None:
        print("Usage: beacon entry move <entry-id> -t <task-id> | -m <ms-id>")
        print("       beacon entry purge <e-id> --reason <text> [--index <n>]")
        return 0 if args.show_help else 2
    if args.entry_cmd == "purge":
        return _purge_dispatch(
            root, "entry_purge", id_value=args.entry_id, id_env="BEACON_ENTRY_ID",
            reason=args.reason, index=args.index, json_flag=args.json,
            usage="beacon entry purge <e-id> --reason <text> [--index <n>] [--json]",
        )
    if (rc := _ensure_project()) is not None:
        return rc
    if args.entry_cmd == "move":
        env = {
            "BEACON_ENTRY_ID": args.entry_id or "",
            "BEACON_TASK_ID": args.task_id or "",
            "BEACON_MS_ID": args.ms_id or "",
        }
        return _run_commands_py(root, "entry_move", env)
    return 1


def _handle_operation(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or args.op_cmd is None:
        print("Usage: beacon operation purge <op-id> --reason <text> [--index <n>]")
        print("       beacon operation envelope verify <op-id> <action> [--json]")
        print("  (Full operation management is available via the bash CLI.)")
        return 0 if args.show_help else 2
    if args.op_cmd == "purge":
        return _purge_dispatch(
            root, "operation_purge", id_value=args.op_id, id_env="BEACON_OP_ID",
            reason=args.reason, index=args.index, json_flag=args.json,
            usage="beacon operation purge <op-id> --reason <text> [--index <n>] [--json]",
        )
    if args.op_cmd == "envelope":
        env_sub = getattr(args, "op_envelope_cmd", None)
        if env_sub is None:
            print("Usage: beacon operation envelope verify <op-id> <action> [--json]")
            return 2
        if env_sub == "verify":
            op_id = (getattr(args, "op_id", "") or "").strip()
            action = (getattr(args, "action", "") or "").strip()
            if not op_id or not action:
                _eprint(
                    "Usage: beacon operation envelope verify <op-id> <action> [--json]"
                )
                return 2
            return _run_commands_py(root, "operation_envelope_verify", {
                "BEACON_OPERATION_ID": op_id,
                "BEACON_ACTION": action,
                "BEACON_JSON": "1" if getattr(args, "json", False) else "",
            })
        _eprint(f"Unknown operation envelope subcommand: {env_sub}")
        return 2
    return 1


def _handle_project(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or args.project_cmd is None:
        print("Usage: beacon project archive|unarchive|dump")
        return 0 if args.show_help else 2
    if (rc := _ensure_project()) is not None:
        return rc
    if args.project_cmd == "archive":
        return _run_commands_py(root, "project_archive", {})
    if args.project_cmd == "unarchive":
        return _run_commands_py(root, "project_unarchive", {})
    if args.project_cmd == "dump":
        return _run_commands_py(root, "project_dump", {})
    return 1



def _handle_doctor(root: Path, args: argparse.Namespace) -> int:
    return _run_commands_py(root, "doctor", {})


def _handle_view(root: Path, args: argparse.Namespace) -> int:
    return _run_commands_py(root, "view", {
        "BEACON_VIEW_PORT": getattr(args, "port", "") or "",
        "BEACON_VIEW_NO_OPEN": "1" if getattr(args, "view_no_open", False) else "",
        "BEACON_VIEW_HOST": getattr(args, "host", "") or "",
        "BEACON_VIEW_EXPOSE": "1" if getattr(args, "view_expose", False) else "",
        "BEACON_JSON": "1" if getattr(args, "json", False) else "",
        "BEACON_VIEW_NO_REUSE": "1" if getattr(args, "view_no_reuse", False) else "",
        "BEACON_VIEW_IDLE_TIMEOUT": getattr(args, "view_idle_timeout", "") or "",
    })


def _handle_pr(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or args.pr_cmd is None:
        print(
            "Usage: beacon pr [create|add|show|review|approve|request-changes|reject|merge|close|request-review]"
        )
        return 0 if args.show_help else 2
    if (rc := _ensure_project()) is not None:
        return rc
    cmd = args.pr_cmd
    json_env = "1" if getattr(args, "json", False) else ""

    if cmd == "show":
        if not args.ident:
            print("Usage: beacon pr show <entry-id|pr-number|url> [--json]")
            return 1
        return _run_commands_py(
            root, "pr_show", {"BEACON_PR_IDENT": args.ident, "BEACON_JSON": json_env}
        )
    if cmd == "add":
        if not args.url:
            print(
                "Usage: beacon pr add <github-url> [-m <ms-id>] "
                "[--intent \"text\"] [--author user]"
            )
            return 1
        return _run_commands_py(
            root,
            "pr_add",
            {
                "BEACON_URL": args.url,
                "BEACON_MS_ID": args.ms_id or "",
                "BEACON_INTENT": args.intent or "",
                "BEACON_AUTHOR": args.author or "",
                "BEACON_DATE": _today(),
                "BEACON_JSON": json_env,
            },
        )
    if cmd == "close":
        if not args.entry_id:
            print("Usage: beacon pr close <entry-id> [--json]")
            return 1
        return _run_commands_py(
            root, "pr_close",
            {"BEACON_ENTRY_ID": args.entry_id, "BEACON_JSON": json_env},
        )
    if cmd in ("approve", "reject", "request-changes"):
        if not args.entry_id:
            print(f"Usage: beacon pr {cmd} <entry-id> [--rationale \"text\"] "
                  "[--evidence \"link\"] [--json]")
            return 1
        subcmd = "pr_" + cmd.replace("-", "_")
        return _run_commands_py(
            root, subcmd,
            {
                "BEACON_ENTRY_ID": args.entry_id,
                "BEACON_RATIONALE": args.rationale or "",
                "BEACON_EVIDENCE": getattr(args, "evidence", "") or "",
                "BEACON_JSON": json_env,
            },
        )
    if cmd == "create":
        gh_args_json = json.dumps(args.gh_args or [], ensure_ascii=False)
        return _run_commands_py(
            root, "pr_create",
            {
                "BEACON_MS_ID": args.ms_id or "",
                "BEACON_INTENT": args.intent or "",
                "BEACON_GH_ARGS_JSON": gh_args_json,
            },
        )
    if cmd == "request-review":
        if not args.entry_id:
            print("Usage: beacon pr request-review <entry-id> [--json]")
            return 1
        return _run_commands_py(
            root, "pr_request_review",
            {"BEACON_ENTRY_ID": args.entry_id, "BEACON_JSON": json_env},
        )
    if cmd == "review":
        print("beacon pr review is now handled by the /review Claude Code Skill.")
        print("Use: /review <PR-number>")
        return 0
    if cmd == "merge":
        if not args.entry_id:
            print("Usage: beacon pr merge <entry-id> [--skip-reviews \"理由\"] [--json]")
            return 1
        return _run_commands_py(
            root, "pr_merge",
            {"BEACON_ENTRY_ID": args.entry_id, "BEACON_JSON": json_env,
             "BEACON_SKIP_REVIEWS": "" if args.skip_reviews is None else "1",
             "BEACON_SKIP_REVIEWS_REASON": args.skip_reviews or ""},
        )
    print(f"Unknown pr subcommand: {cmd}")
    return 1


def _handle_issue(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or args.issue_cmd is None:
        print(
            "Usage: beacon issue import <number> [-m <ms-id>]\n"
            "       beacon issue sync [-m <ms-id>]\n"
            "       beacon issue list [--json]"
        )
        return 0 if args.show_help else 2
    if (rc := _ensure_project()) is not None:
        return rc
    cmd = args.issue_cmd
    json_env = "1" if getattr(args, "json", False) else ""

    if cmd == "import":
        if not args.issue_number:
            print("Usage: beacon issue import <number> [-m <ms-id>] [--json]")
            return 1
        return _run_commands_py(
            root, "issue_import",
            {
                "BEACON_ISSUE_NUMBER": args.issue_number,
                "BEACON_MS_ID": args.ms_id or "",
                "BEACON_JSON": json_env,
            },
        )
    if cmd == "sync":
        return _run_commands_py(
            root, "issue_sync", {"BEACON_MS_ID": args.ms_id or ""}
        )
    if cmd == "list":
        return _run_commands_py(root, "issue_list", {"BEACON_JSON": json_env})
    print(f"Unknown issue subcommand: {cmd}")
    return 1


def _handle_member(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or args.member_cmd is None:
        print(
            "Usage: beacon member [add|list|remove|role]\n"
            "  add <id> [--name N] [--email E] [--role R]\n"
            "  list [--json]\n"
            "  remove <id> --reason <text>\n"
            "  role <id> <owner|maintainer|contributor|viewer>"
        )
        return 0 if args.show_help else 2
    if (rc := _ensure_project()) is not None:
        return rc
    cmd = args.member_cmd
    json_env = "1" if getattr(args, "json", False) else ""

    if cmd == "add":
        if not args.member_id:
            print(
                "Usage: beacon member add <id> [--name N] [--email E] "
                "[--role owner|maintainer|contributor|viewer] [--json]"
            )
            return 1
        return _run_commands_py(
            root, "member_add",
            {
                "BEACON_MEMBER_ID": args.member_id,
                "BEACON_MEMBER_NAME": args.member_name or "",
                "BEACON_MEMBER_EMAIL": args.member_email or "",
                "BEACON_MEMBER_ROLE": args.member_role or "contributor",
                "BEACON_JSON": json_env,
            },
        )
    if cmd in ("list", "ls"):
        return _run_commands_py(root, "member_list", {"BEACON_JSON": json_env})
    if cmd in ("remove", "rm"):
        if not args.member_id:
            print("Usage: beacon member remove <id> --reason <text> [--json]")
            return 1
        return _run_commands_py(
            root, "member_remove",
            {
                "BEACON_MEMBER_ID": args.member_id,
                "BEACON_REASON": args.reason or "",
                "BEACON_JSON": json_env,
            },
        )
    if cmd == "role":
        if not args.member_id or not args.new_role:
            print(
                "Usage: beacon member role <id> "
                "<owner|maintainer|contributor|viewer>"
            )
            return 1
        return _run_commands_py(
            root, "member_role",
            {
                "BEACON_MEMBER_ID": args.member_id,
                "BEACON_MEMBER_ROLE": args.new_role,
            },
        )
    print(f"Unknown member subcommand: {cmd}")
    return 1


def _handle_cloud(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or args.cloud_cmd is None:
        print(
            "Usage: beacon cloud [list|status|open <id>|join <id>]\n"
            "  list                 List cloud projects\n"
            "  status               Show current cloud mode + project_id\n"
            "  open <project-id>    Bind cwd to a cloud project + open Web UI\n"
            "  join <project-id>    Bind cwd to a cloud project (no UI launch)\n"
            "\n"
            "Sandbox / verification only (e-1861, ms-61):\n"
            "  off --confirm <id>   Disable cloud sync (archives cloud.json into .beacon/.trash/)"
        )
        return 0 if args.show_help else 2

    cmd = args.cloud_cmd
    if cmd == "list":
        return _run_commands_py(root, "cloud_list", {})
    if cmd == "status":
        return _run_commands_py(root, "cloud_status", {})
    if cmd == "join":
        if not args.project_id:
            print("Usage: beacon cloud join <project-id>")
            return 1
        return _run_commands_py(
            root, "cloud_join", {"BEACON_CLOUD_PROJECT_ID": args.project_id}
        )
    if cmd == "upload-initial":
        return _run_commands_py(
            root, "cloud_push",
            {"BEACON_FORCE": "1" if getattr(args, "force", False) else ""},
        )
    if cmd == "migrate-from-local":
        if not args.confirm:
            _eprint(
                "Usage: beacon cloud migrate-from-local --confirm <project_id> "
                "[--force-after-review]"
            )
            return 1
        return _run_commands_py(
            root, "cloud_migrate_from_local",
            {"BEACON_CONFIRM": args.confirm,
             "BEACON_FORCE": "1" if getattr(args, "force", False) else ""},
        )
    if cmd == "off":
        cloud_path = Path(".beacon/cloud.json")
        if not cloud_path.exists():
            print("Not in cloud mode (no .beacon/cloud.json found).")
            return 0
        try:
            import json as _json
            expected_pid = _json.loads(
                cloud_path.read_text(encoding="utf-8")
            ).get("project_id", "")
        except (OSError, ValueError):
            expected_pid = ""
        if not expected_pid:
            _eprint("Error: .beacon/cloud.json is malformed (no project_id).")
            return 1
        given_pid = getattr(args, "confirm", "") or ""
        if given_pid != expected_pid:
            print("Refusing to disable cloud sync without two-factor confirmation.")
            print()
            print("  Sandbox / verification only — Beacon assumes cloud mode in production.")
            print(f"  To disable: beacon cloud off --confirm \"{expected_pid}\"")
            print()
            print("  This guard exists because a 2026-06-15 incident (e-1776) saw a")
            print("  sub-agent silently flip cloud → local and trigger a data-loss panic.")
            return 1
        from datetime import datetime as _dt
        trash_dir = Path(".beacon/.trash")
        trash_dir.mkdir(parents=True, exist_ok=True)
        ts = _dt.now().strftime("%Y%m%d-%H%M%S")
        dest = trash_dir / f"cloud.json.disabled-{ts}"
        try:
            cloud_path.rename(dest)
        except OSError as exc:
            _eprint(f"Error archiving cloud.json: {exc}")
            return 1
        print("Cloud sync disabled for this directory.")
        print(f"  .beacon/cloud.json -> {dest}")
        print(f"  To re-enable: beacon cloud join {expected_pid}  (or beacon cloud setup)")
        return 0
    if cmd == "open":
        if not args.project_id:
            print("Usage: beacon cloud open <project-id>")
            return 1
        return _do_cloud_open(root, args.project_id, args.no_browser)
    print(f"Unknown cloud subcommand: {cmd}")
    return 1


def _do_cloud_open(root: Path, project_id: str, no_browser: bool) -> int:
    rc = _run_commands_py(
        root, "cloud_check_project", {}, extra_args=[project_id]
    )
    if rc != 0:
        _eprint(
            f"Error: project {project_id!r} not found in cloud "
            f"(or you don't have access). Try `beacon cloud list`."
        )
        return rc

    cloud_path = Path(".beacon/cloud.json")
    existing_id = ""
    if cloud_path.exists():
        try:
            import json as _json
            existing_id = _json.loads(
                cloud_path.read_text(encoding="utf-8")
            ).get("project_id", "")
        except (OSError, ValueError):
            existing_id = ""
    if existing_id and existing_id != project_id:
        _eprint(
            f"Warning: .beacon/cloud.json already points to "
            f"{existing_id!r}; overwriting with {project_id!r}."
        )

    api_url = "https://beacon-ai.dev"
    try:
        _ensure_lib_on_path()
        import profile as _profile
        api_url = _profile.resolve_active_profile().api_url
    except Exception:
        pass

    Path(".beacon").mkdir(exist_ok=True)
    cloud_path.write_text(
        '{\n  "project_id": "' + project_id + '",\n'
        '  "api_url": "' + api_url + '"\n}\n',
        encoding="utf-8",
    )
    project_file = os.environ.get(
        "BEACON_PROJECT_FILE", ".beacon/project.json"
    )
    if not Path(project_file).exists():
        Path(project_file).write_text(
            '{"name":"cloud","milestones":[]}\n', encoding="utf-8"
        )

    print(f"Bound this directory to cloud project {project_id!r}.")

    web_url = f"{api_url}/?project={project_id}"
    if no_browser:
        print(f"Web UI: {web_url}")
        return 0
    try:
        import webbrowser
        opened = webbrowser.open(web_url)
        if opened:
            print(f"Opened {web_url} in your default browser.")
        else:
            print(f"Web UI: {web_url}  (open it manually in your browser)")
    except Exception as exc:
        _eprint(f"(couldn't auto-launch browser: {exc})")
        print(f"Web UI: {web_url}")
    return 0


def _handle_auth(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or args.auth_cmd is None:
        print("Usage: beacon auth [login|logout|status]")
        return 0 if args.show_help else 2
    if args.auth_cmd not in ("login", "logout", "status"):
        print(f"Unknown auth subcommand: {args.auth_cmd}")
        return 2
    env: Dict[str, str] = {}
    if args.auth_cmd == "login":
        if getattr(args, "auth_dev", False):
            env["BEACON_AUTH_DEV"] = "1"
        email = getattr(args, "auth_email", "") or ""
        if email:
            env["BEACON_DEV_EMAIL"] = email
        name = getattr(args, "auth_name", "") or ""
        if name:
            env["BEACON_DEV_NAME"] = name
    return _run_commands_py(root, f"auth_{args.auth_cmd}", env)


def _handle_skill(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or args.skill_cmd is None:
        print("Usage: beacon skill install [--target claude|codex|both --name NAME] [--dry-run] [--prune] [--force|--adopt]")
        return 0 if args.show_help else 2
    if args.skill_cmd != "install":
        print(f"Unknown skill subcommand: {args.skill_cmd}")
        return 2
    env: Dict[str, str] = {}
    if getattr(args, "force", False):
        env["BEACON_FORCE"] = "1"
    if getattr(args, "adopt", False):
        env["BEACON_ADOPT"] = "1"
    if getattr(args, "dry_run", False):
        env["BEACON_DRY_RUN"] = "1"
    if getattr(args, "prune", False):
        env["BEACON_PRUNE"] = "1"
    if getattr(args, "json", False):
        env["BEACON_JSON"] = "1"
    target = getattr(args, "target", "") or ""
    name = getattr(args, "name", "") or ""
    if target:
        env["BEACON_SKILL_TARGET"] = target
    if name:
        env["BEACON_SKILL_NAME"] = name
    settings_path = getattr(args, "settings_path", "") or ""
    if settings_path:
        env["BEACON_SETTINGS_PATH"] = settings_path
    return _run_commands_py(root, "skill_install", env)


def _handle_session(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or args.session_cmd is None:
        print("Usage: beacon session id")
        print("       beacon session focus \"<text>\" | --clear | --show [--json]")
        print("       beacon session attention --set true|false [--json]")
        print("       beacon session working --target <kind:id> [--title <t>] "
              "| --clear | --show [--json]")
        print("       beacon session end [--summary <text>] [--session-id <id>] "
              "[--bus-origin] [--json]")
        print("       beacon session rescue [--json]")
        print("       beacon session fork <ms-id> [--json]")
        print("       beacon session fork list [--json]")
        print("       beacon session log list [--limit N] [--json]")
        print("       beacon session log show <session-id> [--json]")
        return 0 if args.show_help else 2
    if args.session_cmd == "id":
        return _run_commands_py(root, "session_id", {})
    if args.session_cmd == "focus":
        env: Dict[str, str] = {
            "BEACON_SESSION_FOCUS_TEXT": args.text or "",
            "BEACON_SESSION_FOCUS_CLEAR": "1" if args.clear else "",
            "BEACON_SESSION_FOCUS_SHOW": "1" if args.show else "",
            "BEACON_JSON": "1" if args.json else "",
        }
        return _run_commands_py(root, "session_focus", env)
    if args.session_cmd == "attention":
        env = {
            "BEACON_SESSION_ATTENTION_SET": args.attention_set or "",
            "BEACON_JSON": "1" if args.json else "",
        }
        return _run_commands_py(root, "session_attention", env)
    if args.session_cmd == "working":
        env = {
            "BEACON_SESSION_WORKING_TARGET": getattr(args, "working_target", "") or "",
            "BEACON_SESSION_WORKING_TITLE": getattr(args, "working_title", "") or "",
            "BEACON_SESSION_WORKING_SHOW": "1" if getattr(args, "show", False) else "",
            "BEACON_SESSION_WORKING_CLEAR": "1" if getattr(args, "clear", False) else "",
            "BEACON_JSON": "1" if args.json else "",
        }
        return _run_commands_py(root, "session_working", env)
    if args.session_cmd == "end":
        env = {
            "BEACON_SUMMARY": getattr(args, "summary", "") or "",
            "BEACON_SESSION_ID": getattr(args, "session_id", "") or "",
            "BEACON_JSON": "1" if getattr(args, "json", False) else "",
            "BEACON_BUS_ORIGIN": "1" if getattr(args, "bus_origin", False) else "",
        }
        return _run_commands_py(root, "session_end", env)
    if args.session_cmd == "rescue":
        env = {
            "BEACON_JSON": "1" if getattr(args, "json", False) else "",
        }
        return _run_commands_py(root, "session_rescue", env)
    if args.session_cmd == "fork":
        positional = (getattr(args, "ms_id_or_list", "") or "").strip()
        if positional != "cleanup":
            if getattr(args, "force", False):
                _eprint("Error: --force is only valid for 'beacon session fork "
                        "cleanup <worktree-path>'.")
                return 2
            if (getattr(args, "fork_path", "") or "").strip():
                _eprint("Error: 'beacon session fork {0}' takes no second "
                        "argument (got '{1}'). A worktree path is only used by "
                        "'beacon session fork cleanup <worktree-path>'.".format(
                            positional or "<ms-id>",
                            (getattr(args, "fork_path", "") or "").strip()))
                return 2
        if positional == "cleanup":
            env = {
                "BEACON_FORK_PATH": (getattr(args, "fork_path", "") or "").strip(),
                "BEACON_FORK_CLEANUP_FORCE": "1" if getattr(args, "force", False) else "",
                "BEACON_JSON": "1" if getattr(args, "json", False) else "",
            }
            return _run_commands_py(root, "session_fork_cleanup", env)
        if positional == "list":
            env = {
                "BEACON_JSON": "1" if getattr(args, "json", False) else "",
            }
            return _run_commands_py(root, "session_fork_list", env)
        if not positional:
            _eprint("Usage: beacon session fork <ms-id> [--json]")
            _eprint("       beacon session fork list [--json]")
            _eprint("       beacon session fork cleanup <worktree-path> [--force] [--json]")
            return 2
        env = {
            "BEACON_SESSION_FORK_MS_ID": positional,
            "BEACON_JSON": "1" if getattr(args, "json", False) else "",
        }
        return _run_commands_py(root, "session_fork", env)
    if args.session_cmd == "log":
        log_sub = getattr(args, "session_log_cmd", None)
        if log_sub in ("list", "ls"):
            env = {
                "BEACON_LIMIT": str(getattr(args, "limit", "0") or "0"),
                "BEACON_JSON": "1" if getattr(args, "json", False) else "",
            }
            return _run_commands_py(root, "session_log_list", env)
        if log_sub == "handoff":
            env = {"BEACON_JSON": "1" if getattr(args, "json", False) else ""}
            return _run_commands_py(root, "session_log_handoff", env)
        if log_sub in ("show", "get"):
            sid = (getattr(args, "session_id", "") or "").strip()
            if not sid:
                _eprint("Error: beacon session log show <session-id>")
                return 1
            env = {
                "BEACON_SESSION_ID": sid,
                "BEACON_JSON": "1" if getattr(args, "json", False) else "",
            }
            return _run_commands_py(root, "session_log_show", env)
        _eprint("Usage: beacon session log [list|show]")
        return 2
    print(f"Unknown session subcommand: {args.session_cmd}")
    return 2


def _handle_channel(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or args.channel_cmd is None:
        print("Usage: beacon channel install")
        return 0 if args.show_help else 2
    if args.channel_cmd != "install":
        print(f"Unknown channel subcommand: {args.channel_cmd}")
        return 2
    return _run_commands_py(root, "channel_install", {})


def _split_target(target: str) -> tuple[str, str]:
    if not target:
        return "", ""
    if ":" not in target:
        return target, target
    k, _, i = target.partition(":")
    return k, i


def _handle_deliverable(root: Path, args: argparse.Namespace) -> int:
    if getattr(args, "show_help", False):
        print("Usage: beacon deliverable list [--resolve] [--json]")
        return 0
    sub_cmd = getattr(args, "deliverable_cmd", None)
    if sub_cmd not in ("list", "ls"):
        _eprint("Usage: beacon deliverable list [--resolve] [--json]")
        return 1
    return _run_commands_py(root, "deliverable_list", {
        "BEACON_RESOLVE": "1" if getattr(args, "deliverable_resolve", False) else "",
        "BEACON_JSON": "1" if getattr(args, "json", False) else "",
    })


def _handle_retro(root: Path, args: argparse.Namespace) -> int:
    if args.show_help:
        print(
            "Usage: beacon retro [--prepare] [--catch-up] "
            "[--since PERIOD] [--until PERIOD]"
        )
        print(
            "       beacon retro save --week YYYY-WNN [--content T | --stdin] [--json]"
        )
        print("       beacon retro done")
        print("  PERIOD: " + "; ".join(_since_forms()))
        return 0

    sub_cmd = getattr(args, "retro_cmd", None)

    if sub_cmd == "save":
        week = getattr(args, "week", "") or ""
        if not week:
            _eprint(
                "Usage: beacon retro save --week YYYY-WNN [--content text | --stdin] [--json]"
            )
            _eprint("  Content can be piped via stdin.")
            return 1
        return _run_commands_py(root, "retro_save", {
            "BEACON_RETRO_WEEK": week,
            "BEACON_CONTENT": getattr(args, "content", "") or "",
            "BEACON_JSON": "1" if getattr(args, "json", False) else "",
        })

    if sub_cmd == "done":
        return _run_commands_py(root, "retro_done", {})

    since = getattr(args, "since", "") or ""
    until = getattr(args, "until", "") or ""
    catch_up = getattr(args, "retro_catch_up", False)

    if not since:
        since = _compute_default_since()
    until_explicit = "1" if until else ""
    if not until:
        until = _compute_default_until()

    return _run_commands_py(root, "retro_prepare", {
        "BEACON_SINCE": since,
        "BEACON_UNTIL": until,
        "BEACON_UNTIL_EXPLICIT": until_explicit,
        "BEACON_RETRO_CATCH_UP": "1" if catch_up else "",
    })


def _compute_default_since() -> str:
    import datetime
    today = datetime.date.today()
    dow_bash = today.weekday() + 1
    if dow_bash == 1:
        since = today - datetime.timedelta(days=7)
    else:
        since = today - datetime.timedelta(days=dow_bash - 1)
    return since.strftime("%Y-%m-%d")


def _compute_default_until() -> str:
    import datetime
    today = datetime.date.today()
    if today.weekday() == 0:
        until = today - datetime.timedelta(days=1)
    else:
        until = today
    return until.strftime("%Y-%m-%d")


def _handle_stop(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or getattr(args, "stop_cmd", None) is None:
        print(
            "Usage: beacon stop scoped --target <kind>:<id> [--reason \"...\"] "
            "[--reason-kind X] [--machine-reason '<json>'] [--json]"
        )
        print(
            "       beacon stop global [--reason \"...\"] "
            "[--reason-kind X] [--machine-reason '<json>'] [--json]"
        )
        print("       beacon stop status [--json]")
        return 0 if args.show_help else 2

    if args.stop_cmd == "scoped":
        kind, sid = _split_target(getattr(args, "target", "") or "")
        if getattr(args, "target", "") and ":" not in args.target:
            _eprint("Error: --target must be <kind>:<id> (e.g. ms:ms-55)")
            return 1
        return _run_commands_py(root, "stop_scoped", {
            "BEACON_STOP_TARGET_KIND": kind,
            "BEACON_STOP_TARGET_ID": sid,
            "BEACON_STOP_REASON": getattr(args, "reason", "") or "",
            "BEACON_STOP_REASON_KIND": getattr(args, "reason_kind", "") or "",
            "BEACON_STOP_MACHINE_REASON": getattr(args, "machine_reason", "") or "",
            "BEACON_JSON": "1" if getattr(args, "json", False) else "",
        })
    if args.stop_cmd == "global":
        return _run_commands_py(root, "stop_global", {
            "BEACON_STOP_REASON": getattr(args, "reason", "") or "",
            "BEACON_STOP_REASON_KIND": getattr(args, "reason_kind", "") or "",
            "BEACON_STOP_MACHINE_REASON": getattr(args, "machine_reason", "") or "",
            "BEACON_JSON": "1" if getattr(args, "json", False) else "",
        })
    if args.stop_cmd == "status":
        return _run_commands_py(root, "stop_status", {
            "BEACON_JSON": "1" if getattr(args, "json", False) else "",
        })
    _eprint(f"Unknown stop subcommand: {args.stop_cmd}")
    return 2


def _handle_resume(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or getattr(args, "resume_cmd", None) is None:
        print(
            "Usage: beacon resume scoped --target <kind>:<id> [--reason \"...\"] [--json]"
        )
        print("       beacon resume global [--reason \"...\"] [--json]")
        return 0 if args.show_help else 2

    if args.resume_cmd == "scoped":
        kind, sid = _split_target(getattr(args, "target", "") or "")
        if getattr(args, "target", "") and ":" not in args.target:
            _eprint("Error: --target must be <kind>:<id>")
            return 1
        return _run_commands_py(root, "resume_scoped", {
            "BEACON_STOP_TARGET_KIND": kind,
            "BEACON_STOP_TARGET_ID": sid,
            "BEACON_STOP_REASON": getattr(args, "reason", "") or "",
            "BEACON_JSON": "1" if getattr(args, "json", False) else "",
        })
    if args.resume_cmd == "global":
        return _run_commands_py(root, "resume_global", {
            "BEACON_STOP_REASON": getattr(args, "reason", "") or "",
            "BEACON_JSON": "1" if getattr(args, "json", False) else "",
        })
    _eprint(f"Unknown resume subcommand: {args.resume_cmd}")
    return 2


def _handle_rollback(root: Path, args: argparse.Namespace) -> int:
    if args.show_help:
        print(
            "Usage: beacon rollback [--commits N] [--reason \"...\"] "
            "[--dry-run] [--no-record] [--json]"
        )
        return 0
    return _run_commands_py(root, "rollback", {
        "BEACON_ROLLBACK_COMMITS": str(getattr(args, "commits", "0") or "0"),
        "BEACON_ROLLBACK_REASON": getattr(args, "reason", "") or "",
        "BEACON_ROLLBACK_DRY_RUN": "1" if getattr(args, "dry_run", False) else "",
        "BEACON_ROLLBACK_NO_RECORD": "1" if getattr(args, "no_record", False) else "",
        "BEACON_JSON": "1" if getattr(args, "json", False) else "",
    })


def _handle_claim(root: Path, args: argparse.Namespace) -> int:
    sub_cmd = getattr(args, "claim_cmd", None)
    if args.show_help or sub_cmd is None:
        print("Usage:")
        print(
            "  beacon claim post     --target <kind>:<id> [--intent \"...\"] [--json]"
        )
        print(
            "  beacon claim request  --target <kind>:<id> --to <sid> [--intent \"...\"]"
        )
        print(
            "  beacon claim handoff  --target <kind>:<id> --to <sid> [--intent \"...\"]"
        )
        print(
            "  beacon claim respond  <claim-id> [--accept|--decline] [--reason \"...\"]"
        )
        print(
            "  beacon claim release  <claim-id> [--outcome completed|abandoned] [--reason \"...\"]"
        )
        print("  beacon claim list     [--mine] [--target <k>:<id>] [--json]")
        return 0 if args.show_help else 2

    if sub_cmd in ("request", "handoff", "post"):
        kind, sid = _split_target(getattr(args, "target", "") or "")
        if getattr(args, "target", "") and ":" not in args.target:
            _eprint("Error: --target must be <kind>:<id> (e.g. task:e-1648)")
            return 1
        return _run_commands_py(root, f"claim_{sub_cmd}", {
            "BEACON_CLAIM_TARGET_KIND": kind,
            "BEACON_CLAIM_TARGET_ID": sid,
            "BEACON_CLAIM_INTENT": getattr(args, "intent", "") or "",
            "BEACON_CLAIM_TO": getattr(args, "to", "") or "",
            "BEACON_CLAIM_EXPIRES_AT": getattr(args, "expires_at", "") or "",
            "BEACON_JSON": "1" if getattr(args, "json", False) else "",
        })
    if sub_cmd == "respond":
        if not args.claim_id:
            _eprint("Error: beacon claim respond <claim_id> [--accept|--decline]")
            return 1
        decision = ""
        if args.accept:
            decision = "accept"
        elif args.decline:
            decision = "decline"
        return _run_commands_py(root, "claim_respond", {
            "BEACON_CLAIM_ID": args.claim_id,
            "BEACON_CLAIM_DECISION": decision,
            "BEACON_CLAIM_REASON": getattr(args, "reason", "") or "",
            "BEACON_JSON": "1" if getattr(args, "json", False) else "",
        })
    if sub_cmd == "release":
        if not args.claim_id:
            _eprint("Error: beacon claim release <claim_id> [--outcome completed|abandoned]")
            return 1
        return _run_commands_py(root, "claim_release", {
            "BEACON_CLAIM_ID": args.claim_id,
            "BEACON_CLAIM_OUTCOME": getattr(args, "outcome", "") or "",
            "BEACON_CLAIM_REASON": getattr(args, "reason", "") or "",
            "BEACON_JSON": "1" if getattr(args, "json", False) else "",
        })
    if sub_cmd in ("list", "ls"):
        kind, sid = _split_target(getattr(args, "target", "") or "")
        return _run_commands_py(root, "claim_list", {
            "BEACON_CLAIM_MINE": "1" if getattr(args, "mine", False) else "",
            "BEACON_CLAIM_TARGET_KIND": kind,
            "BEACON_CLAIM_TARGET_ID": sid,
            "BEACON_JSON": "1" if getattr(args, "json", False) else "",
        })
    _eprint(f"Unknown claim subcommand: {sub_cmd}")
    return 2


def _handle_stuck(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or getattr(args, "stuck_cmd", None) is None:
        print(
            "Usage: beacon stuck check (--telemetry-inline '<json>' | "
            "--telemetry-file <path>) [--timeout-minutes N] [--dry-run] [--json]"
        )
        return 0 if args.show_help else 2
    if args.stuck_cmd != "check":
        _eprint(f"Unknown stuck subcommand: {args.stuck_cmd}")
        return 2
    return _run_commands_py(root, "stuck_check", {
        "BEACON_STUCK_TELEMETRY_INLINE": getattr(args, "telemetry_inline", "") or "",
        "BEACON_STUCK_TELEMETRY_FILE": getattr(args, "telemetry_file", "") or "",
        "BEACON_STUCK_TIMEOUT_MINUTES": getattr(args, "timeout_minutes", "") or "30",
        "BEACON_STUCK_DRY_RUN": "1" if getattr(args, "dry_run", False) else "",
        "BEACON_JSON": "1" if getattr(args, "json", False) else "",
    })


def _handle_morning(root: Path, args: argparse.Namespace) -> int:
    if args.show_help:
        print(
            "Usage: beacon morning [--since-hours N] [--events-file <path>] "
            "[--no-doc] [--json]"
        )
        return 0
    return _run_commands_py(root, "morning", {
        "BEACON_MORNING_SINCE_HOURS": getattr(args, "since_hours", "") or "12",
        "BEACON_MORNING_EVENTS_FILE": getattr(args, "events_file", "") or "",
        "BEACON_MORNING_NO_DOC": "1" if getattr(args, "no_doc", False) else "",
        "BEACON_JSON": "1" if getattr(args, "json", False) else "",
    })


def _handle_attention(root: Path, args: argparse.Namespace) -> int:
    if args.show_help:
        print("Usage: beacon attention [--all-projects] [--attention-only] "
              "[--scope self|team] [--root <id>] [--json]\n"
              "  Default: roster of your sessions grouped by root target "
              "(作業 target / 状態 / activity / 待機, oldest-waiting first within a group).\n"
              "  --attention-only: only 要対応 (awaiting_human / blocked / terminated:failed).\n"
              "  --scope team: include other members' sessions (default: just yours).\n"
              "  --root <id>: filter to one root target (project).")
        return 0
    return _run_commands_py(root, "attention", {
        "BEACON_ATTENTION_ALL_PROJECTS": "1" if getattr(args, "all_projects", False) else "",
        "BEACON_ATTENTION_ATTENTION_ONLY": "1" if getattr(args, "attention_only", False) else "",
        "BEACON_ATTENTION_SCOPE": getattr(args, "scope", "") or "",
        "BEACON_ATTENTION_ROOT": getattr(args, "root_target", "") or "",
        "BEACON_JSON": "1" if getattr(args, "json", False) else "",
    })


def _handle_monitor(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or args.monitor_cmd is None:
        print("Usage: beacon monitor context [--dry-run]")
        return 0 if args.show_help else 2
    if args.monitor_cmd != "context":
        print(f"Unknown monitor subcommand: {args.monitor_cmd}")
        return 2

    if getattr(args, "dry_run", False):
        os.environ["BEACON_CONTEXT_MONITOR_DRY_RUN"] = "1"

    try:
        from beacon_cli.hooks.context_monitor import main as _cm_main
    except Exception as exc:
        _eprint(f"context-monitor entry-point not importable: {exc}")
        return 0
    return _cm_main()


def _handle_profile(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or getattr(args, "profile_cmd", None) is None:
        print("Usage: beacon profile list [--json]")
        print("")
        print("List Beacon profiles under ~/.beacon/profiles/. The active")
        print("profile (per --profile / BEACON_PROFILE / cwd cloud.json) is")
        print("marked with `*`.")
        return 0 if args.show_help else 2

    if args.profile_cmd == "list":
        return _run_commands_py(root, "profile_list", {
            "BEACON_JSON": "1" if args.json else "",
        })

    print(f"Unknown profile subcommand: {args.profile_cmd}")
    return 2


def _handle_sessions(root: Path, args: argparse.Namespace) -> int:
    if args.show_help:
        print("Usage: beacon sessions [list] [--live] [--healthy] "
              "[--since-min <N>] [--machine <name>] [--agent <name>] [--json]")
        print("")
        print("Cross-project session directory. Lists the calling user's")
        print("bclaude sessions across ALL projects they own or are a member")
        print("of. Use this for picking DM recipients (/beacon-dm-send) and")
        print("diagnosing cross-project heartbeat-stop incidents.")
        print("")
        print("For \"who in this project is live\" use `beacon bus directory --live`.")
        return 0

    env: Dict[str, str] = {
        "BEACON_SESSIONS_LIVE": "1" if args.live else "",
        "BEACON_SESSIONS_HEALTHY": "1" if args.healthy else "",
        "BEACON_SESSIONS_SINCE_MIN": args.since_min or "5",
        "BEACON_SESSIONS_MACHINE": args.machine or "",
        "BEACON_SESSIONS_AGENT": args.agent or "",
        "BEACON_JSON": "1" if args.json else "",
    }
    return _run_commands_py(root, "sessions_list", env)



def _handle_bus(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or args.bus_cmd is None:
        print("Usage: beacon bus send      --channel <ch> [--payload '<json>'] "
              "[--sender <id>] [--to <recipient> ...] [--to-user <user-id>] "
              "[--delivery <mode>] "
              "[--in-reply-to <event_id>] [--action <name> ...] "
              "[--manual] [--recipient-confirmed] [--no-envelope] "
              "[--project <id>]")
        print("       beacon bus listen    [--recipient <id>] [--channel <ch>] "
              "[--interval <sec>] [--auto-ack] [--once] [--project <id>]")
        print("       beacon bus receive   [--recipient <id>] [--channel <ch>] "
              "[--timeout <sec>] [--auto-ack] [--project <id>]")
        print("       beacon bus ack       [--recipient <id>] "
              "--last-seen-at <iso8601> [--event <event_id>] [--project <id>]")
        print("       beacon bus status    <event_id> [--project <id>] [--json]")
        print("       beacon bus directory [--user <email>] [--machine <name>] "
              "[--agent <name>] [--live] [--healthy] [--since-min <N>] "
              "[--project <id>] [--json]")
        print("       beacon bus budget    grant --turns <N>  |  show  |  clear")
        print("")
        print("delivery: auto-execute | propose-to-ai (default) | notify-user-only")
        print("--to: cross-user DM recipient session id (Tier-1 envelope "
              "path). Repeatable: multiple --to flags fan out the same "
              "send to each recipient (ms-75 / e-1858).")
        print("--action: repeat for each authorized action; comma-joined "
              "for envelope issuance (e-1290).")
        print("--no-envelope: opt-out of envelope issuance (legacy / debug).")
        print("--in-reply-to: mark as AI-authored reply. Requires `bus budget "
              "grant N` first.")
        print("--project: override the cwd's project_id (e-1151) for cross-"
              "project DM/directory.")
        return 0 if args.show_help else 2

    cmd = args.bus_cmd
    project_id = getattr(args, "bus_project_id", "") or ""

    if cmd == "send":
        actions = getattr(args, "bus_action", []) or []
        bus_action_csv = ",".join([a for a in actions if a])

        bus_to_raw = getattr(args, "bus_to", []) or []
        if isinstance(bus_to_raw, str):
            bus_to_list = [bus_to_raw] if bus_to_raw else []
        else:
            bus_to_list = [r for r in bus_to_raw if r]
        bus_to_user = (getattr(args, "bus_to_user", "") or "").strip()
        if bus_to_user and bus_to_list:
            print("Error: --to と --to-user は相互排他です "
                  "(どちらか片方のみ指定してください)。", file=sys.stderr)
            return 2
        seen: set[str] = set()
        dedup_list: list[str] = []
        for r in bus_to_list:
            if r not in seen:
                seen.add(r)
                dedup_list.append(r)
        bus_to_list = dedup_list

        base_env: Dict[str, str] = {
            "BEACON_BUS_CHANNEL": args.channel or "",
            "BEACON_BUS_PAYLOAD": args.payload or "",
            "BEACON_BUS_SENDER": args.sender or "",
            "BEACON_BUS_DELIVERY": args.delivery or "",
            "BEACON_BUS_IN_REPLY_TO": args.in_reply_to or "",
            "BEACON_BUS_RECIPIENT_SESSION": "",
            "BEACON_BUS_ACTION": bus_action_csv,
            "BEACON_BUS_NO_ENVELOPE": "1" if getattr(args, "no_envelope", False) else "",
            "BEACON_BUS_MANUAL": "1" if getattr(args, "bus_manual", False) else "",
            "BEACON_BUS_RECIPIENT_CONFIRMED":
                "1" if getattr(args, "bus_recipient_confirmed", False) else "",
            "BEACON_BUS_RECIPIENT_USER": bus_to_user,
            "BEACON_JSON": "1" if args.json else "",
        }
        if project_id:
            base_env["BEACON_BUS_PROJECT_ID"] = project_id

        if not bus_to_list:
            return _run_commands_py(root, "bus_send", base_env)

        rc_final = 0
        for recipient in bus_to_list:
            env = dict(base_env)
            env["BEACON_BUS_RECIPIENT_SESSION"] = recipient
            rc = _run_commands_py(root, "bus_send", env)
            if rc != 0:
                rc_final = rc
        return rc_final

    if cmd == "listen":
        env = {
            "BEACON_BUS_RECIPIENT": args.recipient or "",
            "BEACON_BUS_CHANNEL": args.channel or "",
            "BEACON_BUS_INTERVAL": args.interval or "",
            "BEACON_BUS_AUTO_ACK": "1" if args.auto_ack else "",
            "BEACON_BUS_ONCE": "1" if args.once else "",
        }
        if project_id:
            env["BEACON_BUS_PROJECT_ID"] = project_id
        return _run_commands_py(root, "bus_listen", env)

    if cmd == "receive":
        env = {
            "BEACON_BUS_RECIPIENT": args.recipient or "",
            "BEACON_BUS_CHANNEL": args.channel or "",
            "BEACON_BUS_INTERVAL": args.interval or "",
            "BEACON_BUS_TIMEOUT": args.timeout or "",
            "BEACON_BUS_AUTO_ACK": "1" if args.auto_ack else "",
        }
        if project_id:
            env["BEACON_BUS_PROJECT_ID"] = project_id
        return _run_commands_py(root, "bus_receive", env)

    if cmd == "ack":
        env = {
            "BEACON_BUS_RECIPIENT": args.recipient or "",
            "BEACON_BUS_LAST_SEEN_AT": args.last_seen_at or "",
            "BEACON_BUS_ACK_EVENT_ID": getattr(args, "bus_ack_event_id", "") or "",
            "BEACON_JSON": "1" if args.json else "",
        }
        if project_id:
            env["BEACON_BUS_PROJECT_ID"] = project_id
        return _run_commands_py(root, "bus_ack", env)

    if cmd == "status":
        env = {
            "BEACON_BUS_EVENT_ID": args.event_id or "",
            "BEACON_JSON": "1" if args.json else "",
        }
        if project_id:
            env["BEACON_BUS_PROJECT_ID"] = project_id
        return _run_commands_py(root, "bus_status", env)

    if cmd == "consent-check":
        if not args.cc_to:
            print("Usage: beacon bus consent-check --to <session_id> "
                  "[--channel <ch>] [--in-reply-to <event_id>] [--json]")
            return 1
        return _run_commands_py(root, "bus_consent_check", {
            "BEACON_BUS_RECIPIENT": args.cc_to,
            "BEACON_BUS_CHANNEL": args.cc_channel or "",
            "BEACON_BUS_IN_REPLY_TO": args.cc_in_reply_to or "",
            "BEACON_JSON": "1" if args.json else "",
        })

    if cmd in ("directory", "dir"):
        env = {
            "BEACON_DIR_USER": args.user or "",
            "BEACON_DIR_MACHINE": args.machine or "",
            "BEACON_DIR_AGENT": args.agent or "",
            "BEACON_DIR_LIVE": "1" if args.live else "",
            "BEACON_DIR_SINCE_MIN": args.since_min or "",
            "BEACON_DIR_HEALTHY": "1" if getattr(args, "healthy", False) else "",
            "BEACON_JSON": "1" if args.json else "",
        }
        if project_id:
            env["BEACON_BUS_PROJECT_ID"] = project_id
        return _run_commands_py(root, "bus_directory", env)

    if cmd == "budget":
        bsub = getattr(args, "bus_budget_cmd", None)
        if bsub is None:
            print("Usage: beacon bus budget grant --turns <N> [--json]")
            print("       beacon bus budget show [--json]")
            print("       beacon bus budget clear")
            return 2
        if bsub == "grant":
            return _run_commands_py(root, "bus_budget_grant", {
                "BEACON_BUS_BUDGET_N": args.turns or "",
                "BEACON_JSON": "1" if args.json else "",
            })
        if bsub == "show":
            return _run_commands_py(root, "bus_budget_show", {
                "BEACON_JSON": "1" if args.json else "",
            })
        if bsub == "clear":
            return _run_commands_py(root, "bus_budget_clear", {})
        print(f"Unknown bus budget subcommand: {bsub}")
        return 2

    print(f"Unknown bus subcommand: {cmd}")
    return 2


def _handle_dm(root: Path, args: argparse.Namespace) -> int:
    if args.show_help or getattr(args, "dm_cmd", None) is None:
        print("Usage: beacon dm send    --to <sid> --payload '<json>' [--in-reply-to <eid>] [--manual] [--action <name>]... [--project <id>] [--json]")
        print("       beacon dm respond approve <event_id> [--project <id>] [--json]")
        print("       beacon dm respond deny    <event_id> [--project <id>] [--json]")
        print("       beacon dm audit  [<project_id>] [--limit N] [--project <id>] [--json]")
        print("")
        print("Send a DM (send = bus send --channel dm), decide a pending")
        print("cross-user DM action envelope (respond), or scroll the audit")
        print("trail of already-decided rows (audit).")
        print("")
        print("send:    canonical DM verb (e-3899); delegates to bus send --channel dm.")
        print("respond: only the intended receiver can press approve / deny;")
        print("         the server enforces this via the Bearer token.")
        print("audit:   read-only mirror of the Web UI Settings > Audit table.")
        print("         (`dm log` is a deprecated alias — 'log' now means write.)")
        return 0 if args.show_help else 2

    cmd = args.dm_cmd

    if cmd == "send":
        args.channel = "dm"
        args.bus_cmd = "send"
        return _handle_bus(root, args)

    if cmd == "respond":
        decision = ""
        event_id = ""
        for tok in getattr(args, "respond_args", []) or []:
            if tok in ("approve", "deny") and not decision:
                decision = tok
            elif not event_id:
                event_id = tok
        env: Dict[str, str] = {
            "BEACON_DM_DECISION": decision,
            "BEACON_DM_EVENT_ID": event_id,
            "BEACON_BUS_PROJECT_ID": getattr(args, "dm_project_id", "") or "",
            "BEACON_JSON": "1" if getattr(args, "json", False) else "",
        }
        return _run_commands_py(root, "dm_respond", env)

    if cmd in ("audit", "log"):
        if cmd == "log":
            print(
                "Note: 'beacon dm log' は 'beacon dm audit' に改名されました "
                "(e-3899: 'log'=書く/'audit'=読む の語義衝突解消)。"
                "log は当面 alias として動きます。",
                file=sys.stderr,
            )
        positional_pid = getattr(args, "project_id", "") or ""
        override_pid = getattr(args, "dm_project_id", "") or ""
        env = {
            "BEACON_DM_LOG_PROJECT_ID": positional_pid,
            "BEACON_DM_LOG_LIMIT": getattr(args, "limit", "") or "",
            "BEACON_BUS_PROJECT_ID": override_pid or positional_pid,
            "BEACON_JSON": "1" if getattr(args, "json", False) else "",
        }
        return _run_commands_py(root, "dm_log", env)

    if cmd == "sent":
        env = {
            "BEACON_DM_SENT_LIMIT": getattr(args, "limit", "") or "",
            "BEACON_BUS_PROJECT_ID": getattr(args, "dm_project_id", "") or "",
            "BEACON_JSON": "1" if getattr(args, "json", False) else "",
        }
        return _run_commands_py(root, "dm_sent", env)

    if cmd == "show":
        env = {
            "BEACON_DM_EVENT_ID": getattr(args, "dm_event_id", "") or "",
            "BEACON_JSON": "1" if getattr(args, "json", False) else "",
        }
        return _run_commands_py(root, "dm_show", env)

    print(f"Unknown dm subcommand: {cmd}")
    return 2


_REMOVED_VERBS = {
    "trek": (
        "Error: 'beacon trek' was removed (ms-185 e-7069). This is a\n"
        "       structural removal, not a rename — there is no\n"
        "       replacement verb and no soft deprecation.\n"
        "\n"
        "Why: the shared workspace it drove had zero live instances\n"
        "     while costing 13% of the test suite, so it was folded.\n"
        "\n"
        "Still reachable for the records that already exist:\n"
        "  beacon doc list --trek <id>     (docs tagged to a trek)\n"
        "  beacon search --include-trek    (trek summaries in history)\n"
        "  GET /api/treks/{id}             (read-only, server side)\n"
        "\n"
        "Writing NEW trek references is refused on purpose: nothing can\n"
        "create or verify a trek id any more."
    ),
}


def _handle_removed_verb(root: Optional[Path], args: argparse.Namespace) -> int:
    print(_REMOVED_VERBS[args.command])
    return 1


_HANDLERS: Dict[str, Callable[[Path, argparse.Namespace], int]] = {
    "init": _handle_init,
    "status": _handle_status,
    "summary": _handle_summary,
    "log": _handle_log,
    "save": _handle_save,
    "account": _handle_account,
    "acc": _handle_account,
    "acquisition": _handle_acquisition,
    "acq": _handle_acquisition,
    "opportunity": _handle_opportunity,
    "deadline": _handle_deadline,
    "opp": _handle_opportunity,
    "communication": _handle_communication,
    "comm": _handle_communication,
    "scenario": _handle_scenario,
    "meeting": _handle_meeting,
    "mtg": _handle_meeting,
    "sales": _handle_sales,
    "org": _handle_org,
    "phase": _handle_phase,
    "watch": _handle_watch,
    "sync": _handle_sync,
    "task": _handle_task,
    "milestone": _handle_milestone,
    "ms": _handle_milestone,
    "doc": _handle_doc,
    "document": _handle_doc,
    "note": _handle_note,
    "tool": _handle_tool,
    "tools": _handle_tool,
    "decision": _handle_decision,
    "trigger": _handle_trigger,
    "recap": _handle_recap,
    "search": _handle_search,
    "cycle": _handle_cycle,
    "push": _handle_push,
    "deploy": _handle_deploy,
    "entry": _handle_entry,
    "operation": _handle_operation,
    "project": _handle_project,
    "doctor": _handle_doctor,
    "view": _handle_view,
    "skill": _handle_skill,
    "auth": _handle_auth,
    "cloud": _handle_cloud,
    "pr": _handle_pr,
    "issue": _handle_issue,
    "member": _handle_member,
    "session": _handle_session,
    "sessions": _handle_sessions,
    "profile": _handle_profile,
    "channel": _handle_channel,
    "deliverable": _handle_deliverable,
    "deliverables": _handle_deliverable,
    "retro": _handle_retro,
    "bus": _handle_bus,
    "dm": _handle_dm,
    "monitor": _handle_monitor,
    "stop": _handle_stop,
    "resume": _handle_resume,
    "rollback": _handle_rollback,
    "claim": _handle_claim,
    "stuck": _handle_stuck,
    "morning": _handle_morning,
    "attention": _handle_attention,
    "trek": _handle_removed_verb,
}


def _print_top_help() -> None:
    print(
        f"beacon {__version__} — AI-driven milestone tracker (PowerShell-native)\n"
        "\n"
        "Day-1 commands (work without bash):\n"
        "  beacon --version                  Show version\n"
        "  beacon init [--name N --objective O --retro-day D --storage local|cloud]\n"
        "  beacon status [--json] [--ms <id>]\n"
        "  beacon summary \"text\"\n"
        "  beacon log [--ms id] [--summary text]\n"
        "  beacon task add \"desc\" [-m ms-id] [--priority P] [--motivation T] [--ac T]\n"
        "  beacon task done <entry-id>\n"
        "  beacon task list [-m ms-id]\n"
        "  beacon task update <entry-id> [--description T] [--status S] ...\n"
        "  beacon milestone add \"title\" [--priority P] [--objective O] [--ac A]\n"
        "  beacon milestone list | start <id> | done <id> | observe <id> | show <id>\n"
        "  beacon milestone graph [--json] | workspace <id> | workspace-cleanup <id>\n"
        "  beacon doc add \"title\" [--scope core|spec|memo|retro|report] [--ms id]\n"
        "  beacon doc list [--scope S] [--ms id]\n"
        "  beacon doc show <doc-id>\n"
        "  beacon note \"<text>\" | note list | note clear --yes | note restore\n"
        "  beacon search \"query\" [--ms id] [--scope S]\n"
        "  beacon recap projects|targets [--since yesterday] [--project id]\n"
        "  beacon trigger fire|check|clear [name]\n"
        "  beacon retro [--prepare|--catch-up] [--since X] [--until Y]\n"
        "  beacon retro save --week YYYY-WNN [--content T | --stdin] [--json]\n"
        "  beacon retro done\n"
        "  beacon cycle status\n"
        "  beacon push record|list\n"
        "  beacon deploy record|list\n"
        "  beacon entry move <entry-id> [-t task-id | -m ms-id]\n"
        "  beacon project archive|unarchive\n"
        "  beacon doctor\n"
        "  beacon skill install [--force]\n"
        "  beacon session id\n"
        "  beacon channel install\n"
        "  beacon monitor context [--dry-run]\n"
        "\n"
        "Not yet available on bash-less systems (tracked under ms-44):\n"
        "  beacon setup, dashboard (tmux), beacon update, beacon pr review,\n"
        "  beacon cloud open/launch (tmux dashboard),\n"
        "  beacon operation/run/incident/member.\n"
    )


def dispatch(root: Optional[Path], argv: Sequence[str]) -> int:
    parser = build_parser()

    if not argv:
        _print_top_help()
        return 0

    if argv[0] in ("--version", "-V", "version"):
        print(f"beacon {__version__}")
        return 0
    if argv[0] in ("--help", "-h", "help"):
        _print_top_help()
        return 0

    try:
        args = parser.parse_args(list(argv))
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    if args.version:
        print(f"beacon {__version__}")
        return 0
    if args.help and not args.command:
        _print_top_help()
        return 0
    if not args.command:
        _print_top_help()
        return 0

    if getattr(args, "profile", ""):
        os.environ["BEACON_PROFILE"] = args.profile

    global _invocation_cwd
    _invocation_cwd = Path.cwd()

    _relocate_to_project_root(args.command)

    handler = _HANDLERS.get(args.command)
    if handler is None:
        print(f"Unknown command: {args.command}")
        _print_top_help()
        return 1

    if root is None:
        _eprint(
            "Error: beacon installation is incomplete — could not locate the "
            "`lib/` directory. Reinstall with `pipx reinstall beacon` or "
            "ensure the source checkout includes lib/commands.py."
        )
        return 2

    return handler(root, args)
