#!/usr/bin/env python3
# tools/session-preset-bind.py — 会话↔分身 preset 绑定（机械化，替代"记得选对模式"）
#
# 背景（2026-11-21，总裁质问「L2 多 role 又没落地」）：
#   clones.json 有 session_roles、dsh-preset-*-<clone> 也生成了，
#   但会话是按席位 preset（vcompany-chenxiaojiu）开的 ⇒ 注入的是 VP 画像，分身行缺席。
#   实测：466 个会话里 346 个挂席位级 preset。
#
# 用法：
#   --for <clone_id>   打印该分身应当使用的 preset（有分身级用分身级，否则回退席位级并告警）
#   --audit            审计全部会话：clone↔preset 是否匹配，输出不匹配清单
#   --audit --json     同上，机器可读
#
# 判据：按 clones.json 的 sid_current/sid_history 反查 clone_id，再比 session 头的 agentPreset。
import argparse, glob, json, os, subprocess, sys

CLONES = "/home/cx/dptest/config/agnet/clones.json"
PROFILE = os.path.expanduser("~/.dsh-02/profiles/web")
SESSIONS = os.path.expanduser("~/.dsh-02/sessions/--home-cx-dptest--")
SEAT = "chenxiaojiu"


def load():
    return json.load(open(CLONES, encoding="utf-8"))


def preset_installed(pid):
    return os.path.isdir(os.path.join(PROFILE, "node_modules/@vcompany", "dsh-preset-" + pid))


def preset_for(clone_id):
    """分身级 preset 优先。
    - clone 就是席位本身（单实例席，如 chenzhengqi/chenfangxian）⇒ 席位 preset 即正确，不告警。
    - 多分身席位（main/QWFN/DP/QWFN2 同属 chenxiaojiu）⇒ 必须有分身级 preset，否则告警。"""
    cand = "vcompany-%s-%s" % (SEAT, clone_id.lower())
    if preset_installed(cand):
        return cand, None
    seat = "vcompany-%s" % SEAT
    if clone_id == SEAT:
        return seat, None
    try:
        c = next(x for x in load()["clones"] if x.get("clone_id") == clone_id)
        single = c.get("seat") == clone_id or c.get("instance_of") == clone_id
    except StopIteration:
        single = False
    if single:
        own = "vcompany-%s" % clone_id
        if preset_installed(own):
            return own, None
    return seat, "no clone preset for %s → fallback %s（注入的是席位画像，分身行缺席）" % (clone_id, seat)


def sid_index():
    idx = {}
    for c in load()["clones"]:
        if c.get("sid_current"):
            idx[c["sid_current"]] = c["clone_id"]
        for h in c.get("sid_history") or []:
            idx.setdefault(h.get("sid"), c["clone_id"])
    return idx


def session_preset(path):
    try:
        p = subprocess.run(["zstdcat", path], capture_output=True, text=True, timeout=90)
        first = p.stdout.split("\n", 1)[0]
        return json.loads(first).get("agentPreset")
    except Exception:
        return None


def audit(as_json=False):
    idx = sid_index()
    rows = []
    for f in glob.glob(os.path.join(SESSIONS, "*", "session.v4.jsonl.zstd")):
        d = os.path.basename(os.path.dirname(f))
        sid = d if d.startswith("session-") else "session-" + d
        clone = idx.get(sid)
        preset = session_preset(f)
        rows.append({"sid": sid, "clone": clone, "preset": preset,
                     "size_kb": os.path.getsize(f) // 1024})
    bound = [r for r in rows if r["clone"]]
    mism = []
    for r in bound:
        want, warn = preset_for(r["clone"])
        if r["preset"] != want:
            mism.append({**r, "want": want, "warn": warn})
    out = {"total": len(rows), "bound": len(bound), "mismatch": len(mism),
           "mismatch_detail": mism}
    if as_json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0
    print("会话总数 %d ｜ 已登记分身 %d ｜ preset 不匹配 %d" % (len(rows), len(bound), len(mism)))
    from collections import Counter
    c = Counter((r["clone"], r["preset"]) for r in mism)
    for (clone, preset), n in c.most_common(12):
        print("  %-14s preset=%-42s %d 个会话" % (clone, preset, n))
    print("\n修法：新建/重建会话时用  --preset $(python3 tools/session-preset-bind.py --for <clone_id>)")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--for", dest="clone", default=None)
    ap.add_argument("--audit", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.clone:
        pid, warn = preset_for(a.clone)
        print(pid)
        if warn:
            print("WARN: " + warn, file=sys.stderr)
        return 0
    if a.audit:
        return audit(a.json)
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
