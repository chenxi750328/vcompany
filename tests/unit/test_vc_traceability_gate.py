from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

VC = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(VC / "scripts"))


def _load_gate():
    spec = importlib.util.spec_from_file_location(
        "vc_traceability_gate",
        VC / "scripts" / "vc-traceability-gate.py",
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader
    spec.loader.exec_module(mod)
    return mod


CLEAN_REGISTRY = {
    "schemaVersion": "trace-registry-v1",
    "projectId": "test-v1",
    "entities": [
        {"canonicalId": "OR-TEST-001", "layer": "OR", "title": "OR"},
        {
            "canonicalId": "FT-TEST-001",
            "layer": "FT",
            "title": "FT",
            "parentOr": ["OR-TEST-001"],
        },
        {
            "canonicalId": "SR-TEST-001",
            "layer": "SR",
            "title": "SR",
            "parentFt": ["FT-TEST-001"],
        },
        {
            "canonicalId": "AR-TEST-001",
            "layer": "AR",
            "title": "AR",
            "parentSr": ["SR-TEST-001"],
        },
    ],
    "dialectAliases": {
        "SR-DIALECT-OLD": "SR-TEST-001",
    },
    "aliases": {
        "SR-DIALECT-OLD": "SR-TEST-001",
    },
    "dialectsPending": ["SR-PENDING-001"],
}

CLEAN_TRAIL = {
    "schemaVersion": "b06-backfill-trail-v1",
    "batches": [
        {
            "batchId": "batch-clean",
            "status": "completed",
            "items": [
                {
                    "deliverable": "docs/sample-clean.md",
                    "dialectRefs": ["SR-DIALECT-OLD"],
                    "canonicalRefs": [
                        "OR-TEST-001",
                        "FT-TEST-001",
                        "SR-TEST-001",
                    ],
                }
            ],
        }
    ],
}


class TestTraceabilityGateLoadRegistry:
    def test_load_registry_builds_entity_index(self, tmp_path: Path):
        mod = _load_gate()
        reg = tmp_path / "trace-registry.json"
        reg.write_text(json.dumps(CLEAN_REGISTRY, ensure_ascii=False), encoding="utf-8")
        data = mod.load_registry(reg)
        entities = mod.build_entity_index(data)
        assert set(entities) == {
            "OR-TEST-001",
            "FT-TEST-001",
            "SR-TEST-001",
            "AR-TEST-001",
        }


class TestTraceabilityGateOrphans:
    def test_forward_orphan_unresolved_dialect(self, tmp_path: Path):
        mod = _load_gate()
        entities = mod.build_entity_index(CLEAN_REGISTRY)
        aliases = mod.merge_aliases(CLEAN_REGISTRY)
        items = [
            {
                "deliverable": "docs/bad.md",
                "dialectRefs": ["SR-UNKNOWN-DIALECT"],
                "canonicalRefs": ["OR-TEST-001"],
            }
        ]
        doc = tmp_path / "docs" / "bad.md"
        doc.parent.mkdir(parents=True)
        doc.write_text("OR-TEST-001\n", encoding="utf-8")
        forward, reverse = mod.check_backfill_refs(items, entities, aliases, root=tmp_path)
        assert any(o["kind"] == "dialect_unresolved" for o in forward)
        assert reverse == []

    def test_reverse_orphan_broken_parent(self):
        mod = _load_gate()
        broken = json.loads(json.dumps(CLEAN_REGISTRY))
        broken["entities"].append(
            {
                "canonicalId": "SR-BROKEN-001",
                "layer": "SR",
                "parentFt": ["FT-MISSING-999"],
            }
        )
        entities = mod.build_entity_index(broken)
        aliases = mod.merge_aliases(broken)
        forward, reverse = mod.check_registry_internal(broken, entities, aliases)
        assert forward == []
        assert any(o["kind"] == "parent_orphan" for o in reverse)

    def test_forward_orphan_alias_target_missing(self):
        mod = _load_gate()
        broken = json.loads(json.dumps(CLEAN_REGISTRY))
        broken["dialectAliases"]["SR-BAD-ALIAS"] = "SR-NOT-IN-REGISTRY"
        broken["aliases"]["SR-BAD-ALIAS"] = "SR-NOT-IN-REGISTRY"
        entities = mod.build_entity_index(broken)
        aliases = mod.merge_aliases(broken)
        forward, reverse = mod.check_registry_internal(broken, entities, aliases)
        assert any(o["kind"] == "alias_target_missing" for o in forward)
        assert reverse == []


class TestTraceabilityGateRun:
    def _write_fixture(self, tmp_path: Path) -> tuple[Path, Path]:
        reg = tmp_path / "trace-registry.json"
        reg.write_text(json.dumps(CLEAN_REGISTRY, ensure_ascii=False), encoding="utf-8")
        trail = tmp_path / "trail.json"
        trail.write_text(json.dumps(CLEAN_TRAIL, ensure_ascii=False), encoding="utf-8")
        doc = tmp_path / "docs" / "sample-clean.md"
        doc.parent.mkdir(parents=True)
        doc.write_text(
            "canonical OR-TEST-001 FT-TEST-001 SR-TEST-001 dialect SR-DIALECT-OLD\n",
            encoding="utf-8",
        )
        return reg, trail

    def test_clean_fixture_gate_exit0(self, tmp_path: Path):
        mod = _load_gate()
        reg, trail = self._write_fixture(tmp_path)
        report = mod.run_gate(registry_path=reg, trail_path=trail, root=tmp_path)
        assert report["ok"] is True
        assert report["orphanCount"] == 0
        assert report["orphans"]["forward"] == []
        assert report["orphans"]["reverse"] == []

    def test_main_gate_flag_on_clean_fixture(self, tmp_path: Path):
        mod = _load_gate()
        reg, trail = self._write_fixture(tmp_path)
        rc = mod.main(
            [
                "--gate",
                "--json",
                "--registry",
                str(reg),
                "--trail",
                str(trail),
                "--root",
                str(tmp_path),
            ]
        )
        assert rc == 0

    def test_main_gate_fails_on_orphan_fixture(self, tmp_path: Path):
        mod = _load_gate()
        reg, trail = self._write_fixture(tmp_path)
        broken = json.loads(reg.read_text(encoding="utf-8"))
        broken["dialectAliases"]["SR-DIALECT-OLD"] = "SR-MISSING"
        broken["aliases"]["SR-DIALECT-OLD"] = "SR-MISSING"
        reg.write_text(json.dumps(broken, ensure_ascii=False), encoding="utf-8")
        rc = mod.main(
            [
                "--gate",
                "--json",
                "--registry",
                str(reg),
                "--trail",
                str(trail),
                "--root",
                str(tmp_path),
            ]
        )
        assert rc == 1

    def test_help_exits_zero(self):
        mod = _load_gate()
        with pytest.raises(SystemExit) as exc:
            mod.main(["--help"])
        assert exc.value.code == 0
