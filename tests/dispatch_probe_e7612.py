"""2 つの入口 (bin/beacon の bash と beacon_cli の Python) が commands.py に渡す環境変数を採る。"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def by_python(monkeypatch, argv, names):
    sys.path.insert(0, str(ROOT))
    from beacon_cli import dispatch
    seen = {}
    monkeypatch.setattr(dispatch, "_run_commands_py", lambda root, sub, env=None, **k: seen.update(env) or 0)
    monkeypatch.setattr(dispatch, "_ensure_project", lambda *a, **k: None)
    dispatch.dispatch(ROOT, argv)
    return {n: seen.get(n, "") for n in names}


def by_bash(tmp_path, words, names):
    fake = tmp_path / "commands.py"
    fake.write_text("import json, os\nprint(json.dumps(dict(os.environ)))\n", encoding="utf-8")
    script = (f'source <(sed -n "/^_need_flag_value()/,/^}}/p" "{ROOT}/bin/beacon"); ensure_project() {{ :; }}; '
              f'source "{ROOT}/bin/lib/cmd_pr.sh"; COMMANDS_PY="{fake}"; cmd_pr "$@"')
    out = subprocess.run(["bash", "-c", script, "beacon", *words], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    env = json.loads(out.stdout)
    return {n: env.get(n, "") for n in names}
