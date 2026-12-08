"""Read-only inventory and opt-in release checks for the bridge interpreter."""

from __future__ import annotations

import asyncio
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import httpx
from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.version import InvalidVersion, Version

PACKAGES = ("reachy-mini", "fastapi", "uvicorn", "httpx", "sounddevice", "numpy",
            "sherpa-onnx", "onnxruntime", "faster-whisper", "mlx-audio", "openai",
            "pyobjc-framework-AVFoundation", "pyobjc-framework-Vision",
            "pyobjc-framework-Quartz", "pyobjc-framework-libdispatch")
REQUIREMENTS = Path(__file__).resolve().parents[1] / "requirements.txt"


def compatibility() -> dict[str, SpecifierSet]:
    constraints = {}
    for line in REQUIREMENTS.read_text(encoding="utf-8").splitlines():
        if line := line.split("#", 1)[0].strip():
            req = Requirement(line)
            if req.marker is None or req.marker.evaluate():
                constraints[req.name.lower()] = req.specifier
    return constraints


def installed(name: str) -> str | None:
    try:
        return version(name)
    except PackageNotFoundError:
        return None


def stable_release(document: dict, python: str) -> Version | None:
    candidates = []
    releases = document.get("releases")
    if not isinstance(releases, dict):
        return None
    for name, files in releases.items():
        try:
            release = Version(name)
            if release.is_prerelease or release.is_devrelease:
                continue
            if any(not item.get("yanked") and SpecifierSet(item.get("requires_python") or "").contains(python)
                   for item in files):
                candidates.append(release)
        except (ValueError, TypeError, AttributeError):
            continue
    return max(candidates, default=None)


async def _latest(client: httpx.AsyncClient, name: str, python: str) -> Version | None:
    try:
        response = await client.get(f"https://pypi.org/pypi/{name}/json")
        response.raise_for_status()
        data = response.json()
        return stable_release(data, python) if isinstance(data, dict) else None
    except (httpx.HTTPError, ValueError):
        return None


async def report(runtime, *, check: bool = False) -> dict:
    python = ".".join(map(str, sys.version_info[:3]))
    constraints = compatibility()
    local = {name: installed(name) for name in PACKAGES}
    latest: dict[str, Version | None] = {}
    mode = "local"
    if check:
        if runtime.offline or runtime.fake:
            mode = "offline" if runtime.offline else "demo"
        else:
            mode = "checked"
            names = [name for name in PACKAGES if local[name] is not None]
            async with httpx.AsyncClient(timeout=4, follow_redirects=False, trust_env=False) as client:
                try:
                    found = await asyncio.wait_for(asyncio.gather(*(_latest(client, name, python) for name in names)), 7)
                    latest = dict(zip(names, found))
                except TimeoutError:
                    pass
    status = None if runtime.fake else await asyncio.to_thread(runtime.daemon.status)
    daemon = status.get("version") if isinstance(status, dict) else None
    return {"python": python, "daemon": daemon if isinstance(daemon, str) else None,
            "firmware": "not_exposed", "mode": mode,
            "packages": [_row(name, local[name], latest.get(name), constraints.get(name.lower()), mode)
                         for name in PACKAGES]}


def _row(name: str, current: str | None, latest: Version | None,
         constraint: SpecifierSet | None, mode: str) -> dict:
    status = "not_installed" if current is None else "not_checked"
    if current is not None and mode == "checked":
        status = "unknown"
        if latest is not None:
            try:
                if Version(current) >= latest:
                    status = "current"
                elif constraint is not None and latest not in constraint:
                    status = "blocked"
                else:
                    # A range match is not proof that the entire stack has been validated together.
                    status = "unverified"
            except InvalidVersion:
                pass
    return {"name": name, "installed": current, "latest": str(latest) if latest is not None else None,
            "constraint": str(constraint) if constraint else None, "status": status}
