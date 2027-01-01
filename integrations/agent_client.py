#!/usr/bin/env python3
"""AI-agent client for triggering Sculta on-demand cloud 3D generation.

Exposes `generate_3d_model(...)` backed by the authenticated GitHub Actions
workflow_dispatch API. Zero external dependencies (Python stdlib only).

Authentication:
    export GITHUB_TOKEN="github_pat_..."   # needs actions:write + contents:read
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_OWNER = "CarlosPeterDev"
DEFAULT_REPO = "sculta"
DEFAULT_WORKFLOW = "generate-3d-model.yml"
ASSETS_BRANCH = "generated-assets"


def _github_request(
    method: str,
    url: str,
    token: str,
    payload: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "sculta-agent-client/1.0",
    }
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    if data is not None:
        headers["Content-Type"] = "application/json"

    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = resp.read().decode("utf-8")
        return json.loads(body) if body else None


def generate_3d_model(
    prompt: str,
    destination: str,
    script_path: str,
    format: str = "glb",
    quality: str = "high",
    metadata: dict[str, Any] | None = None,
    owner: str = DEFAULT_OWNER,
    repo: str = DEFAULT_REPO,
    workflow: str = DEFAULT_WORKFLOW,
    wait: bool = True,
    timeout_seconds: int = 600,
) -> dict[str, Any]:
    """Trigger the cloud 3D generation workflow and return structured result info."""
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not token:
        raise EnvironmentError(
            "GITHUB_TOKEN environment variable is required to trigger workflow_dispatch."
        )

    dispatch_url = (
        f"https://api.github.com/repos/{owner}/{repo}/actions/workflows/{workflow}/dispatches"
    )
    payload = {
        "ref": "main",
        "inputs": {
            "prompt": prompt,
            "format": format,
            "quality": quality,
            "destination": destination,
            "script_path": script_path,
            "metadata_json": json.dumps(metadata or {}),
        },
    }
    _github_request("POST", dispatch_url, token, payload)

    if not wait:
        return {
            "status": "dispatched",
            "branch": ASSETS_BRANCH,
            "file_path": destination,
            "download_url": f"https://raw.githubusercontent.com/{owner}/{repo}/{ASSETS_BRANCH}/{destination}",
        }

    runs_url = f"https://api.github.com/repos/{owner}/{repo}/actions/workflows/{workflow}/runs?per_page=5"
    deadline = time.time() + timeout_seconds
    target_run = None

    while time.time() < deadline:
        time.sleep(10)
        runs_resp = _github_request("GET", runs_url, token) or {}
        runs = runs_resp.get("workflow_runs", [])
        if runs:
            latest = runs[0]
            if latest.get("status") == "completed":
                target_run = latest
                break

    if target_run is None:
        return {
            "status": "timeout",
            "branch": ASSETS_BRANCH,
            "file_path": destination,
            "warnings": [f"Workflow did not complete within {timeout_seconds}s"],
        }

    conclusion = target_run.get("conclusion")
    asset_dir = str(Path(destination).parent).replace("\\", "/")
    base_raw = f"https://raw.githubusercontent.com/{owner}/{repo}/{ASSETS_BRANCH}/{asset_dir}"
    validation = None
    warnings: list[str] = []

    if conclusion == "success":
        try:
            with urllib.request.urlopen(f"{base_raw}/validation.json", timeout=20) as r:
                validation = json.loads(r.read().decode("utf-8"))
                warnings = validation.get("warnings", [])
        except urllib.error.URLError as exc:
            warnings.append(f"Could not fetch validation.json: {exc}")

    return {
        "status": "success" if conclusion == "success" else f"failed:{conclusion}",
        "model_path": destination,
        "branch": ASSETS_BRANCH,
        "run_url": target_run.get("html_url"),
        "download_url": f"https://raw.githubusercontent.com/{owner}/{repo}/{ASSETS_BRANCH}/{destination}",
        "metadata_url": f"{base_raw}/metadata.json",
        "validation_url": f"{base_raw}/validation.json",
        "validation": validation,
        "warnings": warnings,
    }


if __name__ == "__main__":
    print(
        "Import generate_3d_model from integrations.agent_client with GITHUB_TOKEN set."
    )
