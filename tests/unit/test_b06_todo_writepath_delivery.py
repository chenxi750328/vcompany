"""B06 待办写路径交付 · TDD 正/负样本。"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

VC = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(VC / "scripts"))
GATE_SCRIPT = VC / "scripts" / "president-todo-writepath-gate.py"


def _load_gate_module():
    spec = importlib.util.spec_from_file_location("president_todo_writepath_gate", GATE_SCRIPT)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules["president_todo_writepath_gate"] = mod
    spec.loader.exec_module(mod)
    return mod


gate = _load_gate_module()
check_read_side_consistency = gate.check_read_side_consistency
check_write_side_evidence = gate.check_write_side_evidence
run_gate = gate.run_gate


def _write_manifest(path: Path, items: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "updated": "2026-07-24T00:00:00+08:00",
                "primary": items,
                "secondary": [],
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )


def _write_journal(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n",
        encoding="utf-8",
    )


@pytest.fixture
def todo_fixture_root(tmp_path: Path) -> Path:
    data = tmp_path / "data"
    data.mkdir()
    _write_manifest(
        data / "president-todos-manifest.json",
        [
            {
                "todoId": "gate-probe-todo-01",
                "tier": "primary",
                "kind": "ceo_action",
                "title": "探针待办·将批示",
                "status": "待总裁",
                "priority": "P1",
                "docLinks": [],
                "actions": ["approve", "reply"],
            },
            {
                "todoId": "gate-probe-todo-02",
                "tier": "primary",
                "kind": "ceo_action",
                "title": "探针待办·保持待审",
                "status": "待总裁",
                "priority": "P2",
                "docLinks": [],
                "actions": ["approve", "reply"],
            },
        ],
    )
    (data / "neuromorphic-todos-manifest.json").write_text("{}\n", encoding="utf-8")
    (data / "dual-ag-discussion-queue.jsonl").write_text("", encoding="utf-8")
    (data / "dual-ag-discussion-registry.jsonl").write_text("", encoding="utf-8")
    return tmp_path


def test_read_side_ok_on_fixture(todo_fixture_root: Path) -> None:
    report = check_read_side_consistency(vc_root=todo_fixture_root)
    assert report["ok"] is True
    assert report["awaitingReviewCount"] >= 1


def test_read_side_fail_when_manifest_missing_from_list(todo_fixture_root: Path) -> None:
    manifest = todo_fixture_root / "data" / "president-todos-manifest.json"
    raw = json.loads(manifest.read_text(encoding="utf-8"))
    raw["primary"].append(
        {
            "todoId": "orphan-not-in-list",
            "status": "待总裁",
            "tier": "primary",
        }
    )
    manifest.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    import president_todos_lib as ptl

    orig_list = ptl.list_todos

    def _stub_list(*, include_done: bool = False):
        payload = orig_list(include_done=include_done)
        payload["todos"] = [t for t in payload["todos"] if t.get("todoId") != "orphan-not-in-list"]
        for key in ("primary", "secondary"):
            if key in payload.get("groups", {}):
                payload["groups"][key] = [
                    t for t in payload["groups"][key] if t.get("todoId") != "orphan-not-in-list"
                ]
        return payload

    ptl.list_todos = _stub_list
    try:
        report = check_read_side_consistency(vc_root=todo_fixture_root)
    finally:
        ptl.list_todos = orig_list

    assert report["ok"] is False
    assert any("orphan-not-in-list" in f for f in report["failures"])


def test_write_side_ok_journal_chain(todo_fixture_root: Path) -> None:
    journal = todo_fixture_root / "data" / ".president-journal.jsonl"
    _write_journal(
        journal,
        [
            {
                "ts": "2026-07-24T12:00:00+08:00",
                "type": "message",
                "text": "【总裁批·gate-probe-todo-01】探针批示落盘",
                "role": "president",
                "kind": "todo_approve",
            }
        ],
    )
    report = check_write_side_evidence(vc_root=todo_fixture_root)
    assert report["ok"] is True
    assert report["chainCount"] >= 1


def test_write_side_fail_without_evidence(todo_fixture_root: Path) -> None:
    report = check_write_side_evidence(vc_root=todo_fixture_root)
    assert report["ok"] is False
    assert any("write-side evidence" in f for f in report["failures"])


def test_write_side_ok_manifest_president_at(todo_fixture_root: Path) -> None:
    manifest = todo_fixture_root / "data" / "president-todos-manifest.json"
    raw = json.loads(manifest.read_text(encoding="utf-8"))
    raw["primary"][0]["presidentAt"] = "2026-07-24T12:00:00+08:00"
    raw["primary"][0]["presidentNote"] = "探针签批"
    raw["primary"][0]["status"] = "总裁已阅"
    manifest.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    report = check_write_side_evidence(vc_root=todo_fixture_root)
    assert report["ok"] is True
    assert any(c.get("kind") == "manifest_president_signoff" for c in report["chains"])


def test_approve_todo_e2e_writes_journal_and_manifest(todo_fixture_root: Path, monkeypatch) -> None:
    import president_todos_lib as ptl

    monkeypatch.setattr(ptl, "VC", todo_fixture_root)
    monkeypatch.setattr(ptl, "MANIFEST", todo_fixture_root / "data" / "president-todos-manifest.json")
    monkeypatch.setattr(ptl, "NEURO_MANIFEST", todo_fixture_root / "data" / "neuromorphic-todos-manifest.json")
    monkeypatch.setattr(ptl, "DUAL_Q", todo_fixture_root / "data" / "dual-ag-discussion-queue.jsonl")
    monkeypatch.setattr(ptl, "DUAL_REG", todo_fixture_root / "data" / "dual-ag-discussion-registry.jsonl")

    journal = todo_fixture_root / "data" / ".president-journal.jsonl"
    monkeypatch.setattr(ptl, "LOG", journal)

    def _noop_post(*_a, **_k):
        return None

    monkeypatch.setattr(ptl, "post_message", _noop_post)

    result = ptl.approve_todo("gate-probe-todo-01", note="E2E探针批示", action="approve")
    assert result.get("ok") is True

    manifest = json.loads(
        (todo_fixture_root / "data" / "president-todos-manifest.json").read_text(encoding="utf-8")
    )
    item = manifest["primary"][0]
    assert item.get("presidentNote") == "E2E探针批示"
    assert item.get("presidentAt")
    assert item.get("status") == "总裁已阅"

    write_report = check_write_side_evidence(vc_root=todo_fixture_root)
    assert write_report["ok"] is True

    read_report = check_read_side_consistency(vc_root=todo_fixture_root)
    assert read_report["ok"] is True
    assert read_report["awaitingReviewCount"] >= 1


def test_run_gate_fixture_full_green(todo_fixture_root: Path, monkeypatch) -> None:
    import president_todos_lib as ptl

    monkeypatch.setattr(ptl, "VC", todo_fixture_root)
    monkeypatch.setattr(ptl, "MANIFEST", todo_fixture_root / "data" / "president-todos-manifest.json")
    monkeypatch.setattr(ptl, "NEURO_MANIFEST", todo_fixture_root / "data" / "neuromorphic-todos-manifest.json")
    monkeypatch.setattr(ptl, "DUAL_Q", todo_fixture_root / "data" / "dual-ag-discussion-queue.jsonl")
    monkeypatch.setattr(ptl, "DUAL_REG", todo_fixture_root / "data" / "dual-ag-discussion-registry.jsonl")
    monkeypatch.setattr(ptl, "LOG", todo_fixture_root / "data" / ".president-journal.jsonl")
    monkeypatch.setattr(ptl, "post_message", lambda *_a, **_k: None)

    ptl.approve_todo("gate-probe-todo-01", note="gate full green", action="approve")

    report = run_gate(vc_root=todo_fixture_root)
    assert report["ok"] is True
    assert report["readSide"]["ok"] is True
    assert report["writeSide"]["ok"] is True
