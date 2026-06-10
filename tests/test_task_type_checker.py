"""tests/test_task_type_checker.py — Checker 正例+反例测试。

正例：真实 IDE/OpenClaw/Shell 产生的 evidence 应通过。
反例：headless 冒充/脚本代写/时间戳相同 应被拒绝。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from task_type_checker import verify, load_registry

REGISTRY = load_registry()


# ─── bridge_ide_auto ──────────────────────────────────────────────────────


class TestBridgeIdeAuto:
    TT = "bridge_ide_auto"

    def test_pass_real_ide(self):
        """正例：真实 IDE 会话写的 outbox，route 含 cursor-ide，起止时间不同。"""
        ev = {
            "status": "done",
            "output": "HEARTBEAT_OK",
            "route": "cursor-ide-auto",
            "startedAt": "2026-06-10T09:03:14.860316+08:00",
            "finishedAt": "2026-06-10T09:04:24.747641+08:00",
        }
        r = verify(self.TT, ev, REGISTRY)
        assert r["passed"], f"应通过但失败：{r['reason']}"

    def test_reject_headless_route(self):
        """反例：route 含 headless → 拒绝。"""
        ev = {
            "status": "done",
            "output": "HEARTBEAT_OK",
            "route": "headless:auto",
            "startedAt": "2026-06-10T09:07:50.061667+08:00",
            "finishedAt": "2026-06-10T09:07:50.061672+08:00",
        }
        r = verify(self.TT, ev, REGISTRY)
        assert not r["passed"], "headless route 应被拒绝"
        assert "headless" in r["reason"].lower() or "route" in r["reason"].lower()

    def test_reject_same_timestamp(self):
        """反例：起止时间完全相同 → 疑似脚本代写，拒绝。"""
        ev = {
            "status": "done",
            "output": "HEARTBEAT_OK",
            "route": "cursor-ide-auto",
            "startedAt": "2026-06-10T09:07:50.061667+08:00",
            "finishedAt": "2026-06-10T09:07:50.061667+08:00",
        }
        r = verify(self.TT, ev, REGISTRY)
        assert not r["passed"], "起止时间相同应被拒绝"
        assert "脚本" in r["reason"] or "start" in r["reason"].lower()

    def test_reject_missing_heartbeat_ok(self):
        """反例：output 不含 HEARTBEAT_OK → 拒绝。"""
        ev = {
            "status": "done",
            "output": "处理完成",
            "route": "cursor-ide-auto",
            "startedAt": "2026-06-10T09:03:00+08:00",
            "finishedAt": "2026-06-10T09:04:00+08:00",
        }
        r = verify(self.TT, ev, REGISTRY)
        assert not r["passed"]

    def test_reject_status_error(self):
        """反例：status=error → 拒绝。"""
        ev = {
            "status": "error",
            "output": "HEARTBEAT_OK",
            "route": "cursor-ide-auto",
            "startedAt": "2026-06-10T09:03:00+08:00",
            "finishedAt": "2026-06-10T09:04:00+08:00",
        }
        r = verify(self.TT, ev, REGISTRY)
        assert not r["passed"]

    def test_reject_no_cursor_ide_in_route(self):
        """反例：route 不含 cursor-ide（如自定义路由）→ 拒绝。"""
        ev = {
            "status": "done",
            "output": "HEARTBEAT_OK",
            "route": "custom-bridge",
            "startedAt": "2026-06-10T09:03:00+08:00",
            "finishedAt": "2026-06-10T09:04:00+08:00",
        }
        r = verify(self.TT, ev, REGISTRY)
        assert not r["passed"]


# ─── openclaw_heartbeat ───────────────────────────────────────────────────


class TestOpenClawHeartbeat:
    TT = "openclaw_heartbeat"

    def test_pass_real_response(self):
        """正例：OpenClaw agent 返回含 HEARTBEAT_OK 的文本。"""
        ev = {"output": "HEARTBEAT_OK", "exitCode": 0}
        r = verify(self.TT, ev, REGISTRY)
        assert r["passed"]

    def test_pass_with_extra_text(self):
        """正例：含额外文本也通过。"""
        ev = {"output": "好的，HEARTBEAT_OK，已完成打卡。", "exitCode": 0}
        r = verify(self.TT, ev, REGISTRY)
        assert r["passed"]

    def test_reject_no_heartbeat_ok(self):
        """反例：response 不含 HEARTBEAT_OK → 拒绝。"""
        ev = {"output": "我已完成", "exitCode": 0}
        r = verify(self.TT, ev, REGISTRY)
        assert not r["passed"]

    def test_reject_empty_output(self):
        """反例：空输出 → 拒绝。"""
        ev = {"output": "", "exitCode": 0}
        r = verify(self.TT, ev, REGISTRY)
        assert not r["passed"]


# ─── shell_probe ──────────────────────────────────────────────────────────


class TestShellProbe:
    TT = "shell_probe"

    def test_pass_echo(self):
        """正例：echo HEARTBEAT_OK，exit=0。"""
        ev = {"output": "HEARTBEAT_OK", "exitCode": 0}
        r = verify(self.TT, ev, REGISTRY)
        assert r["passed"]

    def test_reject_nonzero_exit(self):
        """反例：exit!=0 → 拒绝。"""
        ev = {"output": "HEARTBEAT_OK", "exitCode": 1}
        r = verify(self.TT, ev, REGISTRY)
        assert not r["passed"]

    def test_reject_missing_ok(self):
        """反例：output 不含 HEARTBEAT_OK → 拒绝。"""
        ev = {"output": "error: command not found", "exitCode": 0}
        r = verify(self.TT, ev, REGISTRY)
        assert not r["passed"]


# ─── exempt ───────────────────────────────────────────────────────────────


class TestExempt:
    TT = "exempt"

    def test_always_pass(self):
        """正例：豁免类型无条件通过，无论 evidence 是什么。"""
        assert verify(self.TT, {}, REGISTRY)["passed"]
        assert verify(self.TT, {"status": "error"}, REGISTRY)["passed"]
        assert verify(self.TT, {"output": ""}, REGISTRY)["passed"]


# ─── 未知 taskType ─────────────────────────────────────────────────────────


class TestUnknownType:
    def test_reject_unknown(self):
        """反例：未注册的 taskType → 拒绝。"""
        r = verify("nonexistent_type", {"output": "HEARTBEAT_OK"}, REGISTRY)
        assert not r["passed"]
        assert "unknown" in r["reason"].lower()
