#!/usr/bin/env python3
import json
import os
import sys
from typing import Optional

import core
import occupation
from commands_shared import (
    load_project,
    get_project_file,
    _is_cloud_mode,
    _get_api_client,
    _get_retro_day,
    _last_reviewed_week,
    _most_recent_retro_day_on_or_before,
    _load_local_documents,
    _resolve_content_input,
)


def cmd_retro_prepare():
    since = os.environ.get("BEACON_SINCE", "")
    until = os.environ.get("BEACON_UNTIL", "")
    catch_up_mode = os.environ.get("BEACON_RETRO_CATCH_UP", "") == "1"
    data = load_project()

    weekly_milestones = []
    for kind in occupation.deliverable_bearing_classes(data):
        for ms in occupation.target_records(data, kind):
            ms_entries = core.collect_retro_entries(
                ms.get("entries", []), since, until)
            if ms_entries:
                weekly_milestones.append({
                    "id": ms["id"],
                    "target_class": kind,
                    "title": ms.get("title", ""),
                    "status": ms.get("status", ""),
                    "progress": ms.get("progress", 0),
                    "entries": ms_entries,
                })

    weekly_deploys = []
    for dep in data.get("deployments", []):
        dep_date = (dep.get("date") or "")[:10]
        if (not since or dep_date >= since) and (not until or dep_date <= until):
            weekly_deploys.append({
                "id": dep["id"],
                "type": dep.get("type", ""),
                "date": dep.get("date", "")[:10],
                "milestones": dep.get("milestones", []),
                "target_ids": dep.get("target_ids", []),
                "newly_completed_ms": dep.get("newly_completed_ms", []),
                "description": dep.get("description", ""),
            })

    source_breakdown: dict[str, int] = {}
    try:
        import retro_query as _rq
        documents = _load_local_documents()
        rq_result = _rq.retro_query(
            data,
            documents,
            from_date=since,
            to_date=until,
            limit=10_000,
        )
        source_breakdown = (rq_result.get("facets") or {}).get("source") or {}
    except Exception:
        pass

    output: dict = {
        "project": data.get("name", ""),
        "period": {"since": since, "until": until},
        "summary": data.get("summary", ""),
        "milestones": weekly_milestones,
        "deploys": weekly_deploys,
        "source_breakdown": source_breakdown,
    }

    if catch_up_mode:
        catch_up_block = _retro_catch_up_block()
        if catch_up_block:
            output["catch_up"] = catch_up_block

    print(json.dumps(output, ensure_ascii=False))


def _retro_catch_up_block() -> Optional[dict]:
    project_dir = os.path.dirname(get_project_file())
    trigger_path = os.path.join(project_dir, "triggers", "retro.json")
    if not os.path.exists(trigger_path):
        return None
    try:
        with open(trigger_path, "r", encoding="utf-8") as f:
            trig = json.load(f)
    except (OSError, json.JSONDecodeError):
        return None
    overdue = trig.get("overdue_slots") or []
    if not isinstance(overdue, list) or len(overdue) < 2:
        return None
    import datetime as _dt
    since_first = ""
    try:
        first_slot = overdue[0]
        year_str, wk_str = first_slot.split("-W")
        year = int(year_str); wk = int(wk_str)
        jan4 = _dt.date(year, 1, 4)
        week1_mon = jan4 - _dt.timedelta(days=jan4.weekday())
        first_mon = week1_mon + _dt.timedelta(weeks=wk - 1)
        since_first = first_mon.strftime("%Y-%m-%d")
    except (ValueError, IndexError):
        pass
    return {
        "overdue_slots": overdue,
        "count": len(overdue),
        "since_first_overdue": since_first,
    }


def cmd_retro_default_since():
    import datetime
    try:
        today = datetime.date.today()
        reviewed = _last_reviewed_week()
        if reviewed:
            try:
                year_str, wk_str = reviewed.split("-W")
                year = int(year_str); wk = int(wk_str)
                jan4 = datetime.date(year, 1, 4)
                week1_mon = jan4 - datetime.timedelta(days=jan4.weekday())
                last_reviewed_mon = week1_mon + datetime.timedelta(weeks=wk - 1)
                next_mon = last_reviewed_mon + datetime.timedelta(days=7)
                if next_mon <= today:
                    print(next_mon.strftime("%Y-%m-%d"))
                    return
            except (ValueError, IndexError):
                pass

        retro_day = _get_retro_day()
        anchor = _most_recent_retro_day_on_or_before(today, retro_day)
        since = anchor - datetime.timedelta(days=6)
        if since > today:
            since = today
        print(since.strftime("%Y-%m-%d"))
    except Exception:
        pass


def cmd_retro_save():
    week = os.environ.get("BEACON_RETRO_WEEK", "")
    content = os.environ.get("BEACON_CONTENT", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    if not week:
        print("Error: --week required (e.g. 2026-W23)")
        sys.exit(1)

    import re
    if not re.match(r"^\d{4}-W\d{2}$", week):
        print(f"Error: week must be in YYYY-WNN format (got {week!r})")
        sys.exit(1)

    content = _resolve_content_input(content)

    if not content:
        print("Error: content required (pass via BEACON_CONTENT or stdin)")
        sys.exit(1)

    if _is_cloud_mode():
        client, config = _get_api_client()
        try:
            client.save_retro(config["project_id"], week, content)
        except RuntimeError as e:
            print(f"Error: {e}")
            sys.exit(1)
        location = f"cloud:projects/{config['project_id']}/retros/{week}"
    else:
        project_dir = os.path.dirname(get_project_file())
        retro_dir = os.path.join(project_dir, "retro")
        os.makedirs(retro_dir, exist_ok=True)
        fpath = os.path.join(retro_dir, f"{week}.md")
        with open(fpath, "w", encoding="utf-8") as f:
            f.write(content)
        location = fpath

    if json_mode:
        print(json.dumps({"week": week, "location": location}, ensure_ascii=False))
    else:
        print(f"Saved retro: {week} -> {location}")


def cmd_retro_done():
    import datetime
    today = datetime.date.today()
    year, week, _ = today.isocalendar()
    current_week = f"{year}-W{week:02d}"

    project_dir = os.path.dirname(get_project_file())
    retro_dir = os.path.join(project_dir, "retro")
    os.makedirs(retro_dir, exist_ok=True)
    reviewed_path = os.path.join(retro_dir, ".reviewed")
    with open(reviewed_path, "w", encoding="utf-8") as f:
        f.write(current_week + "\n")

    triggers_dir = os.path.join(project_dir, "triggers")
    retro_trigger = os.path.join(triggers_dir, "retro.json")
    if os.path.exists(retro_trigger):
        os.remove(retro_trigger)

    print(f"Retro reviewed: {current_week}")
