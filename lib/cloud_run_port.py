#!/usr/bin/env python3
from __future__ import annotations

import subprocess
from typing import Protocol


class CloudRunAdapter(Protocol):
    def update_traffic_argv(self, service: str, revision: str, region: str) -> list: ...

    def execute(self, argv: list) -> subprocess.CompletedProcess: ...


class GcloudCloudRunAdapter:
    def update_traffic_argv(self, service: str, revision: str, region: str) -> list:
        return [
            "gcloud", "run", "services", "update-traffic", service,
            f"--to-revisions={revision}=100",
            f"--region={region}",
        ]

    def execute(self, argv: list) -> subprocess.CompletedProcess:
        return subprocess.run(argv)


_adapter: CloudRunAdapter = GcloudCloudRunAdapter()


def set_adapter(adapter: CloudRunAdapter) -> None:
    global _adapter
    _adapter = adapter


def get_adapter() -> CloudRunAdapter:
    return _adapter


def update_traffic_argv(service: str, revision: str, region: str) -> list:
    return _adapter.update_traffic_argv(service, revision, region)


def execute(argv: list) -> subprocess.CompletedProcess:
    return _adapter.execute(argv)
