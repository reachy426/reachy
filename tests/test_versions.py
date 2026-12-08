import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from packaging.specifiers import SpecifierSet
from packaging.version import Version

from app import versions


def test_latest_ignores_yanked_prerelease_and_wrong_python():
    releases = {"1.2": [{"requires_python": ">=3.12"}], "2": [{"yanked": True}],
                "3": [{"requires_python": ">=3.13"}], "4rc1": [{}], "5.dev1": [{}], "6": []}
    assert versions.stable_release({"releases": releases}, "3.12.4") == Version("1.2")
    assert versions.stable_release({}, "3.12.4") is None


def test_matching_project_range_is_not_an_upgrade_recommendation():
    row = versions._row
    bounds = SpecifierSet(">=1,<2")
    assert row("demo", "1.1", Version("2"), bounds, "checked")["status"] == "blocked"
    assert row("demo", "1.1", Version("1.2"), bounds, "checked")["status"] == "unverified"
    assert row("demo", "1.2", Version("1.1"), bounds, "checked")["status"] == "current"
    assert row("demo", "local-build", Version("1.2"), bounds, "checked")["status"] == "unknown"


def test_inventory_is_local_until_explicit_online_check(monkeypatch):
    latest = AsyncMock(return_value=Version("99"))
    monkeypatch.setattr(versions, "_latest", latest)
    monkeypatch.setattr(versions, "installed", lambda _: "1.2")
    runtime = SimpleNamespace(fake=False, offline=False,
                              daemon=SimpleNamespace(status=lambda: {"version": "7.8"}))
    info = asyncio.run(versions.report(runtime))
    assert info["firmware"] == "not_exposed" and info["daemon"] == "7.8"
    latest.assert_not_called()
    runtime.offline = True
    assert asyncio.run(versions.report(runtime, check=True))["mode"] == "offline"
    latest.assert_not_called()
    runtime.offline = False
    assert asyncio.run(versions.report(runtime, check=True))["mode"] == "checked"
    assert latest.await_count == len(versions.PACKAGES)
