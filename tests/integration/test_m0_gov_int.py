"""M0 gov-console integration · INT-GC-03 / TC-GC-05."""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import pytest

VC_ROOT = Path(__file__).resolve().parents[2]
PRIMARY_HTML = VC_ROOT / "dashboard" / "president-console.html"
INTEGRATION_HTML = Path(
    "/home/cx/.cursor/worktrees/integration-m0-runtime/dashboard/president-console.html"
)


def _extract_inline_script(html_path: Path) -> str:
    text = html_path.read_text(encoding="utf-8")
    match = re.search(r"<script[^>]*>(.*?)</script>", text, re.DOTALL | re.IGNORECASE)
    assert match, f"no inline <script> in {html_path}"
    return match.group(1)


def _duplicate_top_level(script: str) -> list[str]:
    depth = 0
    decls: list[str] = []
    for line in script.splitlines():
        depth += line.count("{") - line.count("}")
        if depth != 0:
            continue
        m = re.match(r"\s*(const|let)\s+([A-Za-z_$][\w$]*)\b", line)
        if m:
            decls.append(m.group(2))
    counts = Counter(decls)
    return [n for n, c in counts.items() if c > 1]


class TestIntGc03:
    """INT-GC-03 · president-console HTML 无重复顶层声明、内联 script 可抽取。"""

    @pytest.mark.parametrize("html_path", [PRIMARY_HTML, INTEGRATION_HTML])
    def test_html_inline_script_no_duplicate_const(self, html_path: Path) -> None:
        if not html_path.is_file():
            pytest.skip(f"missing {html_path}")
        script = _extract_inline_script(html_path)
        dupes = _duplicate_top_level(script)
        assert not dupes, f"{html_path}: duplicate top-level: {dupes}"

    def test_integration_dispatch_progress_el_once(self) -> None:
        if not INTEGRATION_HTML.is_file():
            pytest.skip("integration worktree HTML missing")
        text = INTEGRATION_HTML.read_text(encoding="utf-8")
        n = len(re.findall(r"\bconst\s+dispatchProgressEl\b", text))
        assert n == 1, f"dispatchProgressEl const count={n}"
