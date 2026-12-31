from __future__ import annotations

from typing import Optional

import occupation
import work_model
import disclosure


def find_target(data: dict, target_id: str) -> Optional[dict]:
    if not target_id:
        return None
    for collection in occupation.TARGET_DECOMPOSITION:
        found = work_model.find_by_id(data.get(collection, []), target_id)
        if found is not None:
            return found
    return None


def disclose_target(data: dict, target_id: str, project_id: str) -> bool:
    target = find_target(data, target_id)
    if target is None:
        raise ValueError(f"Target not found: {target_id}")
    return disclosure.link_resource_to_project(target, project_id)


def undisclose_target(data: dict, target_id: str, project_id: str) -> bool:
    target = find_target(data, target_id)
    if target is None:
        raise ValueError(f"Target not found: {target_id}")
    return disclosure.unlink_resource_from_project(target, project_id)
