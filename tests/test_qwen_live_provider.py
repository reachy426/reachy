import pytest

from app import catalog
from app.live_settings import LIVE_DEFAULTS, LiveConfigurationError, live_options


@pytest.fixture
def platform_env(monkeypatch):
    for key in LIVE_DEFAULTS:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("DASHSCOPE_API_KEY", "fake-test-key")
    monkeypatch.setattr(catalog, "read_env", dict)
    return monkeypatch


def test_platform_needs_only_a_key(platform_env):
    assert live_options().host == "maas.qianwenaiapi.com"
    rows = {row["env"]: row for row in catalog.settings_catalog()["items"]}
    assert rows["QWEN_LIVE_PROVIDER"]["value"] == "qwen_platform"
    platform_env.setenv("QWEN_LIVE_PROVIDER", "qwen_platform")
    platform_env.setenv("QWEN_LIVE_WORKSPACE_ID", "old-space")
    platform_env.setenv("QWEN_LIVE_REGION", "invalid-region")
    assert live_options().host == "maas.qianwenaiapi.com"


def test_legacy_workspace_and_explicit_bailian_use_bailian(platform_env):
    platform_env.setenv("QWEN_LIVE_WORKSPACE_ID", "old-space")
    assert live_options().host == "old-space.cn-beijing.maas.aliyuncs.com"
    rows = {row["env"]: row for row in catalog.settings_catalog()["items"]}
    assert rows["QWEN_LIVE_PROVIDER"]["value"] == "bailian"
    platform_env.setenv("QWEN_LIVE_PROVIDER", "bailian")
    platform_env.delenv("QWEN_LIVE_WORKSPACE_ID")
    with pytest.raises(LiveConfigurationError, match="工作空间"):
        live_options()


def test_unknown_provider_is_rejected(platform_env):
    platform_env.setenv("QWEN_LIVE_PROVIDER", "external.example")
    with pytest.raises(LiveConfigurationError, match="QWEN_LIVE_PROVIDER"):
        live_options()
    with pytest.raises(catalog.CatalogError):
        catalog.validate({"QWEN_LIVE_PROVIDER": "external.example"})
