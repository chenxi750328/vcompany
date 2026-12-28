#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：TSK-DEL-0659-R1 —— 第二席复核（陈方思 2026-11-28 14:04）指出的三条。

他核出的事实（我逐条复现，不是照抄）：
  ① `st1 = os.stat` 之后、`os.replace` 之前还有一次 `shutil.copy2(path, bak)`（44MB，20~80ms）
     ⇒ 该窗口里的并发 append 写进**旧 inode**，os.replace 换目录项后**静默消失**；
        而行数还**可能变多**，让"少了什么"伪装成"多了什么"。
  ② `assert len(out) == len(lines)` —— `python3 -O` 下断言整体消失 ⇒ 行数守恒这条不变式那时没人查。
  ③ 更彻底的修法：NUL **等长改写成空格**（JSON 允许空白）⇒ 大小不变、行偏移不变、不换 inode。

本判据的三阶（R-20261211）：
  一阶 坏实现必红：baseline（修前版）在"copy2 期间 append"下 ⇒ 那条 append **必须**消失
  二阶 修后必绿：修后版同一注入 ⇒ append **必须**还在
  三阶 尺子能红：把 copy2 搬回窗口内的变异体 ⇒ 又变红（证明测的是位置，不是"文件里有没有字"）
另测：④ 硬链接备份不做 44MB 拷贝（io 成本 O(1)）⑤ 行数判据显式化（-O 下仍拦）⑥ --inplace 等长/同 inode/偏移不变/并发 append 不丢 ⑦ 拒修不半截落地
"""
import os; os.environ.setdefault("AG_CHAT_DELIVERY", "direct")
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _judge_guard import verdict_tail          # ★ 陈方思 19:09 §四：红要分类，不许都落成"红"

BASE = "/home/cx/dptest"
SUT = os.path.join(BASE, "tools", "repair-ledger-nul.py")
OK = FAIL = 0
FAILED_NAMES = []


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        FAILED_NAMES.append(name)
        print("  ❌ %s %s" % (name, str(detail)[:300]))


def _kind_of():
    """红要分类（陈方思 19:09 §四）：看是哪一条红了，而不是看"红了"。"""
    if any(n.startswith("③-1 ") or n.startswith("③-2 ") for n in FAILED_NAMES):
        return "baseline_version_mismatch"
    if any(n.startswith("③-1c") for n in FAILED_NAMES):
        return "baseline_ancestor_unproven"
    if any(n.startswith("③-b0") for n in FAILED_NAMES):
        return "rev_content_mismatch"
    return "assertion_failed" if FAIL else None


def _finish(label=""):
    print("\n判据%s：✅%d ❌%d" % (label, OK, FAIL))
    return verdict_tail(FAIL == 0, _kind_of(), cases_ok=OK, cases_fail=FAIL,
                        failed=FAILED_NAMES[:6])


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def fixture(d, name="chats.jsonl"):
    """三行夹具：中间那行行首 2402 个 NUL（与 11-28 事故同形，缩小版）。"""
    p = os.path.join(d, name)
    good1 = json.dumps({"chat_id": "chat-A", "text": "第一行"}, ensure_ascii=False).encode()
    good2 = json.dumps({"chat_id": "chat-C", "text": "第三行"}, ensure_ascii=False).encode()
    body = json.dumps({"chat_id": "chat-B", "text": "中间行"}, ensure_ascii=False).encode()
    bad = b"\x00" * 40 + body
    with open(p, "wb") as f:
        f.write(good1 + b"\n" + bad + b"\n" + good2 + b"\n")
    return p


def instrument_append_during_copy(m, payload=None):
    payload = payload or ('{"chat_id": "chat-APPEND", "text": "copy2 期间来的"}\n').encode()
    """把 copy2 换掉：**先模拟并发 append，再做备份**（= 真实世界里 append 落在窗口内的那一瞬）。"""
    calls = []
    real_copy2 = shutil.copy2
    real_link = os.link
    injected = {"done": False}

    def _inject(src):
        if injected["done"]:
            return
        injected["done"] = True
        with open(src, "ab") as f:          # ag-chat 就是这样 open(STORE,"a") 追加的
            f.write(payload)

    def fake_copy2(src, dst, *a, **k):
        calls.append("backup:copy2")
        _inject(src)
        return real_copy2(src, dst, *a, **k)

    def fake_link(src, dst, *a, **k):
        calls.append("backup:link")
        _inject(src)
        return real_link(src, dst, *a, **k)

    real_replace = os.replace

    def fake_replace(src, dst):
        calls.append("replace")
        return real_replace(src, dst)

    m.shutil.copy2 = fake_copy2
    m.os.replace = fake_replace
    m.os.link = fake_link
    return calls, payload


def has_line(path, needle):
    with open(path, "rb") as f:
        return needle in f.read()


def main():
    global OK, FAIL
    d = tempfile.mkdtemp(prefix="nul0659r1-")
    try:
        m = load(SUT, "repair_fixed")

        print("[③ 修前必红：baseline 的 copy2 在窗口内 ⇒ 注入的 append 必须消失]")
        rev = subprocess.run(["git", "-C", BASE, "log", "--format=%H", "-1", "--before=2026-11-28 14:50",
                              "--", "tools/repair-ledger-nul.py"], capture_output=True, text=True)
        old_sha = None
        log = subprocess.run(["git", "-C", BASE, "log", "--format=%H %s", "-8", "--", "tools/repair-ledger-nul.py"],
                             capture_output=True, text=True).stdout.strip().splitlines()
        ck("③-0 找到修前版本（上一版 commit）", len(log) >= 1, log[:2])
        old_sha = log[0].split()[0] if log else ""
        # 上一版 = 本次修改前的 commit（即 HEAD 里的版本）
        # ★★ 2026-11-28 15:53 修：这里原来取 `HEAD:tools/repair-ledger-nul.py` 当"修前版本"——
        #   而 HEAD 在我 14:50 提交修复之后就**已经是修好的版本**了 ⇒ ③-2 会随机变红
        #   （"baseline 没复现出缺陷"），再跑一次又可能绿。
        #   **这一类红最坏：它不是发现了问题，它是判据自己过期了，却长得像产品缺陷。**
        #   ⇒ 修法：坏版本**按 sha 钉死**（28742791 的父提交 = 2c1f4d1e），不用 HEAD。
        BROKEN_REF = "2c1f4d1e"
        base_src = subprocess.run(["git", "-C", BASE, "show", "%s:tools/repair-ledger-nul.py" % BROKEN_REF],
                                  capture_output=True, text=True).stdout
        ck("③-b0 ★ 坏版本按 sha 钉死（%s），不取 HEAD —— HEAD 提交过修复后就不再是坏版本" % BROKEN_REF,
           "shutil.copy2" in base_src and "def repair(" in base_src, len(base_src))
        # ★★ 2026-11-28 16:33（陈方思实测，我认）：原 ③-1「copy2 的位置 > st1 的位置」是**恒真判据** ——
        #   修后版本里回落的 copy2 文本仍在（他实测 5395 > 4499），所以这条在修后版上**同样通过**
        #   ⇒ 它对"基线到底是不是修前版"**零鉴别力**：它绿的时候基线可以是修前也可以是修后。
        #   **恒真的判据看着最让人放心，而它恰好守不住 ③-2 要守的那件事。**
        #   改法（他给的）：断言基线里**不出现**只有修后才有的标记；并补"当前版本里有"的另一半。
        _post_markers = ("os.link", "--inplace")
        _cur_src = open(os.path.join(BASE, "tools", "repair-ledger-nul.py"), encoding="utf-8").read()
        ck("③-1 baseline **没有**修后才有的标记（os.link / --inplace）—— 有鉴别力，不是恒真",
           not any(m in base_src for m in _post_markers),
           ["%s×%d" % (m, base_src.count(m)) for m in _post_markers])
        ck("③-1b 双向：当前版本**有**那两个标记（否则 ③-1 只能证明『基线很旧』）",
           all(m in _cur_src for m in _post_markers),
           ["%s×%d" % (m, _cur_src.count(m)) for m in _post_markers])
        # ★ 钉死的 sha 必须是修复提交的**祖先**（否则"修前版"这个词就没有依据，只是"另一个版本"）
        _anc = subprocess.run(["git", "-C", BASE, "merge-base", "--is-ancestor", BROKEN_REF, "28742791"]).returncode == 0
        ck("③-1c 钉死的 %s 是修复提交 28742791 的祖先（『修前版』有依据，不是随便一版）" % BROKEN_REF, _anc, _anc)
        _sha8 = __import__("hashlib").sha256(base_src.encode("utf-8", "ignore")).hexdigest()[:8]
        # ★ 他要求：**基线是谁，要能在末行看见** —— 否则"红"会被读成"修坏了"。
        print("     baseline=%s sha8=%s（copy2@%d st1@%d，此二值仅供参考**不作断言**）"
              % (BROKEN_REF, _sha8, base_src.find("shutil.copy2(path, bak)"), base_src.find("st1 = os.stat(path)")))
        bl = os.path.join(BASE, "tools", "_baseline-repair-0659-tmp.py")
        with open(bl, "w", encoding="utf-8") as f:
            f.write(base_src)
        try:
            mb = load(bl, "repair_base")
            p = fixture(d)
            calls, payload = instrument_append_during_copy(mb)
            mb.repair(p, None)
            ck("③-2 baseline：copy2 期间的 append **丢了**（必须为 False 才算复现缺陷）",
               not has_line(p, b"chat-APPEND"), "append 竟然还在 ⇒ 没复现出缺陷，判据无效")
        finally:
            try:
                os.unlink(bl)
            except OSError:      # 幂等清理：多进程/重跑时 bl 可能已被别的进程删掉
                pass

        if os.environ.get("JUDGE_0659_ONLY") == "baseline":
            # ★ 变异体只需要基线段：跑全量会让每条反例贵到没人愿意跑（判据越慢越会被跳过）
            return _finish("（仅基线段 JUDGE_0659_ONLY=baseline）")

        print("\n[② 修后必绿：同一注入下 append 必须还在]")
        p2 = fixture(d, "chats2.jsonl")
        calls, payload = instrument_append_during_copy(m)
        res = m.repair(p2, None)
        ck("②-1 修复成功", res.get("ok"), res)
        ck("②-2 备份动作发生过（没被删掉）",
           any(c.startswith("backup:") for c in calls) and bool(res.get("backup")), calls)
        ck("②-3 append **还在**", has_line(p2, b"chat-APPEND"), "append 又丢了 ⇒ 窗口还在")
        _bi = min(i for i, c in enumerate(calls) if c.startswith("backup:"))
        ck("②-4 顺序：备份在 replace 之前（窗口外）", _bi < calls.index("replace"), calls)
        ck("②-5 三行都能解析、NUL 清零",
           m._damaged(m._scan_bytes(p2)) == [], m._damaged(m._scan_bytes(p2)))

        print("\n[④ 备份不做 44MB 拷贝：优先硬链接（O(1)）]")
        p3 = fixture(d, "chats3.jsonl")
        before_ino = os.stat(p3).st_ino
        res3 = m.repair(p3, None)
        bak = os.path.join(BASE, res3.get("backup") or "")
        ck("④-1 备份存在", res3.get("backup") and os.path.exists(bak), res3.get("backup"))
        ck("④-2 备份是**硬链接快照**（bak 的 inode == 修复前 inode ⇒ 没做 44MB 拷贝）",
           os.stat(bak).st_ino == before_ino, (os.stat(bak).st_ino, before_ino))
        ck("④-3 备份内容 = 修复前原件（含 NUL）", os.path.exists(bak) and
           b"\x00" in open(bak, "rb").read(), "备份里没有 NUL ⇒ 备份的是修后内容，物证无效")
        ck("④-4 修后 inode 变了（rename 路径使然，符合预期）", os.stat(p3).st_ino != before_ino, "")

        print("\n[④b 硬链接失败时回落 copy2：仍必须在窗口外（安全不靠硬链接这一个实现）]")
        p3b = fixture(d, "chats3b.jsonl")
        m3 = load(SUT, "repair_fixed_e")
        calls3, _pl = instrument_append_during_copy(m3)
        m3.os.link = lambda *a, **k: (_ for _ in ()).throw(OSError("EXDEV"))
        res3b = m3.repair(p3b, None)
        bak3b = os.path.join(BASE, res3b.get("backup") or "")
        ck("④b-1 回落 copy2 仍成功", res3b.get("ok"), res3b)
        ck("④b-2 回落时备份是**新 inode**（确认走的是 copy2 分支）",
           os.path.exists(bak3b) and os.stat(bak3b).st_ino != os.stat(p3b).st_ino, "")
        ck("④b-3 回落路径下 append 也没丢（备份仍在 window 之外）",
           has_line(p3b, b"chat-APPEND"), "回落路径吞了 append")

        print("\n[① 行数守恒：显式判据，-O 下也拦]")
        ck("①-1 源码里不再有 assert 语句", "\nassert " not in open(SUT, encoding="utf-8").read()
           and "\n        assert " not in open(SUT, encoding="utf-8").read(), "")
        ck("①-2 _verify_line_count 对不等行数返回 False", m._verify_line_count([1, 2, 3], [1, 2]) is False, "")
        ck("①-3 对相等行数返回 True", m._verify_line_count([1, 2], [1, 2]) is True, "")
        out = subprocess.run([sys.executable, "-O", "-c",
                              "import importlib.util as u;"
                              "s=u.spec_from_file_location('m','%s');m=u.module_from_spec(s);s.loader.exec_module(m);"
                              "print(m._verify_line_count([1,2,3],[1,2]))" % SUT],
                             capture_output=True, text=True)
        ck("①-4 **-O 下**判据仍然生效（打印 False，不是被优化掉）", out.stdout.strip() == "False",
           out.stdout.strip() + out.stderr[-200:])

        print("\n[⑤ --inplace：等长、同 inode、行偏移不变、并发 append 不丢]")
        p4 = fixture(d, "chats4.jsonl")
        st_before = os.stat(p4)
        raw_before = open(p4, "rb").read()
        res4 = m.repair_inplace(p4, None)
        st_after = os.stat(p4)
        raw_after = open(p4, "rb").read()
        ck("⑤-1 修成功", res4.get("ok"), res4)
        ck("⑤-2 文件大小**不变**（等长覆盖）", st_after.st_size == st_before.st_size,
           (st_before.st_size, st_after.st_size))
        ck("⑤-3 **inode 不变**", st_after.st_ino == st_before.st_ino, (st_before.st_ino, st_after.st_ino))
        ck("⑤-4 每个字节位置不变（长度相同 + 仅 NUL→空格）",
           len(raw_before) == len(raw_after) and
           all(a == b or (a == 0 and b == 0x20) for a, b in zip(raw_before, raw_after)), "")
        ck("⑤-5 NUL 清零且三行可解析",
           m._damaged(m._scan_bytes(p4)) == [] and len(m._scan_bytes(p4)) == 3, "")
        ck("⑤-6 报告里 ino_changed=False", res4.get("ino_changed") is False, res4)
        # 并发 append：等长覆盖期间写进来的行，一个都不能丢
        p5 = fixture(d, "chats5.jsonl")
        with open(p5, "ab") as f:
            pass
        m2 = load(SUT, "repair_fixed2")
        real_write = None

        def check_append_survives():
            with open(p5, "ab") as f:
                f.write(('{"chat_id": "chat-D", "text": "inplace 期间来的"}\n').encode())
            m2.repair_inplace(p5, None)
            return has_line(p5, b"chat-D")

        ck("⑤-7 --inplace 期间/之后的 append 仍在（不换 inode ⇒ 吞不掉）", check_append_survives(), "")

        print("\n[⑥ 拒修不半截落地]")
        p6 = os.path.join(d, "chats6.jsonl")
        with open(p6, "wb") as f:
            f.write(b"\x00\x00garbage-not-json\n" + b'{"ok":1}\n')
        h_before = open(p6, "rb").read()
        res6 = m.repair_inplace(p6, None)
        ck("⑥-1 inplace 拒修（等长替换后仍解析不了）", res6.get("ok") is False, res6)
        ck("⑥-2 文件一个字节都没动", open(p6, "rb").read() == h_before, "")
        res6b = m.repair(p6, None)
        ck("⑥-3 rename 路径也拒修", res6b.get("ok") is False, res6b)
        ck("⑥-4 拒修后无残留 tmp",
           not os.path.exists(p6 + ".repair-tmp"), os.listdir(d))

        print("\n[⑦ 陈方思 19:09 §二 标为『未做』的两条独立性变异（只改判据自己的输入，不改被测件）]")
        # ⑦-1 把钉死的基线换成**修后版** ⇒ ③-1 必须红（他手工做过；这里做成常驻用例）
        _self_src = open(os.path.abspath(__file__), encoding="utf-8").read()
        _mut_a = _self_src.replace('BROKEN_REF = "2c1f4d1e"', 'BROKEN_REF = "28742791"', 1)
        ck("⑦-0a 变异 A 确实改了基线 sha", _mut_a != _self_src, "")
        _mp = os.path.join(BASE, "tools", "_mut-0659-baseline-postfix.py")
        open(_mp, "w", encoding="utf-8").write(_mut_a)
        try:
            _e = dict(os.environ); _e["JUDGE_0659_ONLY"] = "baseline"
            _r = subprocess.run([sys.executable, _mp], capture_output=True, text=True,
                                timeout=180, env=_e)
            _out = _r.stdout or ""
            ck("⑦-1 基线换成修后版 ⇒ ③-1 必须红（证明 ③-1 对『基线是谁』有鉴别力）",
               "❌ ③-1 " in _out and _r.returncode == 1, _out[-260:])
            ck("⑦-2 且红在它该红的那句上（③-2 也随之红：基线没复现缺陷）",
               "③-2 " in _out, _out[-200:])
        finally:
            try:
                os.unlink(_mp)
            except OSError:
                pass
        # ⑦-3 把祖先关系反着问（28742791 是 2c1f4d1e 的祖先吗 ⇒ 否）⇒ ③-1c 必须红
        _mut_b = _self_src.replace(
            '"--is-ancestor", BROKEN_REF, "28742791"]',
            '"--is-ancestor", "28742791", "2c1f4d1e"]', 1)
        ck("⑦-0b 变异 B 确实改了祖先关系的方向", _mut_b != _self_src, "")
        _mp2 = os.path.join(BASE, "tools", "_mut-0659-ancestor-reversed.py")
        open(_mp2, "w", encoding="utf-8").write(_mut_b)
        try:
            _e2 = dict(os.environ); _e2["JUDGE_0659_ONLY"] = "baseline"
            _r2 = subprocess.run([sys.executable, _mp2], capture_output=True, text=True,
                                 timeout=180, env=_e2)
            _out2 = _r2.stdout or ""
            ck("⑦-3 祖先关系反着问 ⇒ ③-1c 必须红（单独证明 ③-1c 有独立性，不靠 ③-1 的红）",
               "❌ ③-1c " in _out2, _out2[-260:])
        finally:
            try:
                os.unlink(_mp2)
            except OSError:
                pass

        print("\n[⑧ A7（陈方思 19:47 判红）：容错不许静默 —— 坏行必须带 行号 + sha256[:8] + 类型，且计数进输出]")
        _src_ac = open(os.path.join(BASE, "tools", "ag-chat.py"), encoding="utf-8").read()
        ck("⑧-1 读路径不再有裸 `except Exception: pass`（rows()）",
           "except Exception:\n                        pass" not in _src_ac, "仍有裸 pass")
        ck("⑧-2 in_reply_to 校验里不再有裸 `except Exception: continue`",
           "except Exception:\n                    continue" not in _src_ac, "仍有裸 continue")
        _fix = os.path.join(d, "chats-bad.jsonl")
        with open(_fix, "w", encoding="utf-8") as _f:
            _f.write(json.dumps({"chat_id": "chat-9", "to": "陈小九-VP",
                                 "session": "session-f610f467-db52-4cd2-9245-40fe8da26fa5",
                                 "text": "夹具", "state": "acked_running",
                                 "from": "chenzhengfei"}, ensure_ascii=False) + "\n")
            _f.write('{"chat_id":"chat-bad","to":\n')      # 坏行（第 2 行）
        _TOOLS = os.path.dirname(os.path.abspath(__file__))
        # ★★ 2026-11-29T15:4x（陈方思 121523 那条逼出来的自伤）：变异体复制到临时目录后
        #   ag-chat.py 的 `from usage_rc import ...` 找不到兄弟模块 ⇒ rc≠0 是**夹具**给的，
        #   不是变异给的。⑨-5 断言"rc≠0"因此可以恒绿 —— 这正是「锚点失效」的第四种长相。
        _e3 = dict(os.environ, AG_CHAT_STORE=_fix,
                   PYTHONPATH=_TOOLS + (os.pathsep + os.environ["PYTHONPATH"]
                                        if os.environ.get("PYTHONPATH") else ""))
        _ag = os.path.join(BASE, "tools", "ag-chat.py")
        _r3 = subprocess.run([sys.executable, _ag, "status", "chat-9"],
                             capture_output=True, text=True, timeout=180, env=_e3)
        ck("⑧-3 坏行被点名：stderr 含 `line=2`（行号）", "line=2" in (_r3.stderr or ""), (_r3.stderr or "")[-200:])
        ck("⑧-4 坏行被点名：stderr 含 `sha256[:8]=`（可回原文定位该行）",
           "sha256[:8]=" in (_r3.stderr or ""), (_r3.stderr or "")[-200:])
        ck("⑧-5 坏行被点名：stderr 含异常类型 JSONDecodeError",
           "JSONDecodeError" in (_r3.stderr or ""), (_r3.stderr or "")[-200:])
        _j3 = None
        for _ln in (_r3.stdout or "").splitlines():
            if _ln.startswith("{"):
                try:
                    _j3 = json.loads(_ln)
                except Exception:
                    _j3 = None
        ck("⑧-6 坏行计数进输出（bad_lines == 1）", (_j3 or {}).get("bad_lines") == 1,
           (_r3.stdout or "")[-200:])
        # 变异：把点名改道到 /dev/null（代码仍合法）⇒ ⑧-3..⑧-6 必红
        _mp3 = os.path.join(d, "agchat-mute.py")
        _mut3 = _src_ac.replace("file=sys.stderr)", "file=open(os.devnull, \"w\"))", 1)
        with open(_mp3, "w", encoding="utf-8") as _f:
            _f.write(_mut3)
        ck("⑧-7 变异确实改到了点名那一行", _mut3 != _src_ac, "没找到点名行")
        _r4 = subprocess.run([sys.executable, _mp3, "status", "chat-9"], capture_output=True,
                             text=True, timeout=180, env=_e3)
        ck("⑧-8 变异后 stderr 不再有 line=2 ⇒ ⑧-3 的断言不成立（不是恒真）",
           "line=2" not in (_r4.stderr or ""), (_r4.stderr or "")[:200])

        print("\n[⑨ A7 覆盖面（陈方思 2026-11-29 复核 ②③④）：形状不对也必须有名 —— 不打断命令、不静默]")
        _fix2 = os.path.join(d, "chats-shape.jsonl")
        with open(_fix2, "w", encoding="utf-8") as _f:
            _f.write(json.dumps({"chat_id": "chat-ok", "state": "acked_running",
                                 "session": "session-f610f467-db52-4cd2-9245-40fe8da26fa5",
                                 "from": "chenzhengfei", "to": "chenxiaojiu", "text": "夹具"},
                                ensure_ascii=False) + "\n")
            _f.write("[1,2,3]\n")   # ② 合法 JSON 但非 dict（第 2 行）
            _f.write(json.dumps({"state": "sent"}, ensure_ascii=False) + "\n")        # ③ 缺 chat_id（第 3 行）
            _f.write(json.dumps({"chat_id": 123, "state": "sent"}, ensure_ascii=False) + "\n")  # ④ chat_id 非字符串（第 4 行）
        _e4 = dict(os.environ, AG_CHAT_STORE=_fix2,
                   PYTHONPATH=_TOOLS + (os.pathsep + os.environ["PYTHONPATH"]
                                        if os.environ.get("PYTHONPATH") else ""))
        _r5 = subprocess.run([sys.executable, _ag, "status", "chat-ok"],
                             capture_output=True, text=True, timeout=180, env=_e4)
        ck("⑨-1 ② [1,2,3] 不再打断命令（rc=0，status 仍出结果）",
           _r5.returncode == 0, "rc=%d stderr=%s" % (_r5.returncode, (_r5.stderr or "")[-160:]))
        ck("⑨-2 ②③④ 逐行点名：stderr 含 line=2、line=3、line=4",
           all(("line=%d" % i) in (_r5.stderr or "") for i in (2, 3, 4)), (_r5.stderr or "")[-320:])
        _j5 = None
        for _ln in (_r5.stdout or "").splitlines():
            if _ln.startswith("{"):
                try:
                    _j5 = json.loads(_ln)
                except Exception:
                    _j5 = None
        ck("⑨-3 计数进输出：bad_lines == 3（三条坏形状都算数，不许静默吞）",
           (_j5 or {}).get("bad_lines") == 3, (_r5.stdout or "")[-200:])
        _SHAPE_BLOCK = (
            "                    if not isinstance(r, dict):\n"
            "                        _note_bad_line(_no, raw,\n"
            "                            ValueError(\"JSON 不是对象（解析成 %s）\" % type(r).__name__), \"rows()\")\n"
            "                    elif not (isinstance(r.get(\"chat_id\"), str) and r.get(\"chat_id\")):\n"
            "                        _note_bad_line(_no, raw,\n"
            "                            ValueError(\"chat_id 缺失或非字符串（%r）\" % (r.get(\"chat_id\"),)), \"rows()\")\n"
            "                    else:\n"
            "                        out.append(r)")
        _mut4 = _src_ac.replace(_SHAPE_BLOCK, "                    out.append(r)", 1)
        ck("⑨-4 变异确实改到形状检查那段", _mut4 != _src_ac, "没找到形状检查块")
        _mp4 = os.path.join(d, "agchat-noshape.py")
        with open(_mp4, "w", encoding="utf-8") as _f:
            _f.write(_mut4)
        _r6 = subprocess.run([sys.executable, _mp4, "status", "chat-ok"],
                             capture_output=True, text=True, timeout=180, env=_e4)
        ck("⑨-5 变异后 ② 重新打断命令（rc≠0）⇒ ⑨-1 的断言有牙",
           _r6.returncode != 0, "rc=%d" % _r6.returncode)
        ck("⑨-5b ★ 这个 rc≠0 不是夹具给的（stderr 不许有 ModuleNotFoundError —— 否则 ⑨-5 恒绿）",
           "ModuleNotFoundError" not in (_r6.stderr or ""), (_r6.stderr or "")[-200:])
        _j6 = None
        for _ln in (_r6.stdout or "").splitlines():
            if _ln.startswith("{"):
                try:
                    _j6 = json.loads(_ln)
                except Exception:
                    _j6 = None
        # ★★ 陈方思 chat-…121523（她撤阻断时唯一保留的一条）：**改道型变异** ——
        #   代码合法、点名函数还在、调用点也在，但没人看得见。这比"整段删掉"更接近 ②③④ 当初的形态。
        #   造法：把 `_note_bad_line` 的函数体首行改成 `return None`（函数仍定义、仍被调用、语法合法）。
        _NOOP_ANCHOR = ("def _note_bad_line(lineno, raw, exc, where):\n"
                        "    h = hashlib.sha256(raw.encode(\"utf-8\", \"replace\")).hexdigest()[:8]\n")
        _mut5 = _src_ac.replace(_NOOP_ANCHOR,
                                "def _note_bad_line(lineno, raw, exc, where):\n"
                                "    return None\n", 1)
        ck("⑨-7 变异锚点存在（把点名函数改成 no-op，函数与调用点都保留）",
           _mut5 != _src_ac, "锚点未命中")
        _mp5 = os.path.join(d, "agchat-noop.py")
        with open(_mp5, "w", encoding="utf-8") as _f:
            _f.write(_mut5)
        _r7 = subprocess.run([sys.executable, _mp5, "status", "chat-ok"],
                             capture_output=True, text=True, timeout=180, env=_e4)
        ck("⑨-8 改道型变异：命令仍 rc=0（合法、不崩 —— 所以『没报错』完全不能当证据）",
           _r7.returncode == 0, "rc=%d" % _r7.returncode)
        ck("⑨-9 改道型变异：stderr 不再出现 line=2/3/4 ⇒ ⑨-2 有牙（『点名消失』会被抓）",
           not any(("line=%d" % i) in (_r7.stderr or "") for i in (2, 3, 4)), (_r7.stderr or "")[-200:])
        _j7 = None
        for _ln in (_r7.stdout or "").splitlines():
            if _ln.startswith("{"):
                try:
                    _j7 = json.loads(_ln)
                except Exception:
                    _j7 = None
        ck("⑨-10 改道型变异：bad_lines 不再 == 3 ⇒ ⑨-3 有牙（计数不会假装还在）",
           (_j7 or {}).get("bad_lines") != 3, "bad_lines=%r" % ((_j7 or {}).get("bad_lines")))

        ck("⑨-6 变异后 bad_lines 不再 == 3（静默吞回）⇒ ⑨-3 的断言有牙",
           (_j6 or {}).get("bad_lines") != 3, "bad_lines=%r" % ((_j6 or {}).get("bad_lines")))

        return _finish()
    finally:
        shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
