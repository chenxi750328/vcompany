"""president-console.html 内联 JS：脚本顶层不得重复 const/let 声明。"""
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


def _top_level_declarations(script: str) -> list[tuple[str, str, int]]:
    """Return (name, kind, line) for const/let at script top level (brace depth 0)."""
    out: list[tuple[str, str, int]] = []
    depth = 0
    for i, line in enumerate(script.splitlines(), 1):
        depth += line.count("{") - line.count("}")
        if depth != 0:
            continue
        m = re.match(r"\s*(const|let)\s+([A-Za-z_$][\w$]*)\b", line)
        if m:
            out.append((m.group(2), m.group(1), i))
    return out


def _duplicate_top_level(script: str) -> list[str]:
    decls = _top_level_declarations(script)
    counts = Counter(name for name, _, _ in decls)
    offenders: list[str] = []
    for name, kind, line in decls:
        if counts[name] > 1:
            offenders.append(f"{kind} {name}@{line}")
    # dedupe by name for message
    by_name: dict[str, list[str]] = {}
    for name, kind, line in decls:
        if counts[name] > 1:
            by_name.setdefault(name, []).append(f"L{line}({kind})")
    return [f"{n} x{counts[n]} [{', '.join(by_name[n])}]" for n in sorted(by_name)]


@pytest.mark.parametrize("html_path", [PRIMARY_HTML, INTEGRATION_HTML])
def test_president_console_no_duplicate_top_level_declarations(html_path: Path) -> None:
    if not html_path.is_file():
        pytest.skip(f"missing {html_path}")
    script = _extract_inline_script(html_path)
    dupes = _duplicate_top_level(script)
    assert not dupes, f"{html_path.name}: duplicate top-level declarations: {'; '.join(dupes)}"


@pytest.mark.parametrize("html_path", [PRIMARY_HTML, INTEGRATION_HTML])
def test_president_console_dispatch_ids_unique(html_path: Path) -> None:
    """Regression: ISSUE dispatchProgressEl 重复（B-FRONTEND-DOUBLE-DECLARE-01）。"""
    if not html_path.is_file():
        pytest.skip(f"missing {html_path}")
    script = _extract_inline_script(html_path)
    for name in (
        "dispatchProgressEl",
        "dpPhaseLabelEl",
        "dpDetailEl",
        "dpTimingEl",
        "dpPromptLinkEl",
        "dpElapsedEl",
        "dpBarEl",
    ):
        n = len(re.findall(rf"\bconst\s+{re.escape(name)}\b", script))
        assert n <= 1, f"{name} const count={n}"


@pytest.mark.parametrize("html_path", [PRIMARY_HTML, INTEGRATION_HTML])
def test_president_console_quad_state_ids_unique(html_path: Path) -> None:
    """Regression: meetingCandidates/chatMode 重复（B-FRONTEND-DOUBLE-DECLARE-02 · 陈克劳 E2E 发现）。"""
    if not html_path.is_file():
        pytest.skip(f"missing {html_path}")
    script = _extract_inline_script(html_path)
    for name in ("meetingCandidates", "chatMode", "MEETING_ATTENDEES_KEY"):
        for kind in ("let", "const"):
            n = len(re.findall(rf"\b{kind}\s+{re.escape(name)}\b", script))
            assert n <= 1, f"{kind} {name} count={n}"
