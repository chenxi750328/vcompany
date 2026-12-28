#!/usr/bin/env python3
"""dump-curator.py —— WSL 崩溃转储的保留策略 + 摘要 + 归档（回应总裁 2026-10-07 09:50 的要求）

保留策略（总裁定）：**保留最老的 1 个 + 最新的 2 个**（便于对比差异），其余进入"整理"流程。

整理流程（每一步都可复算，默认 dry-run，`--apply` 才真删）：
  1. 抽取证据包（不读 50GB 正文，只取元数据与同期日志）：文件名/大小/时间、PID 与信号、
     同时间段的内核 panic 文本、Strata 引擎日志片段、MCE 签名扫描
  2. 写摘要 → reports/dump-curation/<dump>.md
  3. 重要性判定：含 MCE / 新签名 / 引擎 abort 新错误 ⇒ important
  4. important 且已配置 NAS ⇒ 复制到 NAS；NAS 未配置或复制失败 ⇒ **保留不删**（标 pending-nas）
  5. 非 important ⇒ 删除，并记账 reports/dump-curation/ledger.jsonl
  6. 有结论时**一条**消息给 陈小九-QWFN（本地模型，省 token）请求 10 行摘要（可选 --notify）

谁来干：机械部分=本脚本（systemd timer 触发）；分析部分=陈小九-QWFN（本地 Strata 模型）；
       总裁只在"NAS 复制失败/发现重要信息"时被通知。
怎么触发：systemd user timer `dump-curator.timer`（每天 03:30 + 开机 15 分钟后补跑）；也可手动。

NAS 配置：~/.config/nas.json 形如
  {"mount": "/mnt/nas/wsl-crashes"}             # 或
  {"smb": "//192.168.1.x/share", "user": "u", "pass": "p", "subdir": "wsl-crashes"}
未配置时不会删任何 important 转储。
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

DUMPS = pathlib.Path("/mnt/h/wsl-crashes")
OUT = pathlib.Path("/home/cx/dptest/reports/dump-curation")
LEDGER = OUT / "ledger.jsonl"
NAS_CONF = pathlib.Path("/home/cx/.config/nas.json")
ENGINE_LOG = pathlib.Path("/home/cx/src/Strata/strata-q2_0.log")
KEEP_OLDEST = 1
KEEP_NEWEST = 2
SIGNATURES = OUT / "signatures.json"          # 已见过的崩溃签名（判断"新签名"）


def ts() -> str:
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def load_json(p: pathlib.Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def nas() -> dict:
    return load_json(NAS_CONF, {})


def ensure_nas_mount(c: dict) -> tuple[bool, str]:
    """确保 NAS 挂载可用；缺失则尝试按 drvfs 自动挂（Z: → /mnt/z）。失败 ⇒ 返回 False（调用方保留转储）"""
    mnt = pathlib.Path(c.get("mount", ""))
    if not c.get("mount"):
        return False, "NAS 未配置（~/.config/nas.json 缺 mount）"
    base = pathlib.Path("/mnt") / (c.get("drive", "Z:").rstrip(":").lower())
    try:
        if not base.exists() or not any(base.iterdir()):
            subprocess.run(["sudo", "-n", "mkdir", "-p", str(base)], capture_output=True)
            subprocess.run(["sudo", "-n", "mount", "-t", "drvfs", c.get("drive", "Z:"), str(base)], capture_output=True)
        mnt.mkdir(parents=True, exist_ok=True)
        probe = mnt / ".curator-probe"
        probe.write_text("ok", encoding="utf-8")
        # ★★ 2026-11-30T04:0x 实测（我自己的判据 C 抓到的）：上面这段只证明「目录能写」，
        #   不证明「它是 NAS」。Z: 没挂上时 /mnt/z 只是一个 root 属主空目录 ⇒ mkdir 会失败（侥幸）；
        #   但只要目标路径**用户可创建**，mkdir 就会"成功"，于是转储被复制到**本地磁盘**却记成「已归档到 NAS」。
        #   ⇒ 必须验它是挂载点：st_dev 与父目录不同（os.path.ismount）。
        if not os.path.ismount(str(mnt)):
            return False, f"NAS 目标不是挂载点（是本地目录，不能当归档）：{mnt}"
        return True, str(mnt)
    except Exception as e:
        return False, f"NAS 不可用：{e}"


def nas_target() -> pathlib.Path | None:
    c = nas()
    if c.get("mount"):
        return pathlib.Path(c["mount"])
    return None


def panic_near(dump_mtime: float) -> str:
    """找时间最近的 kernel-panic 文本（±6 小时）"""
    best, best_dt = None, 1e18
    for f in DUMPS.glob("kernel-panic-*.txt"):
        dt = abs(f.stat().st_mtime - dump_mtime)
        if dt < best_dt:
            best, best_dt = f, dt
    return best.name if best and best_dt < 6 * 3600 else ""


def engine_excerpt(dump_mtime: float, window_s: int = 600) -> list[str]:
    """引擎日志里崩溃前后的片段（按 mtime 无法定位行，改用文件尾与崩溃签名匹配）"""
    if not ENGINE_LOG.exists():
        return []
    lines = ENGINE_LOG.read_text(errors="replace").splitlines()
    hits = [l for l in lines[-4000:] if re.search(r"cudaMalloc|out of memory|abort|ExpertCache|error", l, re.I)]
    return hits[-6:]


def signature(dump: pathlib.Path) -> tuple[str, dict]:
    """崩溃签名：二进制路径 + 信号 + 大小区间（用于判断是否新签名）"""
    name = dump.name
    m = re.search(r"-(?P<sig>\d+)-_(?P<path>.*?)-\d*\.dmp$", name)
    sig = (m.group("sig") if m else "?")
    path = (m.group("path") if m else name).replace("_", "/")
    key = f"{path}|sig={sig}"
    h = hashlib.sha256(key.encode()).hexdigest()[:12]
    return h, {"binary": path, "signal": sig, "key": key}


def build_bundle(dump: pathlib.Path) -> dict:
    st = dump.stat()
    h, sig = signature(dump)
    seen = load_json(SIGNATURES, {})
    is_new = h not in seen
    panic = panic_near(st.st_mtime)
    mce = ""
    if panic:
        p = DUMPS / panic
        try:
            for line in p.read_text(errors="replace").splitlines():
                if "Machine Check Exception" in line:
                    mce = line.strip()[:160]
                    break
        except Exception:
            pass
    # ★★ 2026-11-30T04:0x 事故（我造成的）：同一份转储 **03:30 判 important=True**，
    #   04:03 再判 **important=False** 并被删除 —— 因为 importance 依赖「是不是新签名」，
    #   而 03:30 那次跑已经把签名写进 SIGNATURES ⇒ 第二次就"已见过"⇒ routine ⇒ 删。
    #   ⇒ **重要性不许单调退化**：一旦判过 important，就必须粘住（important_ever）。
    _ever = bool((seen.get(h) or {}).get("important_ever"))
    _imp = bool(mce) or is_new or _ever
    return {
        "name": dump.name, "size_gb": round(st.st_size / 2**30, 1),
        "mtime": datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M"),
        "signature": sig, "signature_hash": h, "new_signature": is_new,
        "panic_file": panic, "mce": mce,
        "engine_excerpt": engine_excerpt(st.st_mtime),
        "important": _imp,
        "important_ever": _imp,
        "importance_reason": ("mce" if mce else ("new_signature" if is_new else
                              ("sticky_important" if _ever else "routine"))),
    }


def write_summary(b: dict) -> pathlib.Path:
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / f"{b['name']}.md"
    lines = [f"# 崩溃转储摘要：{b['name']}", "",
             f"- 大小：{b['size_gb']} GB　时间：{b['mtime']}",
             f"- 崩溃对象：`{b['signature']['binary']}`　信号：{b['signature']['signal']}",
             f"- 签名哈希：`{b['signature_hash']}`（{'**新签名**' if b['new_signature'] else '已见过'}）",
             f"- 同期内核 panic 文本：{b['panic_file'] or '（无）'}",
             f"- MCE 签名：{b['mce'] or '（无）'}", "",
             "## 引擎日志片段", ""]
    lines += [f"```\n{l}\n```" for l in (b["engine_excerpt"] or ["（无匹配）"])]
    lines += ["", f"- 重要性判定：**{'important' if b['important'] else 'routine'}**",
              f"- 生成：{ts()} by dump-curator.py", "",
              "## 待 陈小九-QWFN（本地模型）补充的分析", "",
              "- [ ] 该崩溃是否为已知缺陷的重复？", "- [ ] 是否需要在 NAS 长期保留？", "- [ ] 有无可复现条件？"]
    p.write_text("\n".join(lines), encoding="utf-8")
    return p


def archive_to_nas(dump: pathlib.Path, b: dict) -> tuple[bool, str]:
    ok, detail = ensure_nas_mount(nas())
    if not ok:
        return False, detail
    tgt = nas_target()
    try:
        dst = tgt / dump.name
        if not dst.exists() or dst.stat().st_size != dump.stat().st_size:
            shutil.copyfile(dump, dst)          # 只复制内容：drvfs/SMB 不支持 copy2 的元数据同步
        if dst.stat().st_size != dump.stat().st_size:
            return False, f"归档大小不一致（本地 {dump.stat().st_size} vs NAS {dst.stat().st_size}）"
        return True, str(dst)
    except Exception as e:
        return False, f"复制失败：{e}"


PENDING = OUT / "pending-nas"


def mark_pending(dump: pathlib.Path, reason: str) -> pathlib.Path:
    """NAS 不可用 ⇒ 落一个**机读标记**（不移动、不删除转储）。

    为什么（2026-11-30T04:0x，我实判）：原来只有台账里一句「important 但未归档（保留）」，
    这条状态**不可机读、不可重试、也不带原因分类** —— 「NAS 没配置」「NAS 掉了」「凭据失效」
    在输出里长得一样，处置完全不同（配一下 / 等恢复 / 要密码）。
    ⇒ 标记里必须写 `kind`：unconfigured / unreachable / auth / copy_failed。
    """
    PENDING.mkdir(parents=True, exist_ok=True)
    st = dump.stat()
    rec = {"dump": dump.name, "path": str(dump), "size": st.st_size,
           "mtime": int(st.st_mtime), "reason": reason,
           "kind": classify_nas_failure(reason), "marked_at": ts()}
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", dump.name)[:120] + ".json"
    dst = PENDING / safe
    dst.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    return dst


def classify_nas_failure(reason: str) -> str:
    r = (reason or "").lower()
    if "未配置" in reason or "缺 mount" in reason:
        return "unconfigured"
    if "permission denied" in r or "errno 13" in r:
        return "auth"
    if "断开" in reason or "connection" in r or "unreachable" in r:
        return "unreachable"
    return "copy_failed"


def ledger(rec: dict) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with open(LEDGER, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="真的执行删除/归档（默认 dry-run）")
    ap.add_argument("--notify", action="store_true", help="把摘要请求投给 陈小九-QWFN（一条）")
    ap.add_argument("--retry-nas", action="store_true",
                    help="按 pending-nas 标记重试归档（NAS 恢复后跑这个）；rc=0 全部完成 / 3 仍有未归档")
    a = ap.parse_args()

    OUT.mkdir(parents=True, exist_ok=True)          # 先建产物目录（否则写签名/台账会崩）
    if a.retry_nas:
        return retry_pending(a.apply)
    dumps = sorted(DUMPS.glob("*.dmp"), key=lambda f: f.stat().st_mtime)
    if not dumps:
        print("  无转储文件"); return 0
    keep_idx = set(range(min(KEEP_OLDEST, len(dumps)))) | set(range(max(0, len(dumps) - KEEP_NEWEST), len(dumps)))
    print(f"  转储 {len(dumps)} 个；保留索引 {sorted(keep_idx)}（最老 {KEEP_OLDEST} + 最新 {KEEP_NEWEST}）")
    sigs = load_json(SIGNATURES, {})
    results = []
    for i, d in enumerate(dumps):
        if i in keep_idx:
            print(f"  ✅ 保留 {d.name[:60]}（{d.stat().st_size/2**30:.1f} GB）")
            continue
        b = build_bundle(d)
        md = write_summary(b)
        action = "dry-run"
        if b["important"]:
            ok, detail = archive_to_nas(d, b) if a.apply else (False, "dry-run 未尝试归档")
            if a.apply and ok:
                d.unlink(); action = f"归档后删除 → {detail}"
            else:
                _mk = mark_pending(d, detail)
                action = (f"important 未归档 ⇒ 已标 pending-nas（{classify_nas_failure(detail)}）："
                          f"{detail}｜标记 {_mk.name}")
        else:
            if a.apply:
                d.unlink(); action = "已删除（routine）"
            else:
                action = "待删除（routine，dry-run）"
        _prev = sigs.get(b["signature_hash"]) or {}
        sigs[b["signature_hash"]] = {"binary": b["signature"]["binary"],
                                     "first_seen": _prev.get("first_seen") or ts(), "dump": d.name,
                                     "important_ever": bool(_prev.get("important_ever")) or b["important"],
                                     "importance_reason": b.get("importance_reason")}
        ledger({"ts": ts(), "dump": d.name, "size_gb": b["size_gb"], "important": b["important"],
                "action": action, "summary": str(md), "applied": a.apply})
        print(f"  · {d.name[:60]}: important={b['important']} → {action}")
        results.append({"bundle": b, "action": action, "summary": str(md)})
    SIGNATURES.write_text(json.dumps(sigs, ensure_ascii=False, indent=2), encoding="utf-8")
    if a.notify and results:
        body = "【转储整理】" + f"{len(results)} 个待整理\n" + "\n".join(
            f"· {r['bundle']['name'][:50]} important={r['bundle']['important']} → {r['action']}" for r in results)
        # 2026-11-29 陈小九：原来写死收件人「陈小九-QWFN」，peer-note 按标题匹配到
        # 已归档的 fa35b804，投了 6928 条全部积压。现在 peer-note 会拒绝归档目标，
        # 这里必须容错，否则定时服务每次失败。
        try:
            r = subprocess.run([sys.executable, "/home/cx/dptest/tools/peer-note.py",
                                "--to", "陈小九-CTO/DP（2026-11-19 换代新会话）", "--text", body],
                               capture_output=True, text=True, timeout=90)
            if r.returncode != 0:
                print(f"  ! 通知未送达（rc={r.returncode}）：{(r.stderr or r.stdout or '').strip()[:160]}")
        except Exception as e:
            print(f"  ! 通知异常：{e}")
    return 0


def retry_pending(apply: bool) -> int:
    """NAS 恢复后，按标记重试。不移动源件、成功才删源件与标记。"""
    if not PENDING.is_dir():
        print("  pending-nas 无标记"); return 0
    marks = sorted(PENDING.glob("*.json"))
    if not marks:
        print("  pending-nas 无标记"); return 0
    ok_n = bad_n = 0
    for m in marks:
        try:
            rec = json.loads(m.read_text(encoding="utf-8"))
        except Exception as e:
            print(f"  ❌ 标记读不出 {m.name}：{e}"); bad_n += 1; continue
        d = pathlib.Path(rec.get("path") or "")
        if not d.exists():
            print(f"  ⬜ 源件已不在 {rec.get('dump')}（标记保留待人判）"); bad_n += 1; continue
        ok, detail = ensure_nas_mount(nas())
        if not ok:
            print(f"  ⚠️ NAS 仍不可用（{classify_nas_failure(detail)}）：{detail[:80]}"); return 3
        dst = nas_target() / d.name
        if apply:
            try:
                if not dst.exists() or dst.stat().st_size != d.stat().st_size:
                    shutil.copyfile(d, dst)
                if dst.stat().st_size != d.stat().st_size:
                    raise RuntimeError("大小不一致")
            except Exception as e:
                print(f"  ❌ 归档失败 {d.name[:50]}：{e}"); bad_n += 1; continue
            d.unlink(); m.unlink(); ok_n += 1
            print(f"  ✅ 归档并删除源件：{d.name[:50]} → {dst}")
        else:
            ok_n += 1
            print(f"  · dry-run 可归档：{d.name[:50]} → {dst}")
    print(f"  完成 {ok_n}｜仍欠 {bad_n}")
    return 3 if bad_n else 0


if __name__ == "__main__":
    raise SystemExit(main())
