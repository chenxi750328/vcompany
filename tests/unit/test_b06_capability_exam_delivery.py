from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

VC = Path(__file__).resolve().parents[2]
GATE = VC / "scripts" / "capability-exam-gate.py"
sys.path.insert(0, str(VC / "scripts"))

import importlib.util

_spec = importlib.util.spec_from_file_location("capability_exam_gate", GATE)
assert _spec and _spec.loader
ceg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ceg)


def _write_record(path: Path, **overrides) -> dict:
    base = {
        "schemaVersion": "capability-exam-record-v1",
        "examId": "TEST-EXAM-01",
        "memberId": "ag-test",
        "benchmarkId": "BM-ENG-01",
        "score": 80.0,
        "scoreParts": {
            "delivery": 80,
            "quality": 80,
            "cost": 80,
            "discipline": 80,
            "latency": 80,
            "throughput": 80,
        },
        "orRefs": ["OR-CAP-001", "OR-TB-001"],
        "scoredAt": "2026-07-24T12:00:00+08:00",
        "route": "cursor-ide",
        "evidence": {
            "pingAck": True,
            "outboxDone": True,
            "sessionRef": "test-session",
        },
    }
    base.update(overrides)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(base, ensure_ascii=False, indent=2), encoding="utf-8")
    return base


def _write_trace_links(data_root: Path) -> None:
    ceg.exam_root(data_root).mkdir(parents=True, exist_ok=True)
    ceg.trace_links_path(data_root).write_text(
        json.dumps(
            {
                "schemaVersion": "capability-exam-trace-v1",
                "orRefs": ["OR-CAP-001", "OR-TB-001"],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def _write_matrix_equiv(data_root: Path) -> None:
    data_root.mkdir(parents=True, exist_ok=True)
    (data_root / "ag-capability-catalog.json").write_text(
        json.dumps({"version": "test", "capabilities": []}, ensure_ascii=False),
        encoding="utf-8",
    )


def _write_tb_benchmark(data_root: Path) -> None:
    data_root.mkdir(parents=True, exist_ok=True)
    (data_root / "tb-001-benchmark.json").write_text(
        json.dumps({"taskId": "TB-001", "benchmarks": []}, ensure_ascii=False),
        encoding="utf-8",
    )


class TestDualSignal:
    def test_headless_forgery_rejected(self):
        ok, reason = ceg.verify_dual_signal(
            {
                "route": "headless",
                "evidence": {"outboxDone": True, "pingAck": False},
            }
        )
        assert ok is False
        assert "forgery" in reason.lower() or "ping" in reason.lower()

    def test_ide_route_accepted(self):
        ok, _ = ceg.verify_dual_signal(
            {
                "route": "cursor-ide",
                "evidence": {"pingAck": True, "outboxDone": True, "sessionRef": "s1"},
            }
        )
        assert ok is True

    def test_probe_fail_closed(self):
        probe = ceg.probe_headless_forgery()
        assert probe["failClosed"] is True
        assert probe["accepted"] is False


class TestCompleteRecord:
    def test_complete_record_passes(self, tmp_path: Path):
        rec = _write_record(tmp_path / "rec.json")
        ok, issues = ceg._is_complete_score_record(rec)
        assert ok is True
        assert issues == []

    def test_missing_score_fails(self, tmp_path: Path):
        rec = _write_record(tmp_path / "rec.json", score=None)
        ok, issues = ceg._is_complete_score_record(rec)
        assert ok is False
        assert any("score" in i for i in issues)


class TestRunGate:
    def test_gate_passes_with_fixture(self, tmp_path: Path):
        data = tmp_path / "data"
        _write_matrix_equiv(data)
        _write_tb_benchmark(data)
        _write_trace_links(data)
        _write_record(data / "capability-exam" / "records" / "r1.json")

        report = ceg.run_gate(data=data, bootstrap=False)
        assert report["ok"] is True
        assert report["checks"][1]["count"] >= 1

    def test_gate_fails_without_records(self, tmp_path: Path):
        data = tmp_path / "data"
        _write_matrix_equiv(data)
        _write_tb_benchmark(data)
        _write_trace_links(data)
        ceg.records_dir(data).mkdir(parents=True, exist_ok=True)

        report = ceg.run_gate(data=data, bootstrap=False)
        assert report["ok"] is False

    def test_bootstrap_creates_complete_record(self, tmp_path: Path):
        data = tmp_path / "data"
        _write_matrix_equiv(data)
        _write_tb_benchmark(data)

        report = ceg.run_gate(data=data, bootstrap=True)
        assert report["ok"] is True
        assert (data / "capability-exam" / "records" / "seed-b06-captest-01.json").is_file()


class TestGateCli:
    def test_cli_gate_json(self, tmp_path: Path):
        data = tmp_path / "data"
        _write_matrix_equiv(data)
        _write_tb_benchmark(data)

        r = subprocess.run(
            [
                sys.executable,
                str(GATE),
                "--gate",
                "--json",
                "--data-root",
                str(data),
            ],
            cwd=VC,
            capture_output=True,
            text=True,
        )
        assert r.returncode == 0, r.stderr + r.stdout
        out = json.loads(r.stdout)
        assert out["ok"] is True

    def test_cli_probe_forgery(self):
        r = subprocess.run(
            [sys.executable, str(GATE), "--probe-forgery", "--json"],
            cwd=VC,
            capture_output=True,
            text=True,
        )
        assert r.returncode == 0
        out = json.loads(r.stdout)
        assert out["failClosed"] is True
