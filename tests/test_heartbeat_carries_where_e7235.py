import json
import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
BUS = ROOT / "channel" / "bus.mjs"
HEARTBEAT = ROOT / "channel" / "bus-heartbeat.mjs"

_node = shutil.which("node")
needs_node = pytest.mark.skipif(_node is None, reason="node が無い環境")


def _run_node(script: str) -> str:
    out = subprocess.run([_node, "--input-type=module", "-e", script],
                         cwd=str(ROOT), capture_output=True, text=True,
                         timeout=60)
    assert out.returncode == 0, f"node 失敗: {out.stderr}"
    return out.stdout.strip()


@needs_node
def test_heartbeat_body_carries_cwd_and_git():
    got = json.loads(_run_node(
        "import {buildHeartbeatBody} from './channel/bus-heartbeat.mjs';"
        "const b = buildHeartbeatBody({nowIso:'t', pollIntervalMs:5000,"
        " where:{cwd:'/w', git:{branch:'ms-9', head_short:'abc1234',"
        " head_subject:'件名'}}});"
        "console.log(JSON.stringify(b));"))
    assert got["cwd"] == "/w"
    assert got["git"]["branch"] == "ms-9"
    assert got["git"]["head_short"] == "abc1234"
    assert got["git"]["head_subject"] == "件名"


@needs_node
def test_heartbeat_body_omits_where_when_absent():
    for where in ("undefined", "{}", "{git:{}}"):
        got = json.loads(_run_node(
            "import {buildHeartbeatBody} from './channel/bus-heartbeat.mjs';"
            f"const b = buildHeartbeatBody({{nowIso:'t', pollIntervalMs:5000, where:{where}}});"
            "console.log(JSON.stringify(b));"))
        assert "cwd" not in got, f"where={where} で cwd を送っている: {got}"
        assert "git" not in got, f"where={where} で git を送っている: {got}"


def test_heartbeat_call_site_passes_where():
    src = BUS.read_text(encoding="utf-8")
    i = src.index("buildHeartbeatBody({")
    call = src[i:src.index("})", i)]
    assert "where:" in call, (
        "心拍の組み立てに where が渡されていない。cold-start の 1 回刻みに"
        "戻ると、運用室の対象と作業内容が古い値のまま出る (e-7235)")
    assert "collectLayer1Where()" in call, (
        "where が毎回の収集ではなく固定値から来ている。収集し直さないと"
        "ブランチ切り替えが反映されない")


@needs_node
def test_where_collection_output_shape():
    got = json.loads(_run_node(
        "import {execFileSync} from 'node:child_process';"
        "const se=(c,a)=>{try{return execFileSync(c,a,{encoding:'utf8',"
        "stdio:['ignore','pipe','ignore']}).trim()}catch(e){return ''}};"
        "const head=se('git',['log','-1','--pretty=%h%n%s']);"
        "const nl=head.indexOf('\\n');"
        "console.log(JSON.stringify({"
        " short: nl>=0?head.slice(0,nl):head,"
        " subject: nl>=0?head.slice(nl+1):''}));"))
    assert got["short"], "短縮 hash が空"
    assert "\n" not in got["short"], f"短縮 hash に改行が混ざっている: {got['short']!r}"
    assert got["subject"], "件名が空"
    assert got["short"] not in got["subject"], (
        f"件名に hash が混ざっている: {got['subject']!r}")


def test_layer1_refresh_is_marked_where_it_is_collected():
    src = BUS.read_text(encoding="utf-8")
    i = src.index("function collectLayer1Where()")
    doc = src[max(0, i - 800):i]
    assert "e-7235: refresh-every-heartbeat" in doc, (
        "収集している場所に『毎 heartbeat 刻み直す』印が無い。"
        "次に触る人が 1 回刻みに戻す。印は `// e-7235: refresh-every-heartbeat`")


