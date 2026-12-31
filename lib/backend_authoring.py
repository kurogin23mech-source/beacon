from __future__ import annotations

import principal
import report_primitive


def apply_report_as_backend(project_data: dict, report: dict, *, rules: dict,
                            seen: dict, service_identity: dict,
                            work_unit_scope, originating_scope,
                            target_project_id: str) -> dict:
    effective = principal.backend_work_unit_effective_scope(
        service_identity, work_unit_scope, originating_scope)
    return report_primitive.apply_report(
        project_data, report, rules=rules, seen=seen,
        authorizing_scope=effective, target_project_id=target_project_id)
