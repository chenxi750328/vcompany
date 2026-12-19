#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-dump-curator-fallback.py —— NAS 不可用时转储的归宿必须**机读、可重试、带原因分类**。
# FIXTURE-HISTORICAL: 2 个 important 转储只落台账一句「未归档（保留）」，reason 全一样、不可重试 @2026-11-30T03:5x — 判据打印「kind=copy_failed」而期望 a/d
"""
import importlib.util, json, os, pathlib, shutil, sys, tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location("dc", os.path.join(BASE, "tools", "dump-curator.py"))
dc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dc)

ok = bad = 0


def chk(name, cond, detail=""):
    global ok, bad
    print(("  ✅ " if cond else "  ❌ ") + name + "｜" + detail)
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)


# 隔离产物目录
tmp = pathlib.Path(tempfile.mkdtemp(prefix="dc-"))
dc.OUT = tmp / "out"
dc.PENDING = dc.OUT / "pending-nas"
dc.PENDING.mkdir(parents=True, exist_ok=True)
# 造一个假转储
d = tmp / "wsl-crash-1-_usr_bin_git-7.dmp"
d.write_bytes(b"x" * 4096)

# A 一阶：Errno 13 ⇒ 标记 kind=auth，且**不移动/不删除转储**
mk = dc.mark_pending(d, "NAS 不可用：[Errno 13] Permission denied: '/mnt/z/wsl-crashes'")
rec = json.loads(mk.read_text(encoding="utf-8"))
chk("A 权限类失败 ⇒ kind=auth 且源件仍在",
    rec.get("kind") == "auth" and d.exists(), "kind=%s exists=%s" % (rec.get("kind"), d.exists()))
chk("A2 标记机读字段齐全（dump/size/mtime/reason/kind/marked_at）",
    all(k in rec for k in ("dump", "size", "mtime", "reason", "kind", "marked_at")),
    str(sorted(rec)))

# B 三类原因必须分开（原来它们在输出里长得一样）
chk("B 未配置 ⇒ unconfigured", dc.classify_nas_failure("NAS 未配置（~/.config/nas.json 缺 mount）") == "unconfigured")
chk("B 断连 ⇒ unreachable", dc.classify_nas_failure("NAS 不可用：connection refused") == "unreachable")
chk("B 复制失败 ⇒ copy_failed", dc.classify_nas_failure("复制失败：No space left") == "copy_failed")

# C0 ★ 真缺陷：目标"能写"但不是挂载点 ⇒ 必须判不可用（否则转储被复制到本地却记成已归档）
_c0 = tmp / "fake-nas" / "wsl-crashes"
_c0.mkdir(parents=True)
_ok0, _why0 = dc.ensure_nas_mount({"mount": str(_c0), "drive": "Z:"})
chk("C0 可写但非挂载点 ⇒ 判 NAS 不可用（不许把本地目录当 NAS）",
    _ok0 is False and "挂载点" in _why0, "%s｜%s" % (_ok0, _why0[:40]))

# C NAS 仍不可用 ⇒ 重试必须 rc=3（不是 0，也不是把标记删掉）
dc.nas = lambda: {"mount": str(tmp / "nope" / "wsl-crashes"), "drive": "Z:"}
rc = dc.retry_pending(apply=False)
chk("C NAS 不可用 ⇒ retry rc=3 且标记未删", rc == 3 and mk.exists(), "rc=%s exists=%s" % (rc, mk.exists()))

# D 源件消失 ⇒ 不假装完成
d.unlink()
rc = dc.retry_pending(apply=False)
chk("D 源件不在 ⇒ 仍欠（rc=3），标记保留待人判", rc == 3 and mk.exists(), "rc=%s" % rc)


# E ★★ 重要性必须单调：第二次判（签名已入库）不得把 important 降成 routine
import pathlib as _p
_d2 = tmp / "wsl-crash-2-x.dmp"
_d2.write_bytes(b"y" * 2048)
dc.SIGNATURES = tmp / "sigs.json"
dc.DUMPS = tmp            # panic_near 找不到 panic 也没关系
dc.OUT = tmp / "out2"
_b1 = dc.build_bundle(_d2)
chk("E 首判：新签名 ⇒ important=True", _b1["important"] is True, _b1.get("importance_reason"))
dc.SIGNATURES.write_text(json.dumps({_b1["signature_hash"]: {
    "binary": _b1["signature"]["binary"], "first_seen": "t", "dump": _d2.name,
    "important_ever": True, "importance_reason": "new_signature"}}, ensure_ascii=False))
_b2 = dc.build_bundle(_d2)
chk("E2 复判（签名已入库）⇒ 仍 important=True，且原因是 sticky_important",
    _b2["important"] is True and _b2.get("importance_reason") == "sticky_important",
    "%s｜%s" % (_b2["important"], _b2.get("importance_reason")))

shutil.rmtree(tmp, ignore_errors=True)
print("\n判据：✅ %d ❌ %d" % (ok, bad))
sys.exit(1 if bad else 0)
