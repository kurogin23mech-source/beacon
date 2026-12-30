from __future__ import annotations

import re

READ_ONLY = "read-only"
SIDE_EFFECT = "side-effect"

BUILTIN_READ_ONLY = frozenset({
    "Read",
    "Grep",
    "Glob",
    "LS",
    "NotebookRead",
    "TodoRead",
    "WebSearch",
})

BUILTIN_SIDE_EFFECT = frozenset({
    "Write",
    "Edit",
    "MultiEdit",
    "NotebookEdit",
    "Bash",
    "WebFetch",
    "Task",
    "Agent",
    "Skill",
    "SlashCommand",
    "KillShell",
})

WRITE_VERBS = frozenset({
    "send", "create", "write", "delete", "post", "update", "dml", "add",
    "remove", "modify", "move", "copy", "share", "trash", "upload", "insert",
    "append", "set", "edit", "reply", "draft", "execute", "run", "manage",
    "revoke", "grant", "deploy", "publish", "cancel", "accept", "decline",
    "respond", "join", "leave", "mark", "flag", "forward", "restore",
    "duplicate", "merge", "protect", "hide", "rename", "replace", "apply",
    "sync", "install", "mint", "issue", "approve", "reject", "clear", "done",
    "start", "stop", "halt", "resume", "put", "patch", "drop", "alter",
    "download",
})

READ_VERBS = frozenset({
    "get", "list", "read", "search", "show", "describe", "view", "find",
    "query", "status", "about", "history", "replies", "unreads", "scopes",
    "info", "check", "detail", "details", "preview", "count",
})

_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_SEP = re.compile(r"[^A-Za-z0-9]+")


def _tokens(name: str) -> list[str]:
    spaced = _CAMEL_BOUNDARY.sub(" ", str(name or ""))
    parts = _SEP.sub(" ", spaced).split()
    return [p.lower() for p in parts if p]


def _classify_by_verb(name: str) -> str:
    toks = set(_tokens(name))
    if toks & WRITE_VERBS:
        return SIDE_EFFECT
    if toks & READ_VERBS:
        return READ_ONLY
    return SIDE_EFFECT


def has_write_verb(name: str) -> bool:
    if not isinstance(name, str) or not name.strip():
        return False
    target = name.strip()
    if target.startswith("mcp__"):
        target = target.split("__", 2)[2] if target.count("__") >= 2 else ""
        if not target:
            return False
    return bool(set(_tokens(target)) & WRITE_VERBS)


def ledger_name(tool_name, tool_input) -> str:
    name = tool_name.strip() if isinstance(tool_name, str) else ""
    if name == "Skill":
        return _skill_name(tool_input) or name
    return name


def _skill_name(tool_input) -> str:
    if not isinstance(tool_input, dict):
        return ""
    skill = tool_input.get("skill") or tool_input.get("name")
    if isinstance(skill, str) and skill.strip():
        return skill.strip()
    command = tool_input.get("command")
    if isinstance(command, str) and command.strip():
        first = command.strip().split()[0]
        return first.lstrip("/")
    return ""


def classify_tool(tool_name: str, tool_input: object = None,
                  declared: str = "") -> str:
    if not isinstance(tool_name, str) or not tool_name.strip():
        return SIDE_EFFECT
    name = tool_name.strip()

    if declared in (READ_ONLY, SIDE_EFFECT):
        return declared

    if name == "Skill":
        skill = _skill_name(tool_input)
        return _classify_by_verb(skill) if skill else SIDE_EFFECT

    if name in BUILTIN_READ_ONLY:
        return READ_ONLY
    if name in BUILTIN_SIDE_EFFECT:
        return SIDE_EFFECT

    if name.startswith("mcp__"):
        segment = name.split("__", 2)[2] if name.count("__") >= 2 else ""
        return _classify_by_verb(segment) if segment else SIDE_EFFECT

    return _classify_by_verb(name)


def is_side_effect(tool_name: str, tool_input: object = None,
                   declared: str = "") -> bool:
    return classify_tool(tool_name, tool_input, declared) == SIDE_EFFECT


__all__ = [
    "READ_ONLY",
    "SIDE_EFFECT",
    "BUILTIN_READ_ONLY",
    "BUILTIN_SIDE_EFFECT",
    "WRITE_VERBS",
    "READ_VERBS",
    "classify_tool",
    "ledger_name",
    "has_write_verb",
    "is_side_effect",
]
