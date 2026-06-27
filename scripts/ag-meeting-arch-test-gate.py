#!/usr/bin/env python3
"""会议架构对齐 · 单元/集成测试 + JUnit + 覆盖率报告。

产物（默认）：
  data/reports/meeting-arch-test/junit.xml
  data/reports/meeting-arch-test/coverage.xml
  data/reports/meeting-arch-test/coverage-html/index.html
  data/reports/meeting-arch-test/summary.json
"""
from __future__ import annotations

import json
import subprocess
import sys
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

VC = Path("/home/cx/vcompany")
REPORT_DIR = VC / "data" / "reports" / "meeting-arch-test"
SUMMARY = REPORT_DIR / "summary.json"


def _now() -> str:
    return datetime.now().astimezone().isoformat()


def run_tests(*, gate: bool = False) -> int:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    junit = REPORT_DIR / "junit.xml"
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "tests/unit",
        "tests/integration",
        "-v",
        f"--junitxml={junit}",
        "--cov=l5_route_selector",
        "--cov=l5_runtime_adapter",
        "--cov=ag_moderator_lib",
        "--cov=ag_bridge_config_lib",
        "--cov=bridge_meeting_lib",
        "--cov-report=term-missing",
        f"--cov-report=xml:{REPORT_DIR / 'coverage.xml'}",
        f"--cov-report=html:{REPORT_DIR / 'coverage-html'}",
    ]
    if gate:
        cmd.append("--cov-fail-under=70")

    proc = subprocess.run(cmd, cwd=str(VC), capture_output=True, text=True)
    sys.stdout.write(proc.stdout)
    if proc.stderr:
        sys.stderr.write(proc.stderr)

    summary = {
        "ok": proc.returncode == 0,
        "ts": _now(),
        "gate": "ag-meeting-arch-test-gate",
        "exitCode": proc.returncode,
        "reportDir": str(REPORT_DIR.relative_to(VC)),
        "junit": str(junit.relative_to(VC)),
        "coverageXml": str((REPORT_DIR / "coverage.xml").relative_to(VC)),
        "coverageHtml": str((REPORT_DIR / "coverage-html" / "index.html").relative_to(VC)),
    }

    if junit.is_file():
        tree = ET.parse(junit)
        root = tree.getroot()
        suites = root.findall(".//testsuite") if root.tag == "testsuites" else [root]
        summary["tests"] = sum(int(s.attrib.get("tests", 0)) for s in suites)
        summary["failures"] = sum(int(s.attrib.get("failures", 0)) for s in suites)
        summary["errors"] = sum(int(s.attrib.get("errors", 0)) for s in suites)

    cov_xml = REPORT_DIR / "coverage.xml"
    if cov_xml.is_file():
        cov_tree = ET.parse(cov_xml)
        cov_root = cov_tree.getroot()
        line_rate = cov_root.attrib.get("line-rate")
        if line_rate is not None:
            summary["lineCoveragePct"] = round(float(line_rate) * 100, 1)

    SUMMARY.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    report_md = REPORT_DIR / "TEST_REPORT.md"
    report_md.write_text(
        "\n".join(
            [
                "# 会议架构对齐 · 测试报告",
                "",
                f"- 时间：`{summary['ts']}`",
                f"- 结果：**{'PASS' if summary['ok'] else 'FAIL'}**",
                f"- 用例：{summary.get('tests', '?')}（失败 {summary.get('failures', 0)} · 错误 {summary.get('errors', 0)}）",
                f"- 行覆盖率：**{summary.get('lineCoveragePct', '?')}%**（门禁 ≥ 70%）",
                "",
                "## 产物",
                "",
                "| 类型 | 路径 |",
                "|------|------|",
                f"| JUnit | `{summary['junit']}` |",
                f"| 覆盖率 XML | `{summary['coverageXml']}` |",
                f"| 覆盖率 HTML | `{summary['coverageHtml']}` |",
                f"| 摘要 JSON | `{SUMMARY.relative_to(VC)}` |",
                "",
                "## 范围",
                "",
                "- **单元**：route-selector · runtime-adapter · moderator · bridge-config · meeting 执行链（**mock**）",
                "- **集成**：moderator 多 turn 投影 · quad_sync 不经 ag_dispatch（**mock**）",
                "",
                "## 非本门禁覆盖",
                "",
                "- **四方会 E2E**（须 IDE outbox `cursor-ide-*`）：`python3 scripts/quad-sync-room-gate.py --gate`",
                "- CLI fallback（`headless:*` / `ds-fallback`）**不得**当 E2E PASS",
                "",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    summary["testReport"] = str(report_md.relative_to(VC))
    print(json.dumps(summary, ensure_ascii=False))
    return proc.returncode


def main() -> int:
    gate = "--gate" in sys.argv
    return run_tests(gate=gate)


if __name__ == "__main__":
    raise SystemExit(main())
