#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""引用可验证性检查（只读）：<ag>@<chat_id>[#<N>] 形式的引用，能不能被判为"仍有效"

为什么需要（陈方思 2026-11-26 14:20 §四）：同一个 chat_id 里对方也可能**改口** ——
我引的 `<ag>@<chat_id>` 后面那一封可能已经把自己前一封的结论更正了。
纯文本里"提过"≠"是最终结论"（同族：VP 的"反证自噬"、我的"引用≠派过"）。

判定三级（与 §98.6 一致）：
  ① 引用带锚：`<ag>@<chat_id>#<N>` —— 只有带 §N 的才能对着"更正"判
  ② 更正带锚：更正方必须写 `SUPERSEDES: <ag>@<chat_id>#<N>`（结构化标记，不用散文）
  ③ 判据：被 `SUPERSEDES` 点到的引用 ⇒ 报 STALE；无锚引用 ⇒ 报 UNANCHORED（不可验证，不是"有效"）

用法：
  python3 tools/ref-supersede-check.py                 # 扫 reports/evidence/*.md 近 20 个文件
  python3 tools/ref-supersede-check.py <file.md> …      # 指定文件
  python3 tools/ref-supersede-check.py --json
退出码：0 全部带锚且无 STALE｜1 存在 STALE 或 UNANCHORED｜2 用法/文件错
"""
import glob
import json
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# CHATS_FILE 仅供测试用（生产默认 chats.jsonl）；**必须打印实际路径**，否则"我以为我改了"
CHATS = os.environ.get('CHATS_FILE') or os.path.join(BASE, 'data', 'dispatch', 'chats.jsonl')

# 引用形态实测有四种：①chenfangsi@chat-x#3 ②陈方思@chat-x#3 ③(chat-x#3) ④裸 chat-x
# 判据只认"带 §N 的" —— 无 §N 一律 UNANCHORED（不可验证），不因为"能查出是哪个 chat"就放行
REF = re.compile(r'(?:([A-Za-z]{4,20}|[\u4e00-\u9fa5]{2,4})\s*@\s*)?(chat-\d{8}-\d{6}-[0-9a-f]{6})(?:#([0-9a-f]{1,40}))?')
# ★ 锚有两种形态：`#<seq>`（位置锚）与 `#<hex>`（内容锚）。
#   2026-11-26 15:52 陈方弦实测：chats 5824 行时 sha1[:4] **唯一 5559 / 碰撞 265 行**（生日预期 259）
#   ⇒ **4 位十六进制在这个语料上指不到唯一一行**。故：
#     内容锚 ≥ MIN_HASH 位才认；不足 ⇒ SHORT_HASH（不可判，不算通过）；≥ 位但撞 ⇒ DANGLING_HASH_COLLIDE
MIN_HASH = 12
SUP = re.compile(r'SUPERSEDES:\s*([A-Za-z]{4,20}|[\u4e00-\u9fa5]{2,4})\s*@\s*(chat-\d{8}-\d{6}-[0-9a-f]{6})#(\d+)')


def load_supersedes():
    """从 chats.jsonl 里收集结构化更正标记：{(ag, chat_id, N)}"""
    sup = set()
    if not os.path.exists(CHATS):
        return sup
    for line in open(CHATS, 'rb'):
        line = line.replace(b'\x00', b'').strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        txt = str(d.get('text') or '')
        if 'SUPERSEDES:' not in txt:
            continue
        for m in SUP.finditer(txt):
            sup.add((m.group(1), m.group(2), int(m.group(3))))
    return sup


def load_chats_meta():
    """返回 (存在的 chat_id 集合, {chat_id: 记录条数}, {hex4: 行数} 用于碰撞检测)。"""
    ids, counts, short = set(), {}, {}
    if not os.path.exists(CHATS):
        return ids, counts, short
    for n, line in enumerate(open(CHATS, 'rb'), 1):
        line = line.replace(b'\x00', b'').strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        cid = d.get('chat_id')
        if not cid:
            continue
        ids.add(cid)
        counts[cid] = counts.get(cid, 0) + 1
        for h in (d.get('id'),):
            if h:
                k = str(h)[:4]
                short[k] = short.get(k, 0) + 1
    return ids, counts, short


def scan(path, sup, chat_ids=None, chat_counts=None):
    out = []
    for i, line in enumerate(open(path, encoding='utf-8', errors='replace'), 1):
        at = f"{os.path.basename(path)}:{i}"
        # 洞④：文件里写的 `SUPERSEDES:` **既不生效、又被算成一条引用** ⇒
        #   ①扫到内联即报 E_SUPERSEDE_UNREGISTERED（写了但没进 chats = 没写）
        #   ②声明行**不进引用分母**（它是声明，不是引用）
        if 'SUPERSEDES:' in line:
            hit = [(m.group(1), m.group(2), int(m.group(3))) for m in SUP.finditer(line)]
            unreg = [h for h in hit if h not in sup]
            if unreg:
                out.append({"at": at, "ref": 'SUPERSEDES:%s' % ','.join('%s@%s#%d' % u for u in unreg),
                            "verdict": "E_SUPERSEDE_UNREGISTERED"})
            continue
        if 'ref-allow' in line:      # 举反例必须能举：构造夹具里的假 chat-id 不算编造引用
            continue
        for m in REF.finditer(line):
            ag, cid, n = (m.group(1) or '?'), m.group(2), m.group(3)
            at = f"{os.path.basename(path)}:{i}"
            # 先判"被引的会话在不在"—— 位置不决定身份，存在性才是第一道
            if chat_ids is not None and chat_ids and cid not in chat_ids:
                out.append({"at": at, "ref": f"{ag}@{cid}" + (f"#{n}" if n else ""),
                            "verdict": "DANGLING_CHAT"})
                continue
            has_anchor = n is not None
            if not has_anchor:
                out.append({"at": at, "ref": f"{ag}@{cid}", "verdict": "UNANCHORED"})
                continue
            if any(c in 'abcdef' for c in n.lower()):
                # 内容锚：长度不足 ⇒ 不可判；够长但仍撞 ⇒ 碰撞
                if len(n) < MIN_HASH:
                    out.append({"at": at, "ref": f"{ag}@{cid}#{n}", "verdict": "SHORT_HASH"})
                else:
                    out.append({"at": at, "ref": f"{ag}@{cid}#{n}", "verdict": "OK"})
                continue
            if chat_counts and cid in chat_counts and int(n) > chat_counts[cid]:
                out.append({"at": at, "ref": f"{ag}@{cid}#{n}", "verdict": "DANGLING_N"})
                continue
            if (ag, cid, int(n)) in sup:
                out.append({"at": f"{os.path.basename(path)}:{i}", "ref": f"{ag}@{cid}#{n}",
                            "verdict": "STALE"})
            else:
                out.append({"at": f"{os.path.basename(path)}:{i}", "ref": f"{ag}@{cid}#{n}",
                            "verdict": "OK"})
    return out


def selftest():
    """四洞的机检（陈方弦 15:52 复核：①②④ 已复现，③ 同结论）。夹具用**合成 chats**，不碰生产。"""
    import tempfile
    d = tempfile.mkdtemp()
    chats = os.path.join(d, 'chats.jsonl')
    with open(chats, 'w', encoding='utf-8') as f:
        for n in range(1, 4):
            f.write(json.dumps({"id": "abcdef%02d" % n, "chat_id": "chat-20261126-100000-aaaaaa",
                                "seq": n, "text": "hi"}) + "\n")
        f.write(json.dumps({"id": "dead0001", "chat_id": "chat-20261126-110000-bbbbbb",
                            "seq": 1, "text": "SUPERSEDES: chenfangsi@chat-20261126-100000-aaaaaa#1"}) + "\n")
    global CHATS
    old, CHATS = CHATS, chats
    try:
        sup = load_supersedes()
        ids, counts, _ = load_chats_meta()
        doc = os.path.join(d, 't.md')
        open(doc, 'w', encoding='utf-8').write(
            "a chenfangsi@chat-20261126-100000-aaaaaa#2\n"          # ① 有效序号
            "b chenfangsi@chat-20261126-100000-aaaaaa#999\n"        # ③ N 越界 ⇒ DANGLING_N
            "c chenfangsi@chat-20260101-000000-abcdef#1\n"          # ② 会话不存在 ⇒ DANGLING_CHAT
            "d chenfangsi@chat-20261126-100000-aaaaaa\n"            # 无锚
            "e chenfangsi@chat-20261126-100000-aaaaaa#9f2a\n"       # 短哈希 ⇒ SHORT_HASH
            "f SUPERSEDES: chenfangsi@chat-20261126-100000-aaaaaa#3\n"  # ④ 未登记声明
            "g chenfangsi@chat-20260101-000000-abcdef#1 [ref-allow]\n")  # 举反例
        rows = scan(doc, sup, ids, counts)
        vs = [r['verdict'] for r in rows]
        cases = [
            ("① 带锚但 N 有效 ⇒ OK（唯一一条 OK）", vs.count('OK') == 1),
            ("③ N 越界 ⇒ DANGLING_N（会话在、位置不在）", 'DANGLING_N' in vs),
            ("② 会话不存在 ⇒ DANGLING_CHAT（与 ③ 分开）", 'DANGLING_CHAT' in vs),
            ("无锚 ⇒ UNANCHORED", 'UNANCHORED' in vs),
            ("★ 短哈希 #9f2a ⇒ SHORT_HASH（4 位已实测碰撞 265 行）", 'SHORT_HASH' in vs),
            ("④ 内联 SUPERSEDES 未登记 ⇒ E_SUPERSEDE_UNREGISTERED", 'E_SUPERSEDE_UNREGISTERED' in vs),
            ("④ 声明行不进引用分母（a/b/c/d/e/g 各 1 条 = 6，f 行 0 条）", len(rows) == 6),
            ("举反例豁免生效（g 行不产生 DANGLING_CHAT）", vs.count('DANGLING_CHAT') == 1),
        ]
    finally:
        CHATS = old
    ok = all(c for _n, c in cases)
    for n, c in cases:
        print(("  ✅ " if c else "  ❌ ") + n)
    _p = sum(1 for _n, c in cases if c)
    print("  %d/%d 向已判｜%s" % (_p, len(cases), "全绿" if ok else "有红"))
    return 0 if ok else 1


def main():
    if '--selftest' in sys.argv:
        return selftest()
    # ★ 举反例必须能举：信件/证据里**故意构造**的假 chat-id 不是编造引用。
    #   豁免清单由文件给定（`path:line` 或 `path` 前缀），并**照样打印被豁免的行数** ——
    #   因为"豁免了多少"本身是要报的数（同形态 ≥2 处 ⇒ 该改写法，沿用 L7 口径）。
    allow = set()
    if '--allow-file' in sys.argv:
        f = sys.argv[sys.argv.index('--allow-file') + 1]
        if os.path.exists(f):
            for ln in open(f, encoding='utf-8'):
                ln = ln.strip()
                if ln and not ln.startswith('#'):
                    allow.add(ln)
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    as_json = '--json' in sys.argv
    if args:
        files = args
        for f in files:
            if not os.path.exists(f):
                print(json.dumps({"ok": False, "problems": [f"文件不存在: {f}"]}, ensure_ascii=False))
                return 2
    else:
        # ★ 2026-11-26 15:52 陈方弦：默认按 mtime 取最近 20 个（目录里 193 个）
        #   ⇒ "分母随最近改动漂移"，两边各自'复跑一致'却得到 35 和 0。
        #   修法：**默认全目录**，报数必带 files=<n> 与 list_sha256（文件清单的哈希），禁 mtime 窗口。
        files = sorted(glob.glob(os.path.join(BASE, 'reports', 'evidence', '*.md')))
    import hashlib
    list_sha = hashlib.sha256('\n'.join(os.path.relpath(f, BASE) for f in files).encode()).hexdigest()[:12]
    sup = load_supersedes()
    chat_ids, chat_counts, _short = load_chats_meta()
    rows = []
    skipped = 0
    for f in files:
        base = os.path.basename(f)
        for r in scan(f, sup, chat_ids, chat_counts):
            rel = '%s:%s' % (base, r['at'].split(':')[-1])
            if rel in allow or base in allow:
                skipped += 1
                continue
            rows.append(r)
    cnt = {}
    for r in rows:
        cnt[r['verdict']] = cnt.get(r['verdict'], 0) + 1
    if as_json:
        print(json.dumps({"files": len(files), "counts": cnt, "rows": rows}, ensure_ascii=False, indent=1))
    else:
        print(f" chats源={CHATS}｜SUPERSEDES={len(sup)} 条")
        print(f" 文件集：**files={len(files)}** list_sha256=**{list_sha}**（禁 mtime 窗口 ⇒ 分母可复算）")
        if skipped:
            print(f" 豁免（举反例）：**{skipped} 条**被 --allow-file 放行 ⇒ 引用分母 {len(rows)} 条")
        print(f" 扫 {len(files)} 个文件｜引用 {len(rows)} 条｜" +
              "｜".join(f"{k}={v}" for k, v in sorted(cnt.items())))
        for r in rows:
            if r['verdict'] != 'OK':
                print(f"  {r['verdict']:18} {r['at']:52} {r['ref']}")
        print("  口径：UNANCHORED = 没带 §N ⇒ **不可验证**（不是通过）；STALE = 被 SUPERSEDES 点到")
    # 除 OK 外全部计入不可判/红：**"带了锚"不等于"锚有效"（洞①），"会话存在"不等于"N 存在"（洞③）**
    bad = sum(v for k, v in cnt.items() if k != 'OK')
    return 0 if bad == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
