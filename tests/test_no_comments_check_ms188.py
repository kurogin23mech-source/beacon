import importlib.util
import io
import json
import os
import subprocess
import sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location(
    "check_no_comments", os.path.join(REPO, "scripts", "check-no-comments.py"))
checker = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(checker)


def _found(path, text):
    data = text.encode("utf-8")
    try:
        return [data[a:b].decode("utf-8") for a, b, _kind in checker.find(path, data)]
    except checker.ParserMissing as exc:
        pytest.skip(str(exc))


@pytest.mark.parametrize("path,text,expected", [
    ("a.py", 'def f():\n    """doc"""\n    return 1  # why\n', ['"""doc"""', "# why"]),
    ("a.py", 'class 甲:\n    "日本語"\n    x = 1\n', ['"日本語"']),
    ("a.sh", "echo hi # say\n", ["# say"]),
    ("a.mjs", "const a = 1; /* one */ // two\n", ["/* one */", "// two"]),
    ("a.go", "package a\n\n// Doc\nfunc F() {}\n", ["// Doc"]),
    ("a.rs", "/// doc\nfn f() {}\n", ["/// doc\n"]),
    ("a.html", "<!-- m --><style>/* c */</style><script>let a; // j\n</script>", ["<!-- m -->", "/* c */", "// j"]),
])
def test_comments_and_docstrings_are_found(path, text, expected):
    assert _found(path, text) == expected


@pytest.mark.parametrize("path,text", [
    ("a.py", '#!/usr/bin/env python3\nx = "# not a comment"\ny = """also\n# not"""\n'),
    ("a.sh", '#!/bin/bash\necho "# no" ${#a} ${a#b}\ncat <<X\n# heredoc\nX\n'),
    ("a.js", 'const u = "https://x"; const r = /\\/\\/x/; const t = `// ${u}`;\n'),
    ("a.go", '//go:embed x\npackage a\n\nvar u = "https://x"\n'),
    ("a.html", '<script>const u = "<!-- no --> // no";</script>'),
    ("a.md", "<!-- fine -->"),
    ("a.yml", "# fine"),
])
def test_strings_directives_and_config_are_left_alone(path, text):
    assert _found(path, text) == []


@pytest.mark.parametrize("path,text", [
    ("a.py", "x = 1\n#! this is a hack\n"),
    ("a.py", "x = 1  # see encoding: utf-8 quirk\n"),
    ("a.py", 'LIMIT = 1\n"why the limit is one"\n'),
    ("a.py", 'def f():\n    x = 1\n    f"why {x}"\n'),
    ("a.sh", "echo hi\n#! why\n"),
    ("a.sh", "# requires-fn: this explains, in words.\n"),
    ("a.js", "// @BUILD:SHARED-START because\n"),
    ("a.go", "package a\n\n//go:nolint because\n"),
])
def test_borrowing_the_shape_of_an_exception_does_not_pass(path, text):
    assert len(_found(path, text)) == 1


def test_a_lint_suppression_is_not_an_exception():
    assert _found("a.py", "import os  # noqa: F401\n") == ["# noqa: F401"]


def test_the_edit_hook_sends_a_new_comment_back(monkeypatch, tmp_path, capsys):
    (tmp_path / "a.py").write_text("x = 1  # why\n")
    (tmp_path / "b.py").write_text("x = 1\n")
    monkeypatch.setattr(checker, "ROOT", str(tmp_path))

    def edit(name):
        return checker.run_as_hook(io.StringIO(json.dumps({"tool_input": {"file_path": str(tmp_path / name)}})))

    assert edit("a.py") == 2
    message = capsys.readouterr().err
    assert "a.py:1" in message and "beacon decision record --file" in message
    assert edit("b.py") == 0 and edit("../outside.py") == 0
    assert checker.run_as_hook(io.StringIO("broken")) == 0


def test_an_unreadable_file_is_a_failure_not_a_pass(monkeypatch, tmp_path):
    (tmp_path / "a.py").write_text("def (:\n")
    monkeypatch.setattr(checker, "ROOT", str(tmp_path))
    problems, _missing, seen = checker.check(["a.py"])
    assert len(problems) == 1 and seen == 1


def test_a_missing_parser_is_reported_not_passed(monkeypatch, tmp_path, capsys):
    (tmp_path / "a.sh").write_text("echo hi\n")
    monkeypatch.setattr(checker, "ROOT", str(tmp_path))

    def absent(language):
        raise checker.ParserMissing(language)

    monkeypatch.setattr(checker, "_parser", absent)
    problems, missing, _seen = checker.check(["a.sh"])
    assert problems == [] and len(missing) == 1
    payload = json.dumps({"tool_input": {"file_path": str(tmp_path / "a.sh")}})
    assert checker.run_as_hook(io.StringIO(payload)) == 0
    assert "未確認" in json.loads(capsys.readouterr().out)["hookSpecificOutput"]["additionalContext"]


def _run(*args):
    script = os.path.join(REPO, "scripts", "check-no-comments.py")
    return subprocess.run([sys.executable, script, *args], cwd=REPO, capture_output=True, text=True)


def test_a_folder_is_expanded_and_a_wrong_path_is_refused():
    folder = _run("lib")
    assert folder.returncode == 0 and "OK (" in folder.stdout
    assert _run("no-such-file.py").returncode != 0


def test_looking_at_nothing_is_not_called_ok():
    assert "OK" not in _run("README.md").stdout


def test_no_script_prints_its_own_comments_as_help():
    listed = subprocess.run(["git", "grep", "-lE", r"(sed|awk|grep|head) .*\"\$0\"", "--", "*.sh", "bin"],
                            cwd=REPO, capture_output=True, text=True)
    assert listed.stdout.split() == []
