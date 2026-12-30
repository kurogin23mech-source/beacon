#!/usr/bin/env python3
from __future__ import annotations

import argparse
import importlib.util
import io
import json
import os
import subprocess
import re
import sys
from contextlib import redirect_stdout
from pathlib import Path

USAGE = "CLI help drift detector for Beacon."

ROOT = Path(__file__).resolve().parent.parent
BIN_BEACON = ROOT / "bin" / "beacon"
BIN_LIB_DIR = ROOT / "bin" / "lib"
COMMANDS_PY = ROOT / "lib" / "commands.py"
README = ROOT / "README.md"
PYTHON_DISPATCH = ROOT / "beacon_cli" / "dispatch.py"


def _bash_function_source(bin_path: Path = BIN_BEACON) -> str:
    parts = [bin_path.read_text(encoding="utf-8")]
    lib_dir = bin_path.parent / "lib"
    if lib_dir.is_dir():
        for family in sorted(lib_dir.glob("cmd_*.sh")):
            parts.append(family.read_text(encoding="utf-8"))
    return "\n".join(parts)


ALLOW_MISSING_FROM_BIN_HELP: set[str] = {
    "entry move",
    "issue import",
    "issue list",
    "issue sync",
    "milestone done",
    "milestone rename",
    "milestone show",
    "milestone workspace",
    "milestone workspace-cleanup",
    "retro done",
    "task delete",
    "task detail",
    "task show",
}

ALLOW_MISSING_FROM_HELP_JSON: set[str] = {
    "bus consent-check",
    "cloud",
    "cloud off",
    "cloud open",
    "deploy list",
    "deploy record",
    "deploy void",
    "doc delete",
    "doctor",
    "entry move",
    "incident close",
    "incident escalate",
    "incident open",
    "issue import",
    "issue list",
    "issue sync",
    "member add",
    "member list",
    "member remove",
    "member role",
    "milestone delete",
    "milestone done",
    "milestone show",
    "milestone update",
    "operation close",
    "operation list",
    "operation open",
    "operation show",
    "pr close",
    "pr create",
    "pr request-changes",
    "pr show",
    "push list",
    "push record",
    "retro done",
    "run list",
    "run record",
    "search",
    "task cancel",
    "task delete",
    "task detail",
    "task show",
    "trigger clear",
    "trigger fire",
    "cloud status",
    "milestone workspace",
    "milestone workspace-cleanup",
    "reset",
    "update",
    "claim handoff", "claim list", "claim post", "claim release",
    "claim request", "claim respond",
    "morning",
    "resume global", "resume scoped",
    "rollback",
    "stop global", "stop scoped", "stop status",
    "stuck check",
}

ALLOW_BASH_ONLY_DISPATCH: set[str] = {
    "setup",
    "update",
    "reset",
    "run",
    "incident",
    "machine-key",
    "migrate",
    "target",
    "tgt",
    "target-class",
    "tclass",
    "review",
    "help",
}

ALLOW_PYTHON_ONLY_DISPATCH: set[str] = set()

ALLOW_MISSING_FROM_README: set[str] = {
    "cloud",
    "cloud off",
    "cloud open",
    "deploy void",
    "doc delete",
    "member add",
    "member list",
    "member remove",
    "member role",
    "pr show",
    "auth login",
    "auth logout",
    "auth status",
    "cloud join",
    "cloud list",
    "cloud pull",
    "cloud push",
    "cloud status",
    "cloud upload-initial",
    "cloud force-pull",
    "cloud migrate-from-local",
    "help",
    "update",
    "claim handoff", "claim list", "claim post", "claim release",
    "claim request", "claim respond",
    "morning",
    "resume global", "resume scoped",
    "rollback",
    "stop global", "stop scoped", "stop status",
    "stuck check",
}


ALLOW_HAND_DISPATCH_MISSING_FROM_PYTHON: set[str] = set()

ALLOW_SUBVERB_MISSING_FROM_PYTHON: set[str] = {
    "bus auto-execute",
    "deliverables add", "deliverables retire", "deliverables supersede",
    "deliverables map",
    "channel opt-in", "channel opt-out", "channel opt_in", "channel opt_out",
    "channel status", "channel uninstall",
    "claim view",
    "deploy delete", "deploy rollback", "deploy void",
    "member invitation", "member invite", "member join", "member whoami",
    "milestone cancel", "milestone delete", "milestone depends",
    "milestone occupations", "milestone release", "milestone rename",
    "milestone wait",
    "operation activate", "operation approve", "operation close",
    "operation create", "operation list", "operation open",
    "operation pause", "operation resume",
    "operation server-tick", "operation server_tick",
    "operation revoke",
    "operation show", "operation start", "operation status", "operation task",
    "operation update",
    "project cleanup", "project export", "project import", "project orphans",
    "project rename",
    "trigger tick",
}

ALLOW_SUBVERB_MISSING_FROM_BASH: set[str] = {
    "claim ls",
}


REQUIRED_FLAG_PARITY: dict[str, set[str]] = {
    "milestone list": {"--json", "--all", "--ms"},
    "milestone add": {"--priority", "--untriaged"},
    "milestone update": {"--priority"},
    "task add": {"--priority", "--untriaged"},
    "task update": {"--priority"},
}


_TOKEN_RE = re.compile(r"^[a-z][a-z0-9-]*$")


def verb_path(text: str) -> "list[str] | None":
    parts = text.strip().split()
    if not parts or parts[0] != "beacon":
        return None
    out: list[str] = []
    for tok in parts[1:]:
        if tok.startswith(("<", "[", "-")):
            break
        if not _TOKEN_RE.match(tok):
            break
        out.append(tok)
    return out


def _extract_verb(line: str) -> str | None:
    path = verb_path(line)
    return None if path is None else " ".join(path)


def parse_bin_beacon(path: Path = BIN_BEACON) -> set[str]:
    commands_py = path.parent.parent / "lib" / "commands.py"
    if not commands_py.exists():
        return set()
    env = dict(os.environ)
    env.pop("BEACON_HELP_QUERY", None)
    try:
        out = subprocess.run(
            [sys.executable, str(commands_py), "help_render"],
            capture_output=True, text=True, env=env, timeout=30,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    verbs: set[str] = set()
    for line in out.splitlines():
        if not line.startswith("  beacon"):
            continue
        verb = _extract_verb(line.strip())
        if verb is None:
            continue
        verbs.add(verb)
    return verbs


def parse_help_json(commands_py: Path = COMMANDS_PY) -> set[str]:
    if not commands_py.exists():
        return set()
    spec = importlib.util.spec_from_file_location("_beacon_commands", commands_py)
    if spec is None or spec.loader is None:
        return set()
    lib_path = str(commands_py.parent)
    added = False
    if lib_path not in sys.path:
        sys.path.insert(0, lib_path)
        added = True
    try:
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    except Exception as e:
        print(f"[cli-drift] WARN: could not import commands.py ({e})", file=sys.stderr)
        return set()
    finally:
        if added:
            try:
                sys.path.remove(lib_path)
            except ValueError:
                pass

    buf = io.StringIO()
    try:
        with redirect_stdout(buf):
            mod.cmd_help_json()
    except SystemExit:
        pass
    except Exception as e:
        print(f"[cli-drift] WARN: cmd_help_json raised ({e})", file=sys.stderr)
        return set()

    raw = buf.getvalue().strip()
    if not raw:
        return set()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        print(f"[cli-drift] WARN: cmd_help_json emitted non-JSON ({e})", file=sys.stderr)
        return set()

    verbs: set[str] = set()
    for entry in data.get("commands", []):
        cmd = entry.get("command", "")
        verb = _extract_verb(cmd)
        if verb is not None:
            verbs.add(verb)
    return verbs


_README_CMD_RE = re.compile(r"^\|\s*`([^`]+)`")


def parse_readme(path: Path = README) -> set[str]:
    if not path.exists():
        return set()
    text = path.read_text(encoding="utf-8")
    m = re.search(r"^##\s+CLI Commands\s*$", text, re.MULTILINE)
    if not m:
        return set()
    rest = text[m.end():]
    end = re.search(r"^##\s+\S", rest, re.MULTILINE)
    section = rest if end is None else rest[: end.start()]

    verbs: set[str] = set()
    for line in section.splitlines():
        m2 = _README_CMD_RE.match(line)
        if not m2:
            continue
        cmd_text = m2.group(1).strip()
        verb = _extract_verb(cmd_text)
        if verb is None:
            continue
        verbs.add(verb)
    return verbs


_BIN_CASE_RE = re.compile(r"^    ([a-z][a-z0-9_|-]*)\)\s*$")

_PY_HANDLER_RE = re.compile(r'^    "([a-z][a-z0-9_-]*)"\s*:\s*_handle_')


def parse_bin_main_cases(path: Path = BIN_BEACON) -> set[str]:
    if not path.exists():
        return set()
    verbs: set[str] = set()
    in_main_case = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line == 'case "${1:-}" in':
            in_main_case = True
            continue
        if in_main_case and line == "esac":
            in_main_case = False
            continue
        if not in_main_case:
            continue
        m = _BIN_CASE_RE.match(line)
        if m:
            for verb in m.group(1).split("|"):
                if verb and not verb.startswith("-"):
                    verbs.add(verb)
    return verbs


def parse_python_handlers(path: Path = PYTHON_DISPATCH) -> set[str]:
    if not path.exists():
        return set()
    text = path.read_text(encoding="utf-8")
    m = re.search(r"^_HANDLERS:.*\{\s*$", text, re.MULTILINE)
    if m is None:
        return set()
    rest = text[m.end():]
    end = re.search(r"^\}\s*$", rest, re.MULTILINE)
    body = rest if end is None else rest[: end.start()]

    verbs: set[str] = set()
    for line in body.splitlines():
        m2 = _PY_HANDLER_RE.match(line)
        if m2:
            verbs.add(m2.group(1))
    return verbs


def collect_dispatch_drift(
    bin_path: Path = BIN_BEACON,
    python_dispatch_path: Path = PYTHON_DISPATCH,
) -> dict:
    bash_verbs = parse_bin_main_cases(bin_path)
    python_verbs = parse_python_handlers(python_dispatch_path)

    def _norm(s: set[str]) -> set[str]:
        return {v for v in s if v and v != "*"}

    bash_verbs = _norm(bash_verbs)
    python_verbs = _norm(python_verbs)

    missing_from_python = (bash_verbs - python_verbs) - ALLOW_BASH_ONLY_DISPATCH
    missing_from_bash = (python_verbs - bash_verbs) - ALLOW_PYTHON_ONLY_DISPATCH

    return {
        "ok": not (missing_from_python or missing_from_bash),
        "bash_verbs": sorted(bash_verbs),
        "python_verbs": sorted(python_verbs),
        "missing_from_python_dispatch": sorted(missing_from_python),
        "missing_from_bash_dispatch": sorted(missing_from_bash),
    }


def _subparsers_action(parser) -> "argparse._SubParsersAction | None":
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return action
    return None


def _load_dispatch_parser(python_dispatch_path: Path = PYTHON_DISPATCH):
    pkg_root = python_dispatch_path.resolve().parent.parent
    if str(pkg_root) not in sys.path:
        sys.path.insert(0, str(pkg_root))
    module = importlib.import_module("beacon_cli.dispatch")
    return module.build_parser()


def python_verb_flags(
    python_dispatch_path: Path = PYTHON_DISPATCH,
    parser=None,
) -> dict[str, set[str]]:
    if parser is None:
        parser = _load_dispatch_parser(python_dispatch_path)

    result: dict[str, set[str]] = {}
    top = _subparsers_action(parser)
    if top is None:
        return result
    for noun, noun_parser in top.choices.items():
        nested = _subparsers_action(noun_parser)
        if nested is None:
            continue
        for sub, sub_parser in nested.choices.items():
            flags = {
                opt
                for action in sub_parser._actions
                for opt in action.option_strings
                if opt.startswith("--")
            }
            result[f"{noun} {sub}"] = flags
    return result


_BASH_FUNC_RE = re.compile(r"^cmd_[a-z0-9_]+\(\)", re.MULTILINE)
_BASH_CASE_FLAG_RE = re.compile(
    r"(?:^[ \t]*|\bin[ \t]+|;;[ \t]*)(-[a-zA-Z0-9|=?*.\-]+)\)", re.MULTILINE
)


def bash_verb_flags(verb: str, bin_path: Path = BIN_BEACON) -> "set[str] | None":
    text = _bash_function_source(bin_path)
    name = "cmd_" + verb.replace(" ", "_")
    header_re = re.compile(r"^" + re.escape(name) + r"\(\)", re.MULTILINE)
    m = header_re.search(text)
    if m is None:
        return None
    nxt = _BASH_FUNC_RE.search(text, m.end())
    body = text[m.start():nxt.start()] if nxt else text[m.start():]
    return _case_label_flags(body)


def collect_flag_parity(
    bin_path: Path = BIN_BEACON,
    python_dispatch_path: Path = PYTHON_DISPATCH,
) -> dict:
    py_flags = python_verb_flags(python_dispatch_path)
    missing_python: list[str] = []
    missing_bash: list[str] = []
    missing_bash_functions: list[str] = []
    for verb, required in REQUIRED_FLAG_PARITY.items():
        have_py = py_flags.get(verb, set())
        have_bash = bash_verb_flags(verb, bin_path)
        if have_bash is None:
            missing_bash_functions.append(verb)
            have_bash = set()
            bash_function_present = False
        else:
            bash_function_present = True
        for flag in sorted(required):
            if flag not in have_py:
                missing_python.append(f"{verb} {flag}")
            if bash_function_present and flag not in have_bash:
                missing_bash.append(f"{verb} {flag}")
    return {
        "ok": not (missing_python or missing_bash or missing_bash_functions),
        "missing_from_python_flags": sorted(missing_python),
        "missing_from_bash_flags": sorted(missing_bash),
        "missing_bash_functions": sorted(missing_bash_functions),
    }


ALLOW_ADVERTISED_FLAG: dict[tuple[str, ...], set[str]] = {
}


_HEREDOC_RE = re.compile(r"<<-?\s*'?([A-Za-z_][A-Za-z0-9_]*)'?")


def _blank_span(line: str, start: int, end: int) -> str:
    return line[:start] + " " * (end - start) + line[end:]


def _strip_comments_and_strings(body: str, keep_strings: bool = False) -> str:
    out: list[str] = []
    for line in body.splitlines(keepends=True):
        nl = len(line) - len(line.rstrip("\n"))
        text, tail = (line[: len(line) - nl], line[len(line) - nl:]) if nl else (line, "")
        i = 0
        quote: str | None = None
        q_start = 0
        while i < len(text):
            ch = text[i]
            if quote is None:
                if ch == "\\":
                    i += 2
                    continue
                if ch == "#":
                    text = _blank_span(text, i, len(text))
                    break
                if ch in "\"'":
                    quote = ch
                    q_start = i
            else:
                if ch == "\\" and quote == '"':
                    i += 2
                    continue
                if ch == quote:
                    if not keep_strings:
                        text = _blank_span(text, q_start + 1, i)
                    quote = None
            i += 1
        out.append(text + tail)
    return "".join(out)
_BASH_CASE_VERB_RE = re.compile(
    r"^([ \t]+)([a-z0-9][a-z0-9|_*?.\-]*)\)", re.MULTILINE
)


def _strip_heredocs(body: str) -> str:
    out: list[str] = []
    pending: list[str] = []
    terminator: str | None = None
    for line in body.splitlines(keepends=True):
        if terminator is None:
            out.append(line)
            for m in _HEREDOC_RE.finditer(line):
                pending.append(m.group(1))
            if pending:
                terminator = pending.pop(0)
            continue
        if line.strip() == terminator:
            out.append(line)
            terminator = pending.pop(0) if pending else None
        else:
            out.append(" " * (len(line) - 1) + "\n" if line.endswith("\n") else " " * len(line))
    return "".join(out)


def _outer_case_arms(body: str) -> "list[tuple[int, int, int, list[str]]]":
    labels = [
        (m.start(), m.end(), m.group(1), m.group(2))
        for m in _BASH_CASE_VERB_RE.finditer(body)
    ]
    if not labels:
        return []
    indent = min(len(ind) for _, _, ind, _ in labels)
    outer = [(s, e, lbl) for s, e, ind, lbl in labels if len(ind) == indent]
    arms: list[tuple[int, int, int, list[str]]] = []
    for i, (start, label_end, lbl) in enumerate(outer):
        end = outer[i + 1][0] if i + 1 < len(outer) else len(body)
        arms.append((start, label_end, end, lbl.split("|")))
    return arms


def _preamble_flags(body: str) -> set[str]:
    arms = _outer_case_arms(body)
    return _case_flags(body if not arms else body[: arms[0][0]])


_BASH_TEST_FLAG_RE = re.compile(r"(?:==|!=|=)[ \t]*\"?(--[a-zA-Z0-9\-]+)\"?")


def _test_compare_flags(body: str) -> set[str]:
    flags: set[str] = set()
    for line in body.splitlines():
        if "[[" not in line and "[ " not in line:
            continue
        for token in _BASH_TEST_FLAG_RE.findall(line):
            if token != "--":
                flags.add(token)
    return flags


def _case_label_flags(body: str) -> set[str]:
    flags: set[str] = set()
    for group in _BASH_CASE_FLAG_RE.findall(body):
        for token in group.split("|"):
            token = token.split("=")[0]
            if token.startswith("--") and token != "--":
                flags.add(token)
    return flags


def _case_flags(body: str) -> set[str]:
    labels = _case_label_flags(_strip_comments_and_strings(body))
    return labels | _test_compare_flags(
        _strip_comments_and_strings(body, keep_strings=True)
    )


def _bash_main_switch(bin_path: Path = BIN_BEACON) -> str:
    if not bin_path.exists():
        return ""
    text = bin_path.read_text(encoding="utf-8")
    starts = [m.start() for m in re.finditer(r'^case "\$\{1:-\}" in$', text, re.MULTILINE)]
    if not starts:
        return ""
    rest = text[starts[-1]:]
    m = re.search(r"^esac\s*$", rest, re.MULTILINE)
    return rest[: m.end()] if m else rest


def _bash_function_body(name: str, source: str) -> "str | None":
    header = re.compile(r"^" + re.escape(name) + r"\(\)", re.MULTILINE)
    m = header.search(source)
    if m is None:
        return None
    nxt = _BASH_FUNC_RE.search(source, m.end())
    return source[m.start(): nxt.start() if nxt else len(source)]


def _bash_fn_name(tokens: "list[str]") -> str:
    return "cmd_" + "_".join(tokens).replace("-", "_")


_BASH_DELEGATE_RE = re.compile(
    r"""exec\s+(?:"[^"]*/bin/beacon"|\$?\{?BEACON[A-Z_]*\}?/bin/beacon|beacon)\s+"""
    r"""((?:[a-z][a-z0-9\-]*\s+){1,3})""",
    re.VERBOSE,
)


def _delegated_flags(
    body: str, bin_path: Path = BIN_BEACON, _depth: int = 0
) -> set[str]:
    if _depth > 2:
        return set()
    flags: set[str] = set()
    for m in _BASH_DELEGATE_RE.finditer(body):
        target = [tok for tok in m.group(1).split() if not tok.startswith("-")]
        if not target:
            continue
        got = bash_flags_for_path(target, bin_path)
        if got:
            flags |= got
    return flags


def bash_flags_for_path(
    tokens: "list[str]", bin_path: Path = BIN_BEACON
) -> "set[str] | None":
    if not tokens:
        return None
    source = _strip_heredocs(_bash_function_source(bin_path))

    body: str | None = None
    rest: list[str] = []
    for cut in range(len(tokens), 0, -1):
        body = _bash_function_body(_bash_fn_name(tokens[:cut]), source)
        if body is not None:
            rest = list(tokens[cut:])
            break
    if body is None:
        main = _strip_heredocs(_bash_main_switch(bin_path))
        for _s, content, end, alts in _outer_case_arms(main):
            if tokens[0] in alts:
                body = main[content:end]
                rest = list(tokens[1:])
                break
    if body is None:
        return None

    flags = _preamble_flags(body)
    for token in rest:
        for _s, content, end, alts in _outer_case_arms(body):
            if token in alts:
                body = body[content:end]
                flags |= _preamble_flags(body)
                break
        else:
            return flags
    flags |= _case_flags(body)
    return flags | _delegated_flags(body, bin_path)


def python_flags_for_path(tokens: "list[str]", parser=None) -> "set[str] | None":
    if not tokens:
        return None
    if parser is None:
        try:
            parser = _load_dispatch_parser()
        except Exception as e:
            print(f"[cli-drift] WARN: could not load dispatch parser ({e})",
                  file=sys.stderr)
            return None
    node = parser
    for token in tokens:
        action = _subparsers_action(node)
        if action is None or token not in action.choices:
            return None
        node = action.choices[token]
    return {
        opt
        for action in node._actions
        for opt in action.option_strings
        if opt.startswith("--")
    }


_REGISTRY_FLAG_RE = re.compile(r"^(--[a-zA-Z0-9][a-zA-Z0-9\-]*)")


def _registry_entries(commands_py: Path = COMMANDS_PY) -> "list[dict]":
    if not commands_py.exists():
        return []
    spec = importlib.util.spec_from_file_location("_beacon_commands_reg", commands_py)
    if spec is None or spec.loader is None:
        return []
    lib_path = str(commands_py.parent)
    added = False
    if lib_path not in sys.path:
        sys.path.insert(0, lib_path)
        added = True
    try:
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return list(mod._help_registry())
    except Exception as e:
        print(f"[cli-drift] WARN: could not read _help_registry ({e})", file=sys.stderr)
        return []
    finally:
        if added:
            try:
                sys.path.remove(lib_path)
            except ValueError:
                pass


def _registry_path(command: str) -> "list[str] | None":
    path = verb_path(command)
    return path or None


def collect_help_flag_drift(
    bin_path: Path = BIN_BEACON,
    commands_py: Path = COMMANDS_PY,
    parser=None,
) -> dict:
    ghosts: list[str] = []
    unresolved: list[str] = []
    matched_allow: dict[tuple[str, ...], set[str]] = {}

    for entry in _registry_entries(commands_py):
        command = entry.get("command", "")
        advertised: set[str] = set()
        for raw in entry.get("flags", []) or []:
            m = _REGISTRY_FLAG_RE.match(str(raw).strip())
            if m:
                advertised.add(m.group(1))
        if not advertised:
            continue
        path = _registry_path(command)
        if path is None:
            continue

        real: set[str] = set()
        anchored = False
        for getter in (
            lambda: python_flags_for_path(path, parser=parser),
            lambda: bash_flags_for_path(path, bin_path),
        ):
            got = getter()
            if got is not None:
                anchored = True
                real |= got
        if not anchored:
            unresolved.append(command)
            continue

        key = tuple(path)
        allowed = ALLOW_ADVERTISED_FLAG.get(key, set())
        for flag in sorted(advertised - real):
            if flag in allowed:
                matched_allow.setdefault(key, set()).add(flag)
            else:
                ghosts.append(f"{command} {flag}")

    stale: list[str] = []
    for key, flags in ALLOW_ADVERTISED_FLAG.items():
        for flag in sorted(flags - matched_allow.get(key, set())):
            stale.append("beacon " + " ".join(key) + " " + flag)

    return {
        "ok": not (ghosts or stale),
        "ghost_flags": sorted(ghosts),
        "unresolved": sorted(unresolved),
        "stale_allowlist": sorted(stale),
    }


def _noun_alias_map(parser) -> "dict[str, str]":
    top = _subparsers_action(parser)
    if top is None:
        return {}
    groups: "dict[int, list[str]]" = {}
    for name, p in top.choices.items():
        groups.setdefault(id(p), []).append(name)
    amap: "dict[str, str]" = {}
    for names in groups.values():
        canon = max(names, key=len)
        for n in names:
            amap[n] = canon
    return amap


def python_sub_verbs(
    python_dispatch_path: Path = PYTHON_DISPATCH,
    parser=None,
) -> "dict[str, set[str]]":
    if parser is None:
        parser = _load_dispatch_parser(python_dispatch_path)
    amap = _noun_alias_map(parser)
    top = _subparsers_action(parser)
    out: "dict[str, set[str]]" = {}
    if top is None:
        return out
    for noun, np in top.choices.items():
        nested = _subparsers_action(np)
        if nested is None:
            continue
        out.setdefault(amap.get(noun, noun), set()).update(nested.choices)
    return out


_BIN_NOUN_CASE_RE = re.compile(r"^    ([a-z][a-z0-9_|-]*)\)\s*$")
_BIN_INNER_CASE_OPEN_RE = re.compile(r"case .*? in\s*$")
_BIN_INNER_LABEL_RE = re.compile(r"^\s+([a-z][a-z0-9_|-]*)\)(?:\s|$)")
_BIN_BRANCH_END_RE = re.compile(r"^        ;;\s*$")
_BIN_ESAC_RE = re.compile(r"^\s+esac\s*$")


def parse_bin_sub_verbs(
    bin_path: Path = BIN_BEACON,
    alias_map: "dict[str, str] | None" = None,
) -> "dict[str, set[str]]":
    if alias_map is None:
        alias_map = {}
    lines = bin_path.read_text(encoding="utf-8").splitlines()
    out: "dict[str, set[str]]" = {}
    in_main = False
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        if line == 'case "${1:-}" in':
            in_main = True
            i += 1
            continue
        if in_main and line == "esac":
            in_main = False
            i += 1
            continue
        if in_main:
            m = _BIN_NOUN_CASE_RE.match(line)
            if m:
                nouns = [x for x in m.group(1).split("|") if not x.startswith("-")]
                j = i + 1
                depth = 0
                while j < n:
                    lj = lines[j]
                    if depth == 0 and _BIN_BRANCH_END_RE.match(lj):
                        break
                    if _BIN_INNER_CASE_OPEN_RE.search(lj):
                        depth += 1
                        j += 1
                        continue
                    if _BIN_ESAC_RE.match(lj):
                        depth -= 1
                        j += 1
                        continue
                    if depth == 1:
                        lm = _BIN_INNER_LABEL_RE.match(lj)
                        if lm:
                            for sub in lm.group(1).split("|"):
                                if sub == "*":
                                    continue
                                for nn in nouns:
                                    canon = alias_map.get(nn, nn)
                                    out.setdefault(canon, set()).add(sub)
                    j += 1
                i = j
                continue
        i += 1
    return out


def collect_subverb_drift(
    bin_path: Path = BIN_BEACON,
    python_dispatch_path: Path = PYTHON_DISPATCH,
) -> dict:
    parser = _load_dispatch_parser(python_dispatch_path)
    amap = _noun_alias_map(parser)
    py = python_sub_verbs(python_dispatch_path, parser=parser)
    bash = parse_bin_sub_verbs(bin_path, alias_map=amap)

    missing_from_python: set[str] = set()
    missing_from_bash: set[str] = set()
    for noun in set(py) & set(bash):
        for sub in bash[noun] - py[noun]:
            missing_from_python.add(f"{noun} {sub}")
        for sub in py[noun] - bash[noun]:
            missing_from_bash.add(f"{noun} {sub}")

    missing_from_python -= ALLOW_SUBVERB_MISSING_FROM_PYTHON
    missing_from_bash -= ALLOW_SUBVERB_MISSING_FROM_BASH
    return {
        "ok": not (missing_from_python or missing_from_bash),
        "missing_from_python_subverbs": sorted(missing_from_python),
        "missing_from_bash_subverbs": sorted(missing_from_bash),
    }


_HAND_DISPATCH_SUB_VARS = ("sub", "subcmd", "sub_cmd")


def python_hand_dispatched_sub_verbs(
    python_dispatch_path: Path = PYTHON_DISPATCH,
    nouns: "set[str] | None" = None,
) -> "dict[str, set[str]]":
    import ast
    tree = ast.parse(python_dispatch_path.read_text(encoding="utf-8"))
    out: "dict[str, set[str]]" = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if not node.name.startswith("_handle_"):
            continue
        noun = node.name[len("_handle_"):].replace("_", "-")
        if nouns is not None and noun not in nouns:
            continue
        found: "set[str]" = set()
        for inner in ast.walk(node):
            if not isinstance(inner, ast.Compare) or len(inner.ops) != 1:
                continue
            if not isinstance(inner.ops[0], (ast.Eq, ast.In)):
                continue
            left = inner.left
            name = left.id if isinstance(left, ast.Name) else (
                left.attr if isinstance(left, ast.Attribute) else None)
            if name not in _HAND_DISPATCH_SUB_VARS:
                continue
            for cmp_node in inner.comparators:
                if isinstance(cmp_node, ast.Constant) and isinstance(cmp_node.value, str):
                    found.add(cmp_node.value)
                elif isinstance(cmp_node, (ast.Tuple, ast.List, ast.Set)):
                    for elt in cmp_node.elts:
                        if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                            found.add(elt.value)
        if found:
            out[noun] = found
    return out


def collect_hand_dispatch_subverb_drift(
    bin_path: Path = BIN_BEACON,
    python_dispatch_path: Path = PYTHON_DISPATCH,
) -> dict:
    parser = _load_dispatch_parser(python_dispatch_path)
    amap = _noun_alias_map(parser)
    py_subparser = python_sub_verbs(python_dispatch_path, parser=parser)
    bash = parse_bin_sub_verbs(bin_path, alias_map=amap)
    hand_nouns = set(bash) - set(py_subparser)
    py_hand = python_hand_dispatched_sub_verbs(python_dispatch_path, nouns=hand_nouns)

    missing: "set[str]" = set()
    for noun in sorted(hand_nouns & set(py_hand)):
        for sub in bash[noun] - py_hand[noun]:
            missing.add(f"{noun} {sub}")
    missing -= ALLOW_HAND_DISPATCH_MISSING_FROM_PYTHON
    return {
        "ok": not missing,
        "missing_from_python_hand_dispatch": sorted(missing),
    }


_REQUIRES_FN_RE = re.compile(r"^#[ \t]*requires-fn:[ \t]*(.*)$", re.MULTILINE)
_REQUIRES_VAR_RE = re.compile(r"^#[ \t]*requires-var:[ \t]*(.*)$", re.MULTILINE)
_REQUIRES_CMD_RE = re.compile(r"^#[ \t]*requires-cmd:[ \t]*(.*)$", re.MULTILINE)


def collect_requires_drift(bin_path: Path = BIN_BEACON) -> dict:
    bin_text = bin_path.read_text(encoding="utf-8")
    defined_fns = {
        m.group(1)
        for m in re.finditer(r"^([A-Za-z_][A-Za-z0-9_]*)\(\)", bin_text, re.MULTILINE)
    }
    assigned_vars = {
        m.group(1)
        for m in re.finditer(
            r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=", bin_text, re.MULTILINE
        )
    }
    assigned_vars |= {
        m.group(1)
        for m in re.finditer(r"\bexport\s+([A-Za-z_][A-Za-z0-9_]*)", bin_text)
    }

    lib_dir = bin_path.parent / "lib"
    missing_fn: list[str] = []
    missing_var: list[str] = []
    undeclared_cmd: list[str] = []
    missing_cmd: list[str] = []
    fam_files = sorted(lib_dir.glob("cmd_*.sh")) if lib_dir.is_dir() else []
    cmd_def_file: dict[str, str] = {}
    for fam in fam_files:
        for m in re.finditer(r"^(cmd_[a-z0-9_]+)\(\)", fam.read_text(encoding="utf-8"), re.MULTILINE):
            cmd_def_file[m.group(1)] = fam.name
    for m in re.finditer(r"^(cmd_[a-z0-9_]+)\(\)", bin_text, re.MULTILINE):
        cmd_def_file.setdefault(m.group(1), bin_path.name)
    call_re = re.compile(r"(?:^|;|&&|\|\||\bthen\b|\bdo\b|\belse\b)\s*(cmd_[a-z0-9_]+)\b")
    if lib_dir.is_dir():
        for family in fam_files:
            ftext = family.read_text(encoding="utf-8")
            local_defs = {m.group(1) for m in re.finditer(r"^(cmd_[a-z0-9_]+)\(\)", ftext, re.MULTILINE)}
            declared_cmd: set[str] = set()
            for m in _REQUIRES_FN_RE.finditer(ftext):
                for sym in m.group(1).split():
                    if sym not in defined_fns:
                        missing_fn.append(f"{family.name}: {sym}")
            for m in _REQUIRES_VAR_RE.finditer(ftext):
                for sym in m.group(1).split():
                    if sym not in assigned_vars:
                        missing_var.append(f"{family.name}: {sym}")
            for m in _REQUIRES_CMD_RE.finditer(ftext):
                for sym in m.group(1).split():
                    declared_cmd.add(sym)
                    if sym not in cmd_def_file:
                        missing_cmd.append(f"{family.name}: {sym} (declared, defined nowhere)")
            for raw in ftext.splitlines():
                if raw.lstrip().startswith("#"):
                    continue
                for m in call_re.finditer(raw):
                    tok = m.group(1)
                    if tok in local_defs:
                        continue
                    if tok in cmd_def_file and cmd_def_file[tok] != family.name:
                        if tok not in declared_cmd:
                            undeclared_cmd.append(f"{family.name}: {tok} (calls it, not in requires-cmd)")
    undeclared_cmd = sorted(set(undeclared_cmd))
    return {
        "ok": not (missing_fn or missing_var or missing_cmd or undeclared_cmd),
        "missing_requires_fn": sorted(missing_fn),
        "missing_requires_var": sorted(missing_var),
        "missing_requires_cmd": sorted(missing_cmd),
        "undeclared_cross_lib_cmd": undeclared_cmd,
    }


AUDIT_UNION_PARSER_VERBS: set = {
    "opportunity activity",
    "opportunity contract",
}

AUDIT_SURFACE_EXEMPT: dict = {
    "acquisition cancel": "`acquisition delete` の別名。delete 行が 'aliases: cancel, rm' として併記する。",
    "acquisition rm": "同上 (`acquisition delete` の別名)。",
    "acquisition status": "下位の汎用形。利用者向けには意図動詞 `acquisition start` / `done` が行を持つ。",
    "opportunity contract": (
        "union パーサが `--acknowledge` を受理するのは **免除を提供するためではなく、"
        "verb ごとに明示的に断るため** (`_allowed_flags` のどの verb もこの旗を許可しない)。"
        "つまりこの動詞に監査の免除経路は無く、終端 verb である `contract cancel` は "
        "`--reason` 必須として README / help に行を持つ。母集団の導出 "
        "(= 旗を受理する動詞) がここだけ実態とずれるので免除する。"
        "**免除が有効なのは「断り続けている」間だけ** — 実際に免除経路を足したら "
        "tests/test_audit_contract_surfaces_e6912.py の "
        "test_contract_cancel_refuses_the_acknowledge_waiver が赤くなり、"
        "README / help を直す必要が出る。"),
}


def _audit_parser():
    try:
        return _load_dispatch_parser()
    except Exception as e:
        print(f"[cli-drift] WARN: could not load dispatch parser ({e})",
              file=sys.stderr)
        return None


def _audit_leaf_flags(parser=None) -> dict:
    if parser is None:
        parser = _audit_parser()
    if parser is None:
        return {}
    out: dict = {}

    def walk(node, path):
        subs = [a for a in node._actions
                if isinstance(a, argparse._SubParsersAction)]
        if not subs:
            out[tuple(path)] = {s for a in node._actions for s in a.option_strings}
            return
        for a in subs:
            for name, sp in a.choices.items():
                walk(sp, path + [name])

    walk(parser, [])
    return out


def _readme_rows(readme_path: Path) -> list:
    rows = []
    for line in readme_path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"\|\s*`([^`]+)`\s*\|", line)
        if m:
            rows.append(m.group(1))
    return rows


def collect_audit_contract_drift(
    bin_path: Path = BIN_BEACON,
    commands_path: Path = COMMANDS_PY,
    readme_path: Path = README,
    python_dispatch_path: Path = PYTHON_DISPATCH,
) -> dict:
    parser = _audit_parser()
    leaves = _audit_leaf_flags(parser)
    if not leaves:
        return {"ok": True, "missing_from_readme": [], "missing_from_help": [],
                "missing_from_bash": [], "suspicious_acknowledge": [],
                "stale_exempt": []}

    _alias_map = _noun_alias_map(parser) or {}
    alias_nouns = {k for k, v in _alias_map.items() if k != v}
    readme_rows = _readme_rows(readme_path)
    registry = {e["command"]: e.get("flags", []) or []
                for e in _registry_entries(commands_path)}
    bin_text = bin_path.read_text(encoding="utf-8") if bin_path.exists() else ""
    lib_dir = bin_path.parent / "lib"
    bash_text = bin_text + "".join(
        f.read_text(encoding="utf-8") for f in sorted(lib_dir.glob("cmd_*.sh"))
    ) if lib_dir.is_dir() else bin_text

    missing_readme: list = []
    missing_help: list = []
    missing_bash: list = []
    suspicious: list = []
    seen: set = set()

    for path, opts in sorted(leaves.items()):
        if not path or "--acknowledge" not in opts:
            continue
        if path[0] in alias_nouns:
            continue
        verb = " ".join(path)
        if "--reason" not in opts:
            suspicious.append(verb)
            continue
        seen.add(verb)
        if verb in AUDIT_SURFACE_EXEMPT:
            continue
        spelled = "beacon " + verb
        rows = [r for r in readme_rows
                if r == spelled or r.startswith(spelled + " ")]
        if not rows or not any("--acknowledge" in r for r in rows):
            missing_readme.append(verb)
        reg = [c for c in registry if c == spelled or c.startswith(spelled + " ")]
        if not reg or not any("--acknowledge" in f
                              for c in reg for f in registry[c]):
            missing_help.append(verb)
        if verb not in AUDIT_UNION_PARSER_VERBS:
            fn = "cmd_" + "_".join(p.replace("-", "_") for p in path)
            body = _bash_function_body(fn, bash_text)
            if body is not None and "--acknowledge)" not in body:
                missing_bash.append(verb)

    stale = sorted(set(AUDIT_SURFACE_EXEMPT) - seen)
    return {
        "ok": not (missing_readme or missing_help or missing_bash
                   or suspicious or stale),
        "missing_from_readme": sorted(missing_readme),
        "missing_from_help": sorted(missing_help),
        "missing_from_bash": sorted(missing_bash),
        "suspicious_acknowledge": sorted(suspicious),
        "stale_exempt": stale,
    }


def collect_drift(
    bin_path: Path = BIN_BEACON,
    commands_path: Path = COMMANDS_PY,
    readme_path: Path = README,
    python_dispatch_path: Path = PYTHON_DISPATCH,
) -> dict:
    bin_verbs = parse_bin_beacon(bin_path)
    json_verbs = parse_help_json(commands_path)
    readme_verbs = parse_readme(readme_path)

    union = bin_verbs | json_verbs | readme_verbs

    json_missing: set[str] = set()
    readme_missing: set[str] = set()

    for v in union:
        if v == "":
            continue
        in_json = v in json_verbs
        in_readme = v in readme_verbs
        if not in_json and v not in ALLOW_MISSING_FROM_HELP_JSON:
            json_missing.add(v)
        if not in_readme and v not in ALLOW_MISSING_FROM_README:
            readme_missing.add(v)

    bin_missing = {v for v in (json_verbs - bin_verbs) if v != ""}

    dispatch_drift = collect_dispatch_drift(bin_path, python_dispatch_path)

    flag_parity = collect_flag_parity(bin_path, python_dispatch_path)

    subverb_drift = collect_subverb_drift(bin_path, python_dispatch_path)

    hand_drift = collect_hand_dispatch_subverb_drift(bin_path, python_dispatch_path)

    requires_drift = collect_requires_drift(bin_path)

    help_flag_drift = collect_help_flag_drift(bin_path, commands_path)

    audit_drift = collect_audit_contract_drift(
        bin_path, commands_path, readme_path, python_dispatch_path)

    report = {
        "ok": not (
            bin_missing
            or json_missing
            or readme_missing
            or not dispatch_drift["ok"]
            or not flag_parity["ok"]
            or not subverb_drift["ok"]
            or not hand_drift["ok"]
            or not requires_drift["ok"]
            or not help_flag_drift["ok"]
            or not audit_drift["ok"]
        ),
        "missing_requires_fn": requires_drift["missing_requires_fn"],
        "missing_requires_var": requires_drift["missing_requires_var"],
        "missing_requires_cmd": requires_drift["missing_requires_cmd"],
        "undeclared_cross_lib_cmd": requires_drift["undeclared_cross_lib_cmd"],
        "bin_verbs": sorted(bin_verbs),
        "json_verbs": sorted(json_verbs),
        "readme_verbs": sorted(readme_verbs),
        "missing_from_bin_help": sorted(bin_missing),
        "missing_from_help_json": sorted(json_missing),
        "missing_from_readme": sorted(readme_missing),
        "bash_dispatch_verbs": dispatch_drift["bash_verbs"],
        "python_dispatch_verbs": dispatch_drift["python_verbs"],
        "missing_from_python_dispatch": dispatch_drift["missing_from_python_dispatch"],
        "missing_from_bash_dispatch": dispatch_drift["missing_from_bash_dispatch"],
        "missing_from_python_flags": flag_parity["missing_from_python_flags"],
        "missing_from_bash_flags": flag_parity["missing_from_bash_flags"],
        "missing_bash_functions": flag_parity["missing_bash_functions"],
        "missing_from_python_subverbs": subverb_drift["missing_from_python_subverbs"],
        "missing_from_bash_subverbs": subverb_drift["missing_from_bash_subverbs"],
        "missing_from_python_hand_dispatch": hand_drift["missing_from_python_hand_dispatch"],
        "ghost_flags": help_flag_drift["ghost_flags"],
        "ghost_flag_unresolved": help_flag_drift["unresolved"],
        "stale_advertised_flag_allowlist": help_flag_drift["stale_allowlist"],
        "audit_missing_from_readme": audit_drift["missing_from_readme"],
        "audit_missing_from_help": audit_drift["missing_from_help"],
        "audit_missing_from_bash": audit_drift["missing_from_bash"],
        "audit_suspicious_acknowledge": audit_drift["suspicious_acknowledge"],
        "audit_stale_exempt": audit_drift["stale_exempt"],
    }
    return report


def _format_text(report: dict) -> str:
    if report["ok"]:
        return (
            "[cli-drift] OK: bin/beacon, cmd_help_json, README CLI tables, "
            "bash↔Python dispatch, required flag parity, and the "
            "terminal-transition audit contract (--reason / --acknowledge) "
            "are aligned.\n"
        )
    lines = ["[cli-drift] Drift detected between CLI source-of-truth surfaces:", ""]
    if report["missing_from_bin_help"]:
        lines.append("  - missing from bin/beacon usage() (not shown by `beacon --help`):")
        for v in report["missing_from_bin_help"]:
            lines.append(f"      beacon {v}")
        lines.append("    -> add a line under the matching section in bin/beacon's usage() heredoc.")
    if report["missing_from_help_json"]:
        lines.append("  - missing from cmd_help_json (not shown by `beacon help --json`):")
        for v in report["missing_from_help_json"]:
            lines.append(f"      beacon {v}")
        lines.append("    -> add an entry to the `commands` list in lib/commands.py:cmd_help_json.")
    if report["missing_from_readme"]:
        lines.append("  - missing from README ## CLI Commands tables:")
        for v in report["missing_from_readme"]:
            lines.append(f"      beacon {v}")
        lines.append("    -> add a row to the matching ### subsection in README.md.")
    if report.get("missing_from_python_dispatch"):
        lines.append("  - in bash dispatch but missing from beacon_cli/dispatch.py _HANDLERS:")
        for v in report["missing_from_python_dispatch"]:
            lines.append(f"      beacon {v}")
        lines.append("    -> Windows pipx users hit `argparse invalid choice` for these.")
        lines.append("    -> add `_handle_<verb>` + `sub.add_parser('<verb>', ...)` in")
        lines.append("       beacon_cli/dispatch.py and register in _HANDLERS, OR add")
        lines.append("       the verb to ALLOW_BASH_ONLY_DISPATCH if intentionally bash-only.")
    if report.get("missing_from_bash_dispatch"):
        lines.append("  - in beacon_cli/dispatch.py _HANDLERS but missing from bin/beacon main case:")
        for v in report["missing_from_bash_dispatch"]:
            lines.append(f"      beacon {v}")
        lines.append("    -> macOS/Linux users won't see these (bash is the default path).")
        lines.append("    -> add the verb to bin/beacon's main case, OR add it to")
        lines.append("       ALLOW_PYTHON_ONLY_DISPATCH if intentionally Python-only.")
    if report.get("missing_from_python_flags"):
        lines.append("  - required flag missing from Python dispatch subparser (beacon_cli/dispatch.py):")
        for v in report["missing_from_python_flags"]:
            lines.append(f"      beacon {v}")
        lines.append("    -> add the flag to the matching sub.add_parser(...).add_argument(...) in")
        lines.append("       beacon_cli/dispatch.py so Windows/pipx users get the same contract.")
    if report.get("missing_from_bash_flags"):
        lines.append("  - required flag missing from bash cmd_* arg-loop (bin/beacon):")
        for v in report["missing_from_bash_flags"]:
            lines.append(f"      beacon {v}")
        lines.append("    -> add a `--flag)` case to the matching cmd_<verb>() loop in bin/beacon,")
        lines.append("       OR revise REQUIRED_FLAG_PARITY if the contract intentionally changed.")
    if report.get("missing_bash_functions"):
        lines.append("  - bash cmd_<verb>() function itself not found in bin/beacon:")
        for v in report["missing_bash_functions"]:
            lines.append(f"      beacon {v}  (expected function: cmd_{v.replace(' ', '_')}())")
        lines.append("    -> the whole handler is absent (renamed/removed), not just a flag.")
        lines.append("       Add/rename the cmd_<verb>() function in bin/beacon, OR fix the verb")
        lines.append("       key in REQUIRED_FLAG_PARITY if it no longer matches a real function.")
    if report.get("missing_from_python_subverbs"):
        lines.append("  - sub-verb in bin/beacon routing but NOT a Python subparser choice:")
        for v in report["missing_from_python_subverbs"]:
            lines.append(f"      beacon {v}")
        lines.append("    -> Windows/pipx users hit `argparse invalid choice` on the sub-verb.")
        lines.append("    -> register it via `<noun>_sub.add_parser('<sub>', ...)` in")
        lines.append("       beacon_cli/dispatch.py, OR add it to ALLOW_SUBVERB_MISSING_FROM_PYTHON")
        lines.append("       if the sub-verb is intentionally bash-only for now.")
    if report.get("missing_from_python_hand_dispatch"):
        lines.append("  - sub-verb in bin/beacon routing but NOT branched on in the Python handler:")
        for v in report["missing_from_python_hand_dispatch"]:
            lines.append(f"      beacon {v}")
        lines.append("    -> this noun dispatches sub-verbs by hand, so the token does NOT")
        lines.append("       raise `invalid choice` — it falls through to the noun's catch-all.")
        lines.append("       For `note` that means it is SAVED AS A NOTE (observed: ms-160 e-6715).")
        lines.append("    -> add an `if sub == \"<sub>\":` branch in beacon_cli/dispatch.py's")
        lines.append("       _handle_<noun>, OR add it to ALLOW_HAND_DISPATCH_MISSING_FROM_PYTHON.")
    if report.get("missing_from_bash_subverbs"):
        lines.append("  - sub-verb registered as a Python subparser choice but missing from bin/beacon:")
        for v in report["missing_from_bash_subverbs"]:
            lines.append(f"      beacon {v}")
        lines.append("    -> macOS/Linux (bash) users can't reach it.")
        lines.append("    -> add the inner-case label in bin/beacon's main switch, OR add it to")
        lines.append("       ALLOW_SUBVERB_MISSING_FROM_BASH if it's an intentional Python-only alias.")
    if report.get("missing_requires_fn"):
        lines.append("  - bin/lib/cmd_*.sh `# requires-fn:` names a function absent from bin/beacon:")
        for v in report["missing_requires_fn"]:
            lines.append(f"      {v}")
        lines.append("    -> the family file declares a helper dep that no longer exists (renamed/removed).")
        lines.append("       Fix the `# requires-fn:` line, or restore the function in bin/beacon.")
    if report.get("missing_requires_var"):
        lines.append("  - bin/lib/cmd_*.sh `# requires-var:` names a variable absent from bin/beacon:")
        for v in report["missing_requires_var"]:
            lines.append(f"      {v}")
        lines.append("    -> the family file declares a variable dep that isn't assigned/exported in bin/beacon.")
        lines.append("       Fix the `# requires-var:` line, or set the variable in bin/beacon.")
    if report.get("missing_requires_cmd"):
        lines.append("  - bin/lib/cmd_*.sh `# requires-cmd:` names a cmd_* defined nowhere:")
        for v in report["missing_requires_cmd"]:
            lines.append(f"      {v}")
        lines.append("    -> fix the `# requires-cmd:` line, or restore the cmd_* function.")
    if report.get("undeclared_cross_lib_cmd"):
        lines.append("  - bin/lib/cmd_*.sh calls a cmd_* from another family file but doesn't declare it:")
        for v in report["undeclared_cross_lib_cmd"]:
            lines.append(f"      {v}")
        lines.append("    -> add the called function to that file's `# requires-cmd:` line so the")
        lines.append("       lib→lib dependency is a machine-verified contract (a zero-context reader")
        lines.append("       must see the dep without grepping all of bin/lib/).")
    if report.get("ghost_flags"):
        lines.append("  - help advertises a flag NO front accepts (`beacon help --json` lies):")
        for v in report["ghost_flags"]:
            lines.append(f"      {v}")
        lines.append("    -> an AI that trusts help calls this and gets rejected (or, worse, the flag")
        lines.append("       is silently dropped). Fix the `flags` list of that row in")
        lines.append("       lib/commands.py:_help_registry to match the parsers — or implement the")
        lines.append("       flag if help was describing the intent. Only if it genuinely cannot be")
        lines.append("       resolved here, add it to ALLOW_ADVERTISED_FLAG with a reason.")
    if report.get("stale_advertised_flag_allowlist"):
        lines.append("  - ALLOW_ADVERTISED_FLAG entry no longer matches any drift:")
        for v in report["stale_advertised_flag_allowlist"]:
            lines.append(f"      {v}")
        lines.append("    -> the drift it covered is fixed; delete the line. Leaving it in place")
        lines.append("       would silently swallow the next regression on that same flag.")
    if report.get("audit_missing_from_readme"):
        lines.append("  - 終端遷移の監査の旗を README が伝えていない動詞:")
        for v in report["audit_missing_from_readme"]:
            lines.append(f"      beacon {v}")
        lines.append("    -> その動詞は --reason か --acknowledge が無いと拒否される。README が")
        lines.append("       黙っていると、読んだ人は旗なしで呼んで弾かれる。該当行に")
        lines.append("       `(--reason <text> \\| --acknowledge)` を足すこと (行が無いなら足す)。")
    if report.get("audit_missing_from_help"):
        lines.append("  - 終端遷移の監査の旗を help レジストリが伝えていない動詞:")
        for v in report["audit_missing_from_help"]:
            lines.append(f"      beacon {v}")
        lines.append("    -> `beacon help --json` を読む AI が旗なしで呼んで弾かれる。")
        lines.append("       lib/commands.py:_help_registry の該当行の `flags` に足すこと。")
    if report.get("audit_missing_from_bash"):
        lines.append("  - bash フロントが --acknowledge を受けない (python だけ受ける) 動詞:")
        for v in report["audit_missing_from_bash"]:
            lines.append(f"      beacon {v}")
        lines.append("    -> 関門は 1 つ (terminal_gate) なのに旗の入口が片側に無い状態。")
        lines.append("       bin/lib/cmd_*.sh の arg ループに `--acknowledge)` を足すこと。")
    if report.get("audit_suspicious_acknowledge"):
        lines.append("  - --acknowledge を受けるのに --reason を受けない動詞:")
        for v in report["audit_suspicious_acknowledge"]:
            lines.append(f"      beacon {v}")
        lines.append("    -> この検査は「--acknowledge は監査の免除にしか使わない」を前提に")
        lines.append("       母集団を導出している。別用途で付けたなら前提が崩れるので、")
        lines.append("       検査の母集団の決め方ごと見直すこと (黙って通さない)。")
    if report.get("audit_stale_exempt"):
        lines.append("  - AUDIT_SURFACE_EXEMPT に実在しない動詞が残っている:")
        for v in report["audit_stale_exempt"]:
            lines.append(f"      {v}")
        lines.append("    -> rename か削除で動詞が消えた。免除を消すこと (残すと、同名の")
        lines.append("       動詞が将来足されたときに検査を黙って素通りさせる)。")
    lines.append("")
    lines.append("Allowlists for intentional asymmetries live in scripts/check-cli-help-drift.py.")
    lines.append("This guard is part of ms-10 e-722 (doc & skill auto-sync) + ms-44 e-1171 (dispatch parity).")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=USAGE)
    parser.add_argument("--strict", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--bin", default=str(BIN_BEACON))
    parser.add_argument("--commands", default=str(COMMANDS_PY))
    parser.add_argument("--readme", default=str(README))
    parser.add_argument("--python-dispatch", default=str(PYTHON_DISPATCH))
    args = parser.parse_args(argv)

    report = collect_drift(
        bin_path=Path(args.bin),
        commands_path=Path(args.commands),
        readme_path=Path(args.readme),
        python_dispatch_path=Path(args.python_dispatch),
    )

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        sys.stdout.write(_format_text(report))

    if report["ok"]:
        return 0
    return 1 if args.strict else 0


if __name__ == "__main__":
    sys.exit(main())
