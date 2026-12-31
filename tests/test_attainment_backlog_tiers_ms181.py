import os
import shutil
import subprocess
import sys

import pytest

import core
import transition_approval as ta

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _task(priority, status="todo", tid="e-1"):
    return {"id": tid, "type": "task", "status": status,
            "meta": {"priority": priority}}


@pytest.mark.parametrize("priority", ["highest", "high", "untriaged", ""])
def test_an_unjudged_or_important_tier_is_counted(priority):
    assert ta.is_backlog_gated(_task(priority)) is True, (
        f"priority={priority!r} の未着手タスクが数えられていません")


@pytest.mark.parametrize("priority", ["medium", "low", "lowest"])
def test_a_tier_judged_lower_is_residue_not_a_blocker(priority):
    assert ta.is_backlog_gated(_task(priority)) is False, (
        f"priority={priority!r} まで数えると、残余を消化するまで閉じられなくなります")


@pytest.mark.parametrize("status", ["done", "in_progress", "cancelled"])
def test_only_unstarted_work_is_counted(status):
    assert ta.is_backlog_gated(_task("untriaged", status=status)) is False


def test_every_known_tier_is_on_exactly_one_side():
    gated = set(ta.BACKLOG_GATED_PRIORITIES)
    ungated = set(ta.BACKLOG_UNGATED_PRIORITIES)
    assert not (gated & ungated), f"両方に載っている区分: {gated & ungated}"

    vocabulary = set(core.VALID_PRIORITIES) | {core.UNTRIAGED_PRIORITY}
    unplaced = vocabulary - gated - ungated
    assert not unplaced, (
        f"どちらの宣言にも無い区分: {unplaced} — 黙って数えない側に落ちます")


def test_the_refusal_says_what_it_counted_and_what_it_did_not():
    import cmd_target
    msg = cmd_target._backlog_undisposed_message(
        "e-9", "ms-181", [_task("untriaged", tid="e-7124")])
    for tier in ta.BACKLOG_GATED_PRIORITIES:
        assert tier in msg, f"数える区分 {tier} が文面に出ていません"
    for tier in ta.BACKLOG_UNGATED_PRIORITIES:
        assert tier in msg, f"数えない区分 {tier} が文面に出ていません"
    assert "untriaged" in msg and "判断していない" in msg, msg


def _project_with_approval(priorities):
    tasks = [_task(p, tid=f"e-{i + 1}") for i, p in enumerate(priorities)]
    data = {
        "name": "t", "profession": "dev",
        "milestones": [{
            "id": "ms-1", "title": "m", "status": "in_progress",
            "progress": 50, "entries": list(tasks),
        }],
    }
    eid = core.target_transition_approval_add(
        data, "ms-1", old_state="in_progress", new_state="done",
        intent="probe", actor="tester")
    return data, eid


def test_a_disposition_can_be_recorded_for_an_ungated_task():
    data, eid = _project_with_approval(["medium"])
    core.target_transition_approval_attach_disposition(
        data, eid, task_id="e-1", verdict="superseded",
        reason="要件変更で不要", source="independent-judge:probe", actor="tester")
    recorded = ta.disposition_map(core.find_entry(data, eid)[2])
    assert "e-1" in recorded
    assert recorded["e-1"]["verdict"] == "superseded"


def test_recording_an_ungated_disposition_does_not_make_it_block():
    data, _eid = _project_with_approval(["medium"])
    target = data["milestones"][0]
    assert core.unstarted_priority_tasks(target) == []


def test_a_stray_task_id_is_still_refused():
    data, eid = _project_with_approval(["high"])
    with pytest.raises(ValueError) as exc:
        core.target_transition_approval_attach_disposition(
            data, eid, task_id="e-nope", verdict="done", reason="",
            source="probe", actor="tester")
    assert "is not a task of" in str(exc.value)


def _copy_tree_snapshot(dest):
    for sub in ("lib", "tests"):
        try:
            shutil.copytree(os.path.join(REPO, sub), dest / sub,
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        except shutil.Error as e:
            missing = [a for a in e.args[0]
                       if "No such file or directory" not in str(a[2])]
            if missing:
                raise


def test_narrowing_the_gate_back_to_highest_high_goes_red(tmp_path):
    tree = tmp_path / "tree"
    _copy_tree_snapshot(tree)

    target = tree / "lib" / "transition_approval.py"
    src = target.read_text(encoding="utf-8")
    anchor = 'BACKLOG_GATED_PRIORITIES = ("highest", "high", "untriaged")'
    assert src.count(anchor) == 1, (
        "宣言が動きました — この反転を消さずに追従させてください "
        "(消すと受入条件 4 が測られなくなります)")
    target.write_text(
        src.replace(anchor, 'BACKLOG_GATED_PRIORITIES = ("highest", "high")', 1),
        encoding="utf-8")

    proc = subprocess.run(
        [sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:randomly",
         "-p", "no:cacheprovider",
         "tests/test_attainment_backlog_tiers_ms181.py",
         "-k", "unjudged_or_important or exactly_one_side"],
        cwd=str(tree), capture_output=True, text=True, timeout=300,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1",
             "PYTHONPYCACHEPREFIX": str(tmp_path / "pyc")})
    assert proc.returncode != 0, (
        "関門を highest/high に戻しても試験が緑のままです = 数える区分を"
        "測れていません:\n" + proc.stdout[-2000:])


def test_widening_the_gate_to_everything_also_goes_red(tmp_path):
    tree = tmp_path / "tree"
    _copy_tree_snapshot(tree)

    target = tree / "lib" / "transition_approval.py"
    src = target.read_text(encoding="utf-8")
    anchor = 'BACKLOG_GATED_PRIORITIES = ("highest", "high", "untriaged")'
    target.write_text(
        src.replace(
            anchor,
            'BACKLOG_GATED_PRIORITIES = ("highest", "high", "untriaged", '
            '"medium", "low", "lowest")', 1),
        encoding="utf-8")

    proc = subprocess.run(
        [sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:randomly",
         "-p", "no:cacheprovider",
         "tests/test_attainment_backlog_tiers_ms181.py",
         "-k", "residue_not_a_blocker or exactly_one_side"],
        cwd=str(tree), capture_output=True, text=True, timeout=300,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1",
             "PYTHONPYCACHEPREFIX": str(tmp_path / "pyc2")})
    assert proc.returncode != 0, (
        "medium まで数える形にしても試験が緑のままです:\n" + proc.stdout[-2000:])
