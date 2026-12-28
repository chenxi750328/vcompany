#!/usr/bin/env python3
"""restart-guard.py —— 保证"改完重启"必须走 safe-restart.sh 的检出层（每分钟跑）

判据（全部机械可判，不依赖任何人自觉）：
  A 文件哈希 ≠ 已知良好哈希 且 台账里近 10 分钟没有 safe-restart 成功记录 ⇒ "绕过闸门"
  B 服务 NRestarts 增长 ⇒ 崩溃重启（今天 DSH 就是这样崩了 245 次）
  C 服务不 active 且不在已知维护窗口 ⇒ 掉线
动作：写台账 + 飞书告警 + （可选）自动回滚到已知良好副本
用法：restart-guard.py [--notify] [--auto-restore]
"""
from __future__ import annotations
import argparse, datetime, hashlib, json, os, pathlib, subprocess, time

GUARD = pathlib.Path(__import__("os").environ.get("GUARD_DIR", "/home/cx/.config/dsh-guard"))
META = GUARD / "meta"
GOOD = GUARD / "known-good"
LEDGER = pathlib.Path(__import__("os").environ.get("GUARD_LEDGER", "/home/cx/dptest/reports/restart-guard.jsonl"))
# ^ GUARD_LEDGER：两向自测用（正例/负例各用独立临时台账，绝不污染生产台账）
SYS_EVENTS = pathlib.Path(__import__("os").environ.get("GUARD_SYS_EVENTS", "/home/cx/dptest/reports/system-events.jsonl"))
ROOT = pathlib.Path(__import__("os").environ.get("GUARD_ROOT", str(pathlib.Path(__file__).resolve().parent.parent)))
APPROVE_WINDOW_SEC = int(os.environ.get("GUARD_APPROVE_WINDOW_SEC", 600))
                            # 2026-11-24 CTO/DP：docstring 写「近 10 分钟」，代码却是 `< 0`
                            # ⇒ 任何一次合法 safe-restart 之后仍永久报「被绕过」；按文档修回 600s
                            # 2026-11-25 DP：改成环境变量，与 GUARD_DIR/GUARD_LEDGER/GUARD_SYS_EVENTS
                            # 同一套隔离开关 —— 演练需要"窗口=0"来强制触发绕过检测，
                            # 以前靠 sed -i 改生产源码再改回来（改不回就永久归零），
                            # 现在演练只 export GUARD_APPROVE_WINDOW_SEC=0，全程不碰生产文件。
# 受管服务 → 需要看守的文件
# timer 驱动的 oneshot 服务：两次运行之间本来就不 active，不算掉线
ONESHOT_OK = {"health-watch"}

MANAGED = {
    "llm-gate": ["/home/cx/dptest/tools/llm-gate/gate.py"],
    "feishu-bridge": ["/home/cx/dptest/tools/feishu-bridge/bridge.mjs"],
    "feishu-bridge-multi": ["/home/cx/dptest/tools/feishu-bridge/bridge-multi.mjs"],
    "feishu-mirror": ["/home/cx/dptest/tools/feishu-bridge/mirror.py"],
    "gpu-mutex-enforcer": ["/home/cx/dptest/tools/gpu-mutex-enforcer.py"],
    "health-watch": ["/home/cx/dptest/tools/health-watch.py"],
}


def load_managed() -> dict:
    """演练用：GUARD_MANAGED_JSON 指向测试清单；缺省用生产清单"""
    import os
    mp = os.environ.get("GUARD_MANAGED_JSON")
    if mp and pathlib.Path(mp).exists():
        return json.loads(pathlib.Path(mp).read_text())
    return MANAGED


def sha(p: str) -> str:
    try:
        return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()[:16]
    except Exception:
        return "missing"


def stamp(meta: dict, why: str) -> None:
    """谁、什么时候动过 meta 的 hashes —— 2026-11-24 事故教训。

    VP 追查「谁把 meta 的键从相对改成绝对」时，能查到的只有文件 mtime；
    `updated` 字段被人为保留成旧值 ⇒ **无法归因**。所以每次改 hashes 都留指纹，
    且刻意不动 `updated`（那是 safe-restart.sh 的字段，改了会误伤它的语义）。
    """
    meta["hashes_updated_at"] = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    meta["hashes_updated_by"] = why


def abs_key(k: str) -> str:
    """把 meta 里的相对路径键还原成绝对路径。

    2026-11-24 实测的第二个"永久假红"成因：meta 里的键是相对路径（历史 safe-restart.sh 登记时
    传的是相对路径），而 MANAGED 里是绝对路径 ⇒ 同一个文件、同一个哈希，却因键风格不同恒判"被改过"。
    这与台账"severity/priority"同族：同一事实存在两个键，判据读错那个永远是空的。
    """
    p = pathlib.Path(k)
    if p.is_absolute():
        return str(p)
    for base in (ROOT, pathlib.Path.cwd()):
        cand = (base / p)
        if cand.exists():
            return str(cand)
    return k


def rec(kind: str, **kw):
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with open(LEDGER, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"ts": time.time(), "kind": kind, **kw}, ensure_ascii=False) + "\n")


def notify(t: str):
    subprocess.run(["/usr/bin/python3", "/home/cx/dptest/tools/feishu-bridge/send.py", t],
                   capture_output=True, text=True, timeout=60)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--notify", action="store_true")
    ap.add_argument("--auto-restore", action="store_true")
    ap.add_argument("--auto-restore-dry-run", action="store_true",
                    help="只输出回滚计划（含跳过哪些合法改动），不写文件、不重启服务")
    ap.add_argument("--exit-on-findings", action="store_true",
                    help="有 findings 时返回 1（默认 0：保持 timer 现状；CI/演练用此 flag 判红）")
    a = ap.parse_args()
    META.mkdir(parents=True, exist_ok=True)
    GOOD.mkdir(parents=True, exist_ok=True)
    findings = []

    for svc, files in load_managed().items():
        meta_f = META / f"{svc}.json"
        meta = json.loads(meta_f.read_text()) if meta_f.exists() else {}
        good = meta.get("hashes") or {}
        cur = {f: sha(f) for f in files}
        # 首次：建立已知良好
        if not good:
            meta["hashes"] = cur
            stamp(meta, "restart-guard:init")
            meta_f.write_text(json.dumps(meta))
            for f in files:
                try:
                    (GOOD / f"{svc}__{pathlib.Path(f).name}").write_bytes(pathlib.Path(f).read_bytes())
                except Exception:
                    pass
            rec("init", service=svc, hashes=cur, note="首次登记（此后改动必须走 safe-restart）")
            good = cur

        # TSK-DEL-0501 AC6（VP 口径）：meta 的键**必须**是绝对路径，否则**不许拿它做比对**。
        # 拿相对键跟 MANAGED 的绝对键比，必然得出"文件被改过"——那是错误结论，不是检测结果。
        # 所以：发现相对键 ⇒ 报 KEYFORMAT（点名键集合），跳过 bypass 判定，交给人和 safe-restart 去修。
        if good:
            rel_keys = [k for k in good if not os.path.isabs(str(k))]
            if rel_keys:
                findings.append(
                    f"{svc}: KEYFORMAT meta 键不是绝对路径 → {rel_keys[:3]}"
                    f"（不判『文件被绕过』；先用 safe-restart 重新登记基线）")
                rec("keyformat", service=svc, relative_keys=rel_keys,
                    known_keys=sorted(good.keys()), current_keys=sorted(cur.keys()),
                    note="AC6：键不同构不报 bypass，单报 KEYFORMAT；不做比对")
                continue

        # A 绕过闸门检测
        bp_f = META / f"{svc}.bypass.json"
        try:
            bp = json.loads(bp_f.read_text())
        except Exception:
            bp = {}
        if good and cur != good:
            approved = False
            if LEDGER.exists():
                now = time.time()
                for line in LEDGER.read_text(errors="replace").splitlines()[-40:]:
                    try:
                        d = json.loads(line)
                    except Exception:
                        continue
                    if d.get("service") == svc and d.get("kind") == "safe-restart-ok" and now - d.get("ts", 0) < APPROVE_WINDOW_SEC:
                        approved = True
                        break
            if approved:
                # TSK-DEL-0501 AC2（VP 口径）：合法改动必须**重新基线**，否则基线永远停在旧值
                # ⇒ 此后每分钟都判"被绕过"，而且 --auto-restore 会把这次合法修复整份回滚掉。
                # 三件事一起做，缺一件就还是永久假红：①meta ②known-good 副本 ③台账留痕。
                meta["hashes"] = cur
                stamp(meta, "restart-guard:rebaseline")
                meta_f.write_text(json.dumps(meta))
                refreshed = []
                for f in files:
                    try:
                        (GOOD / f"{svc}__{pathlib.Path(f).name}").write_bytes(pathlib.Path(f).read_bytes())
                        refreshed.append(pathlib.Path(f).name)
                    except Exception:
                        pass
                rec("rebaseline", service=svc, hashes=cur, refreshed=refreshed,
                    note="safe-restart 在窗口内 ⇒ 合法改动重新基线（不是绕过）")
                if bp.get("sig"):
                    rec("bypass-resolved", service=svc, cause="rebaseline",
                        count=bp.get("count"), first_ts=bp.get("first_ts"), last_ts=bp.get("last_ts"))
                    try:
                        bp_f.unlink()
                    except Exception:
                        pass
                    bp = {}
                good = cur
            if not approved:
                changed = [f for f in files if good.get(f) != cur.get(f)]
                # TSK-DEL-0501 AC4：同一 (service, 变更集, 当前哈希) 未化解前**只报一次**，
                # 重复只累加计数。原来每分钟一条同内容事件 ⇒ 事件流被稀释，真异常淹在噪音后面。
                sig = hashlib.sha256("|".join(
                    "%s:%s" % (pathlib.Path(f).name, cur.get(f)) for f in sorted(changed)
                ).encode()).hexdigest()[:16]
                repeat = (bp.get("sig") == sig)
                if repeat:
                    bp["count"] = int(bp.get("count") or 0) + 1
                    bp["last_ts"] = time.time()
                    bp_f.write_text(json.dumps(bp))
                else:
                    bp = {"sig": sig, "count": 1, "first_ts": time.time(), "last_ts": time.time(),
                          "changed": [pathlib.Path(f).name for f in changed], "hashes": cur}
                    bp_f.write_text(json.dumps(bp))
                    findings.append(f"{svc}: 文件被绕过 safe-restart 修改 → {[pathlib.Path(x).name for x in changed]}")
                    rec("bypass", service=svc, changed=changed, known=good, current=cur, sig=sig,
                        known_keys=sorted(good.keys()), current_keys=sorted(cur.keys()))
                if a.auto_restore or a.auto_restore_dry_run:
                    # TSK-DEL-0501 AC5：回滚前必须证明"这次改动不是合法重启之后的改动"，
                    # 判据＝变更文件 mtime 与该服务 safe-restart-ok 记录的时刻比对（mtime 不早于记录 ⇒ 合法）。
                    legit = []
                    try:
                        recs = [json.loads(x) for x in LEDGER.read_text(errors="replace").splitlines()[-80:]]
                    except Exception:
                        recs = []
                    oks = [d.get("ts", 0) for d in recs
                           if isinstance(d, dict) and d.get("service") == svc and d.get("kind") == "safe-restart-ok"]
                    plan = []
                    for f in changed:
                        try:
                            mt = pathlib.Path(f).stat().st_mtime
                        except Exception:
                            mt = 0
                        if any(ok >= mt - 5 for ok in oks):
                            legit.append(pathlib.Path(f).name)
                        else:
                            plan.append(pathlib.Path(f).name)
                    if legit:
                        rec("auto-restore-skipped", service=svc, files=legit,
                            reason="改动发生在 safe-restart 之后（合法），不回滚")
                    if a.auto_restore_dry_run:
                        rec("auto-restore-plan", service=svc, would_restore=plan, skipped_legit=legit)
                        print("  [dry-run] %s 会回滚 %s；跳过合法改动 %s" % (svc, plan, legit))
                    else:
                        for f in changed:
                            if pathlib.Path(f).name in legit:
                                continue
                            src = GOOD / f"{svc}__{pathlib.Path(f).name}"
                            if src.exists():
                                pathlib.Path(f).write_bytes(src.read_bytes())
                        if plan:
                            rec("auto-restored", service=svc, files=plan)
                            subprocess.run(["systemctl", "--user", "restart", svc], capture_output=True, timeout=120)

        elif bp.get("sig"):
            # 已经回到已知良好（或重新基线）：未化解的 bypass 收尾一次，之后不再报
            rec("bypass-resolved", service=svc, cause="hash-back-to-good",
                count=bp.get("count"), first_ts=bp.get("first_ts"), last_ts=bp.get("last_ts"))
            try:
                bp_f.unlink()
            except Exception:
                pass

        # B 崩溃重启 / C 掉线
        try:
            n = int(subprocess.run(["systemctl", "--user", "show", "-p", "NRestarts", "--value", svc],
                                   capture_output=True, text=True, timeout=8).stdout.strip() or 0)
            st = subprocess.run(["systemctl", "--user", "is-active", svc],
                                capture_output=True, text=True, timeout=8).stdout.strip()
            prev = meta.get("nrestarts")
            if prev is not None and n > prev:
                findings.append(f"{svc}: 崩溃重启 +{n - prev}（累计 {n}，当前 {st}）")
                rec("crash-restart", service=svc, frm=prev, to=n, active=st)
            if st not in ("active", "activating") and svc not in ONESHOT_OK:
                findings.append(f"{svc}: 未在运行（{st}）")
                rec("down", service=svc, state=st)
            meta["nrestarts"] = n
            meta["state"] = st
        except Exception:
            pass
        meta_f.write_text(json.dumps(meta))

    if findings:
        rec("summary", findings=findings)
        # VP 2026-11-24 04:4x 第 2 条前提：不许只躺在 systemd --failed 列表里。
        # 落系统事件台账 ⇒ cerebellum 以 "system-events.jsonl" 为源 ⇒ 变成一条【小脑】事件。
        try:
            SYS_EVENTS.parent.mkdir(parents=True, exist_ok=True)
            with open(SYS_EVENTS, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"ts": __import__("datetime").datetime.now().isoformat(),
                                     "kind": "restart-guard-bypass", "findings": findings},
                                    ensure_ascii=False) + "\n")
        except Exception:
            pass
        print("=== 重启守卫 ===")
        for x in findings:
            print("  \u26a0\ufe0f " + x)
        # 注意：这里不能再写 import hashlib —— 函数内 import 会把 hashlib 变成局部名，
        # 导致前面用到的模块级 hashlib 变成 UnboundLocalError（2026-11-24 实测踩到）。
        sig = hashlib.sha256("|".join(sorted(findings)).encode()).hexdigest()[:12]
        st = GUARD / "notify-state.json"
        prev = json.loads(st.read_text()) if st.exists() else {}
        now = time.time()
        # HOURLY_CAP：每小时最多 3 条（去重之外的第二道闸，防抖动刷屏 ✗）
        hist = [t for t in (prev.get("hist") or []) if now - t < 3600]
        capped = len(hist) >= 3
        if a.notify and not capped and (prev.get("sig") != sig or now - prev.get("ts", 0) > 6 * 3600):
            notify("\u26a0\ufe0f\u3010\u91cd\u542f\u5b88\u536b\u3011\n" + "\n".join("\u00b7 " + x for x in findings))
            hist.append(now)
            prev = {"sig": sig, "ts": now, "hist": hist}
            rec("notified", sig=sig, sent_this_hour=len(hist))
        else:
            rec("notify-suppressed", sig=sig, capped=capped)
        st.write_text(json.dumps(prev))
    else:
        rec("ok")
        st = GUARD / "notify-state.json"
        if st.exists() and json.loads(st.read_text()).get("sig"):
            st.write_text(json.dumps({"sig": "", "ts": 0}))
    # 2026-11-24 CTO/DP：原先**无论有没有 findings 都 return 0** —— 靠退出码判红的调用方（CI/脚本/timer）
    # 永远看不到"被绕过"。默认保持 0（不动既有 timer 语义），需要机械判红时加 --exit-on-findings。
    return 1 if (findings and a.exit_on_findings) else 0


if __name__ == "__main__":
    raise SystemExit(main())
