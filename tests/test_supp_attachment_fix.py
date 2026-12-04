"""v0.6.5 同版本修订（三）：VLM 按钮可见 + 附件清单不再显示幽灵 / 临时文件。"""
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("HARNESS_TEST_MODE", "1")

ROOT = Path(__file__).resolve().parent.parent
VER = "0.6.5"


def _html() -> str:
    return (ROOT / "index.html").read_text(encoding="utf-8")


def test_vlm_button_kept_original_emoji_style():
    """用户确认按钮本来就有，误改的可见性增强已完整回滚。"""
    h = _html()
    assert '<b class="sfvlm" title="VLM 解析">🔎</b>' in h
    assert 'b.sfvlm{color:var(--blue);font-size:11px}' in h
    assert "v.textContent='🔎'" in h
    assert 'role="button" aria-label="VLM 解析"' not in h
    assert '.sessionfiles .sfitem b.sfvlm{display:inline-flex' not in h
    # 上传 / SSE 不再强制展开附件面板
    assert "setFilesCollapsed(false);uploadNote" not in h
    assert "case 'file_uploaded': setFilesCollapsed(false);" not in h
    assert "case 'file_uploaded': uploadNote(p.path,p.size);renderSessionFiles();break;" in h


def test_transient_name_and_physical_artifact_filter(tmp_path):
    import app
    base = tmp_path.resolve()
    assert app._is_transient_filename("_tmp_test.pptx")
    assert app._is_transient_filename("~$report.docx")
    assert app._is_transient_filename("download.crdownload")
    assert not app._is_transient_filename("report.pptx")

    (base / "ok.pptx").write_bytes(b"PPTX")
    assert app._artifact_file_info(base, "ok.pptx") is not None
    assert app._artifact_file_info(base, "missing.pptx") is None
    assert app._artifact_file_info(base, "uploads/ignored.pdf") is None
    assert app._artifact_file_info(base, "../outside.pptx") is None
    (base / "_tmp_test.pptx").write_bytes(b"junk")
    assert app._artifact_file_info(base, "_tmp_test.pptx") is None
    (base / "zero.txt").write_bytes(b"")
    assert app._artifact_file_info(base, "zero.txt") is None


def test_list_artifacts_drops_ghost_registered_events(monkeypatch, tmp_path):
    import app
    from harness import config, db
    base = tmp_path.resolve()
    (base / "ok.pptx").write_bytes(b"real pptx")
    (base / "_tmp_test.pptx").write_bytes(b"junk")   # 真存在也不显示：临时名
    (base / "uploads").mkdir(exist_ok=True)
    (base / "uploads" / "ignored.pdf").write_bytes(b"pdf")
    monkeypatch.setattr(config, "session_base", lambda: base)
    monkeypatch.setattr(db, "get_session", lambda sid: {"workdir": ""})
    events = [
        {"kind": "artifact", "payload": {"path": "ghost.pptx", "size": 0, "ts": 1}},
        {"kind": "artifact", "payload": {"path": "_tmp_test.pptx", "size": 0, "ts": 2}},
        {"kind": "artifact", "payload": {"path": "ok.pptx", "size": 0, "ts": 3}},
        {"kind": "artifact", "payload": {"path": "uploads/ignored.pdf", "size": 0, "ts": 4}},
    ]
    monkeypatch.setattr(db, "events_since", lambda sid, seq: events)
    files = app.list_artifacts("s1")["files"]
    paths = [x["path"] for x in files]
    assert paths == ["ok.pptx"], paths
    assert files[0]["size"] == len(b"real pptx")
    assert all(x["size"] > 0 for x in files)


def test_upload_entries_drops_missing_and_temp_uploads(monkeypatch, tmp_path):
    import app
    from harness import config, db
    base = tmp_path.resolve()
    (base / "uploads").mkdir()
    (base / "uploads" / "ok.png").write_bytes(b"PNG")
    (base / "uploads" / "_tmp_zero.png").write_bytes(b"")
    monkeypatch.setattr(config, "session_base", lambda: base)
    monkeypatch.setattr(db, "get_session", lambda sid: {"workdir": ""})
    events = [
        {"kind": "file_uploaded", "payload": {"path": "uploads/ok.png", "size": 3}},
        {"kind": "file_uploaded", "payload": {"path": "uploads/ghost.pdf", "size": 10}},
        {"kind": "file_uploaded", "payload": {"path": "uploads/_tmp_zero.png", "size": 0}},
    ]
    monkeypatch.setattr(db, "events_since", lambda sid, seq: events)
    rows = app._upload_entries("s1")
    assert [x["path"] for x in rows] == ["uploads/ok.png"], rows
    assert rows[0]["size"] == 3


def test_register_artifact_does_not_log_ghost(monkeypatch, tmp_path):
    from harness import tools
    called = []
    monkeypatch.setattr(tools.db, "append_event",
                        lambda sid, kind, payload: called.append((sid, kind, payload)))
    tools._register_artifact({"sid": "s1"}, "missing.pptx", tmp_path / "missing.pptx")
    tmp = tmp_path / "_tmp_test.pptx"
    tmp.write_bytes(b"junk")
    tools._register_artifact({"sid": "s1"}, "_tmp_test.pptx", tmp)
    zero = tmp_path / "zero.txt"
    zero.write_bytes(b"")
    tools._register_artifact({"sid": "s1"}, "zero.txt", zero)
    assert not called, called

    good = tmp_path / "ok.pptx"
    good.write_bytes(b"1234")
    tools._register_artifact({"sid": "s1"}, "ok.pptx", good)
    assert len(called) == 1
    assert called[0][0] == "s1" and called[0][1] == "artifact"
    assert called[0][2]["size"] == 4


def test_version_unchanged():
    import harness
    assert harness.__version__ == VER
    assert (ROOT / "VERSION").read_text(encoding="utf-8").strip() == VER
