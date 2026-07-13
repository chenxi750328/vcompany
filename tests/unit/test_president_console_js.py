"""president-console.html 内联 JS 语法卫生：关键标识符不得重复声明。"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

VC_ROOT = Path(__file__).resolve().parents[2]
PRIMARY_HTML = VC_ROOT / "dashboard" / "president-console.html"
INTEGRATION_HTML = Path(
    "/home/cx/.cursor/worktrees/integration-m0-runtime/dashboard/president-console.html"
)

# dispatchProgressEl/dp* 与派发轮询状态 — ISSUE-20260713-PRESIDENT-CONSOLE-JS-DUP
_CONST_IDS = (
    "dispatchProgressEl",
    "dpPhaseLabelEl",
    "dpDetailEl",
    "dpTimingEl",
    "dpPromptLinkEl",
    "dpElapsedEl",
    "dpBarEl",
)
_LET_IDS = (
    "dispatchPollTimer",
    "lastPromptViewUrl",
    "lastPendingSnapshot",
    "dispatchCompleteShown",
    "dispatchPollTick",
)


def _extract_inline_script(html_path: Path) -> str:
    text = html_path.read_text(encoding="utf-8")
    match = re.search(r"<script[^>]*>(.*?)</script>", text, re.DOTALL | re.IGNORECASE)
    assert match, f"no inline <script> in {html_path}"
    return match.group(1)


def _decl_count(script: str, kind: str, name: str) -> int:
    pattern = rf"\b{kind}\s+{re.escape(name)}\b"
    return len(re.findall(pattern, script))


@pytest.mark.parametrize("html_path", [PRIMARY_HTML, INTEGRATION_HTML])
def test_president_console_no_duplicate_dispatch_declarations(html_path: Path) -> None:
    if not html_path.is_file():
        pytest.skip(f"missing {html_path}")
    script = _extract_inline_script(html_path)
    offenders: list[str] = []
    for name in _CONST_IDS:
        n = _decl_count(script, "const", name)
        if n > 1:
            offenders.append(f"const {name}={n}")
    for name in _LET_IDS:
        n = _decl_count(script, "let", name)
        if n > 1:
            offenders.append(f"let {name}={n}")
    assert not offenders, f"{html_path.name}: duplicate declarations: {', '.join(offenders)}"
