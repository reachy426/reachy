"""Settings round trips, bounded history recovery, and local action cache freshness."""

import json
import os
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from huggingface_hub import constants

from app import catalog, settings_store
from brain import dialogue_log
from config import _load_dotenv


@pytest.mark.parametrize("value", [
    "", " \t text \t ", "'apostrophes'", '"double quotes"',
    "  小瑞 \"quoted\" 'text' # comment = value ", r'C:\models\qwen\"quote"\end' + "\\",
    "value\u2028middle", "${LITERAL} `literal`",
])
def test_settings_store_and_startup_share_exact_values(monkeypatch, tmp_path, value):
    path = tmp_path / ".env"
    key = "AUDIT_EXACT_VALUE"
    monkeypatch.delenv(key, raising=False)
    settings_store.patch({key: value}, path)
    assert settings_store.read_env(path)[key] == value
    assert settings_store.patch({key: value}, path) == []
    _load_dotenv(path)
    assert os.environ[key] == value
    del os.environ[key]
    settings_store.patch({key: None}, path)
    assert key not in settings_store.read_env(path)


def test_live_setting_and_restart_preserve_exact_text_without_loading_file_secrets(monkeypatch, tmp_path):
    path = tmp_path / ".env"
    key = "STT_INITIAL_PROMPT"
    comment = b"# preserve inline comment \xe5\xb0\x8f\xe7\x91\x9e"
    prefix = b"# top\r\nunknown line with no equals\r\n"
    suffix = b"AUDIT_API_KEY=synthetic-file-credential\r\nAUDIT_OVERRIDE=file\r\n"
    path.write_bytes(prefix + b"STT_INITIAL_PROMPT='old # text'" + comment + b"\r\n" + suffix)
    monkeypatch.setenv(key, "existing")
    monkeypatch.setenv("AUDIT_OVERRIDE", "")
    monkeypatch.delenv("AUDIT_API_KEY", raising=False)
    monkeypatch.setattr(settings_store, "ENV_PATH", path)
    assert settings_store.read_env(path)[key] == "old # text"
    value = '  "小瑞" \\ path # tag=1  '

    catalog.apply_values({key: value}, store=settings_store.patch)
    assert os.environ[key] == value
    rows = {row["env"]: row for row in catalog.settings_catalog()["items"]}
    assert rows[key]["value"] == rows[key]["file_value"] == value
    written = path.read_bytes()
    assert written.startswith(prefix) and written.endswith(suffix)
    assert comment + b"\r\n" in written
    monkeypatch.delenv(key)
    _load_dotenv(path)
    assert os.environ[key] == value
    assert os.environ["AUDIT_OVERRIDE"] == ""
    assert "AUDIT_API_KEY" not in os.environ


def test_history_reads_only_needed_tail_and_recovers_complete_pairs(monkeypatch, tmp_path):
    def record(turn, reply, status="complete"):
        return json.dumps({"user": f"turn {turn}", "reply": reply, "status": status},
                          ensure_ascii=False).encode("utf-8")

    path = tmp_path / "dialogue.jsonl"
    long_reply = "🚀" * 18500
    replies = [f"reply {turn}" for turn in range(11)]
    replies[2] = long_reply
    with path.open("wb") as stream:
        stream.seek(8 * 1024 * 1024)
        stream.write(b"\n")  # Sparse, irrelevant prefix.
        for turn, reply in enumerate(replies):
            stream.write(record(turn, reply) + b"\n")
        stream.write(b'\xff\n[]\n{"status":\n' + record(11, "partial", "interrupted") + b"\n")
        stream.write(record(12, "not committed without a final newline"))

    with path.open("rb") as stream:
        reader = Mock(wraps=stream)
        monkeypatch.setattr(dialogue_log, "log_path", lambda: SimpleNamespace(open=lambda _: nullcontext(reader)))
        assert dialogue_log.recent_messages() == [message for turn in range(2, 11) for message in (
            {"role": "user", "content": f"turn {turn}"}, {"role": "assistant", "content": replies[turn]},
        )]
        reads = [call.args[0] if call.args else -1 for call in reader.read.call_args_list]
        assert reads and min(reads) > 0 and sum(reads) <= 256 * 1024


def test_library_badges_follow_snapshot_changes_and_ignore_missing_files(monkeypatch, tmp_path):
    monkeypatch.setattr(constants, "HF_HUB_CACHE", str(tmp_path))
    repo = tmp_path / "datasets--pollen-robotics--reachy-mini-emotions-library"
    snapshots = repo / "snapshots"
    old, current = snapshots / "old", snapshots / "current"
    old.mkdir(parents=True)
    current.mkdir()
    ref = repo / "refs" / "main"
    ref.parent.mkdir()
    ref.write_text("old")
    blob = repo / "blob"
    blob.write_text("{}")
    (old / "amazed1.json").symlink_to(blob)
    (current / "amazed1.json").symlink_to(repo / "missing")
    (current / "anxiety1.json").write_text("{}")
    marker = repo / ".no_exist" / "current" / "anxiety1.json"
    marker.parent.mkdir(parents=True)
    marker.write_text("")

    def cached():
        return {row["name"] for row in catalog.library_catalog()["emotions"] if row["cached"]}

    assert cached() == {"amazed1"}
    blob.unlink()
    assert cached() == set()
    ref.write_text("current")
    assert cached() == set()
    marker.unlink()
    assert cached() == {"anxiety1"}


def test_library_returns_independent_catalogs(monkeypatch, tmp_path):
    monkeypatch.setattr(constants, "HF_HUB_CACHE", str(tmp_path))
    first = catalog.library_catalog()
    expected = (first["emotions"][0]["name"], first["fx"]["eve_cute"]["mix"],
                first["music"]["funk"]["sway_hz"])
    first["emotions"][0]["name"] = "changed"
    first["fx"]["eve_cute"]["mix"] = -1
    first["music"]["funk"]["sway_hz"] = -1
    second = catalog.library_catalog()
    assert (second["emotions"][0]["name"], second["fx"]["eve_cute"]["mix"],
            second["music"]["funk"]["sway_hz"]) == expected
