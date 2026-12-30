from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Callable, Optional


class BeaconWriteError(RuntimeError):
    def __init__(self, status_code: int, message: str):
        super().__init__(f"Beacon write failed [{status_code}]: {message}")
        self.status_code = status_code
        self.message = message


HttpPost = Callable[[str, dict, bytes], "tuple[int, str]"]


def _urllib_post(url: str, headers: dict, body: bytes) -> "tuple[int, str]":
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, resp.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")


class BeaconSink:
    def __init__(self, base_url: str, machine_key: str, project_id: str,
                 *, http_post: Optional[HttpPost] = None):
        self._base = base_url.rstrip("/")
        self._key = machine_key
        self._project_id = project_id
        self._http_post = http_post or _urllib_post

    def _post(self, path: str, body: dict) -> dict:
        url = f"{self._base}{path}"
        headers = {
            "Authorization": f"Bearer {self._key}",
            "Content-Type": "application/json",
        }
        status, text = self._http_post(url, headers, json.dumps(body).encode("utf-8"))
        if status < 200 or status >= 300:
            raise BeaconWriteError(status, text)
        return json.loads(text) if text else {}

    def write_run_record(self, op_id: str, *, batch: str, status: str,
                         description: str = "", date: str = "") -> dict:
        body = {"batch": batch, "status": status, "description": description}
        if date:
            body["date"] = date
        return self._post(
            f"/api/projects/{self._project_id}/operations/{op_id}/run-records",
            body,
        )

    def write_incident(self, op_id: str, *, title: str, description: str = "",
                       priority: str = "", opened_at: str = "") -> dict:
        body = {"title": title, "description": description}
        if priority:
            body["priority"] = priority
        if opened_at:
            body["opened_at"] = opened_at
        return self._post(
            f"/api/projects/{self._project_id}/operations/{op_id}/incidents",
            body,
        )
