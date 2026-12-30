#!/usr/bin/env python3
import argparse
import ast
import io
import json
import os
import re
import subprocess
import sys
import tokenize

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

HELP = """コメントと docstring が無いことを確かめる。

理由は決定ログに置く: beacon decision record --file <path> --what "<決定>" --rationale "<なぜ>"
理由が変わったら --supersedes <dec-xxxxxxxx> を付けて記録し直す。
制約は型とテストに、コードが見えない相手への文面 (--help、エラー文、MCP の説明) は値として書く。
YAML などの設定ファイルと Markdown は対象外。"""

ADVICE = ("消してください。コードから分からない理由なら、先に記録します: "
          "beacon decision record --file <path> --what \"<決定>\" --rationale \"<なぜ>\"")

SKIPPED = (".trash/", ".archive/", "mockups/", "mocks/", "desktop/dist/")

INSTALL = "python3 -m pip install -r requirements-comment-check.txt"

ALLOWED = {
    "python": re.compile(r"#!|#.*coding[:=]\s*[-\w.]+"),
    "bash": re.compile(r"#!|#\s*(shellcheck shell=\w+|requires-(fn|var|cmd):)"),
    "javascript": re.compile(r"#!|//\s*@BUILD:(SHARED|SKIP)-(START|END)\s*$"),
    "go": re.compile(r"//go:\w+|// \+build "),
    "rust": re.compile(r"(?!)"),
    "html": re.compile(r"(?!)"),
}

EXTENSIONS = {".py": "python", ".sh": "bash", ".js": "javascript", ".mjs": "javascript",
              ".go": "go", ".rs": "rust", ".html": "html"}

SCRIPT = re.compile(rb"(<script\b[^>]*>)(.*?)(</script>)", re.S | re.I)
STYLE = re.compile(rb"(<style\b[^>]*>)(.*?)(</style>)", re.S | re.I)


class ParserMissing(Exception):
    pass


def language_of(path: str, data: bytes) -> str:
    known = EXTENSIONS.get(os.path.splitext(path)[1])
    if known or not data.startswith(b"#!"):
        return known or ""
    first = data.split(b"\n", 1)[0]
    return "python" if b"python" in first else "bash" if b"sh" in first else ""


def _line_starts(data: bytes) -> list:
    return [0] + [i + 1 for i, byte in enumerate(data) if byte == 10]


def _python_spans(data: bytes) -> list:
    text = data.decode("utf-8")
    lines = text.splitlines(keepends=True)
    starts = _line_starts(data)

    def at(row, column):
        return starts[row - 1] + len(lines[row - 1][:column].encode("utf-8")) if row <= len(lines) else len(data)

    spans = [(at(*t.start), at(*t.end), "コメント")
             for t in tokenize.generate_tokens(io.StringIO(text).readline) if t.type == tokenize.COMMENT]
    for node in ast.walk(ast.parse(text)):
        body = getattr(node, "body", None)
        if (isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and body
                and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)):
            first = body[0]
            spans.append((starts[first.lineno - 1] + first.col_offset,
                          starts[first.end_lineno - 1] + first.end_col_offset, "docstring"))
    return sorted(spans)


def _parser(language: str):
    try:
        import importlib
        from tree_sitter import Language, Parser
        return Parser(Language(importlib.import_module(f"tree_sitter_{language}").language()))
    except ImportError as exc:
        raise ParserMissing(f"{language} の構文解析が要ります: {INSTALL}") from exc


def _tree_spans(language: str, data: bytes) -> list:
    spans, pending = [], [_parser(language).parse(data).root_node]
    while pending:
        node = pending.pop()
        if node.type in ("comment", "line_comment", "block_comment"):
            spans.append((node.start_byte, node.end_byte, "コメント"))
        else:
            pending.extend(node.children)
    return sorted(spans)


def _html_spans(data: bytes) -> list:
    spans, masked = [], bytearray(data)
    for found in SCRIPT.finditer(data):
        offset = found.start(2)
        spans += [(a + offset, b + offset, kind) for a, b, kind in _tree_spans("javascript", found.group(2))]
        masked[found.start():found.end()] = b" " * (found.end() - found.start())
    for found in STYLE.finditer(bytes(masked)):
        spans += [(m.start() + found.start(2), m.end() + found.start(2), "コメント")
                  for m in re.finditer(rb"/\*.*?\*/", found.group(2), re.S)]
        masked[found.start():found.end()] = b" " * (found.end() - found.start())
    spans += [(m.start(), m.end(), "コメント") for m in re.finditer(rb"<!--.*?-->", bytes(masked), re.S)]
    return sorted(spans)


def find(path: str, data: bytes) -> list:
    language = language_of(path, data)
    if not language:
        return []
    if language == "python":
        spans = _python_spans(data)
    elif language == "html":
        spans = _html_spans(data)
    else:
        spans = _tree_spans(language, data)
    allowed = ALLOWED["javascript" if language == "html" else language]
    return [(a, b, kind) for a, b, kind in spans
            if kind == "docstring" or not allowed.match(data[a:b].decode("utf-8", "replace"))]


def _tracked() -> list:
    listed = subprocess.run(["git", "ls-files", "-co", "--exclude-standard"], cwd=ROOT,
                            capture_output=True, text=True, check=True)
    return listed.stdout.splitlines()


def _expand(paths: list) -> list:
    out = []
    for path in paths:
        absolute = os.path.abspath(path)
        relative = os.path.relpath(absolute, ROOT)
        if os.path.isdir(absolute):
            out += [t for t in _tracked() if relative == "." or t.startswith(relative + "/")]
        elif os.path.isfile(absolute):
            out.append(relative)
        else:
            raise SystemExit(f"[no-comments] ファイルがありません: {path}")
    return out


def _is_target(path: str, data: bytes) -> bool:
    return bool(language_of(path, data))


def _staged_or_file(path: str, staged: bool) -> bytes:
    if staged:
        return subprocess.run(["git", "show", f":{path}"], cwd=ROOT, capture_output=True, check=True).stdout
    with open(os.path.join(ROOT, path), "rb") as f:
        return f.read()


def check(paths: list, *, staged: bool = False) -> tuple:
    problems, missing, seen = [], {}, 0
    for path in paths:
        if path.startswith(SKIPPED + ("..",)) or not (staged or os.path.isfile(os.path.join(ROOT, path))):
            continue
        data = _staged_or_file(path, staged)
        if not _is_target(path, data):
            continue
        seen += 1
        try:
            spans = find(path, data)
        except ParserMissing as exc:
            missing[str(exc)] = missing.get(str(exc), 0) + 1
            continue
        except (SyntaxError, tokenize.TokenError, UnicodeDecodeError) as exc:
            problems.append(f"{path}: 構文を読めないので確かめられません ({exc})")
            continue
        for start, end, kind in spans:
            text = " ".join(data[start:end].decode("utf-8", "replace").split())
            line = data.count(10, 0, start) + 1
            problems.append(f"{path}:{line}: {kind}: {text[:80]}")
    return problems, [f"{count} ファイル: {reason}" for reason, count in missing.items()], seen


def run_as_hook(stdin) -> int:
    try:
        path = (json.load(stdin).get("tool_input") or {}).get("file_path") or ""
        relative = os.path.relpath(os.path.realpath(path), os.path.realpath(ROOT)) if path else ".."
        problems, missing, _seen = check([relative])
    except Exception as exc:
        print(f"[no-comments] 確かめられませんでした: {exc}", file=sys.stderr)
        return 0
    if missing and not problems:
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PostToolUse",
            "additionalContext": f"コメントが無いかを確かめられませんでした。未確認 {missing[0]}"}}, ensure_ascii=False))
    if not problems:
        return 0
    print("\n".join(problems[:20]) + f"\n[no-comments] {len(problems)} 件。{ADVICE}", file=sys.stderr)
    return 2


def main() -> int:
    parser = argparse.ArgumentParser(description=HELP, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("paths", nargs="*", help="省くと、リポジトリの全ファイルを見る")
    parser.add_argument("--staged", action="store_true", help="コミットに入る版を見る")
    parser.add_argument("--hook", action="store_true", help="Claude Code の PostToolUse hook として動く")
    args = parser.parse_args()
    if args.hook:
        return run_as_hook(sys.stdin)
    if args.staged:
        names = subprocess.run(["git", "diff", "--cached", "--name-only", "-z", "--diff-filter=ACMR"], cwd=ROOT,
                               capture_output=True, text=True, check=True).stdout
        paths = [n for n in names.split("\0") if n]
    else:
        paths = _expand(args.paths) if args.paths else _tracked()
    problems, missing, seen = check(paths, staged=args.staged)
    if problems:
        print("\n".join(problems))
        print(f"[no-comments] NG: {len(problems)} 件。{ADVICE}", file=sys.stderr)
    for line in missing:
        print(f"[no-comments] 未確認 {line}", file=sys.stderr)
    if not problems and not missing:
        print(f"[no-comments] OK ({seen} ファイルを見ました)" if seen
              else "[no-comments] 対象のファイルがありません。何も確かめていません。")
    return 1 if problems else 2 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
