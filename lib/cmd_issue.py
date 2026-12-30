#!/usr/bin/env python3
import json
import os
import sys

import core
import gh_port
from commands_shared import load_project, save_project

def cmd_issue_import():
    number_str = os.environ.get("BEACON_ISSUE_NUMBER", "")
    ms_id = os.environ.get("BEACON_MS_ID", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    if not number_str:
        print("Error: issue number required. Usage: beacon issue import <number>", file=sys.stderr)
        sys.exit(1)
    try:
        number = int(number_str)
    except ValueError:
        print(f"Error: invalid issue number: {number_str}", file=sys.stderr)
        sys.exit(1)

    try:
        issue = gh_port.issue_view(number)
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    data = load_project()
    imported = core._find_imported_issue_numbers(data)
    if number in imported:
        print(f"Already imported: Issue #{number}")
        sys.exit(0)

    if issue.get("state") == "CLOSED":
        print(f"Warning: Issue #{number} is already closed on GitHub")

    eid = core.issue_import(
        data, ms_id=ms_id, number=number,
        url=issue.get("url", ""),
        title=issue.get("title", ""),
        body=issue.get("body", ""),
    )
    save_project(data)

    if json_mode:
        print(json.dumps({"entry_id": eid, "issue_number": number,
                          "title": issue.get("title", "")}, ensure_ascii=False))
    else:
        print(f"Imported Issue #{number} → [{eid}]: {issue.get('title', '')}")


def cmd_issue_list():
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    try:
        issues = gh_port.issue_list("open")
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    data = load_project()
    imported = core._find_imported_issue_numbers(data)
    unimported = [i for i in issues if i["number"] not in imported]

    if json_mode:
        print(json.dumps(unimported, ensure_ascii=False))
    else:
        if not unimported:
            print("All open GitHub Issues are already imported.")
        else:
            print(f"Unimported open Issues ({len(unimported)}):")
            for issue in unimported:
                print(f"  #{issue['number']}: {issue['title']}")


def cmd_issue_sync():
    ms_id = os.environ.get("BEACON_MS_ID", "")
    json_mode = os.environ.get("BEACON_JSON", "") == "1"

    try:
        issues = gh_port.issue_list("open")
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)

    data = load_project()
    imported = core._find_imported_issue_numbers(data)

    added = []
    for issue in issues:
        number = issue["number"]
        if number in imported:
            continue
        eid = core.issue_import(
            data, ms_id=ms_id, number=number,
            url=issue.get("url", ""),
            title=issue.get("title", ""),
            body=issue.get("body", ""),
        )
        added.append({"entry_id": eid, "issue_number": number, "title": issue.get("title", "")})

    if added:
        save_project(data)

    if json_mode:
        print(json.dumps({"imported": added, "already_imported": len(imported)}, ensure_ascii=False))
    else:
        if not added:
            print("No new issues to import.")
        else:
            print(f"Imported {len(added)} issue(s):")
            for item in added:
                print(f"  #{item['issue_number']} → [{item['entry_id']}]: {item['title']}")
