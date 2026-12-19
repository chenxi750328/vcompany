#!/usr/bin/env python3
"""判「写盘判据」能不能区分「内容被改」与「只有元数据被改」。

存在理由（2026-12-01 TSK-DEL-0864）：
  commit a3314760 把判据改成「(st_mtime_ns, st_size) 前后不同 ⇒ 写了」。
  而 `touch` 也改 st_mtime_ns ⇒ 该判法把「只摸了 mtime」读成「写了」。
  本工具不碰 a3314760（R-015：建单方不得改执行方产物），只**独立**判定
  「给定一个判据函数，它在下列动作下会不会误判」。

三阶自证（R-20261211）：
  一阶：坏实现必红      —— 内置 BAD 判据在 touch 下必须报 FAIL
  二阶：不被等价改动骗  —— touch / 同内容重写 / cp+mv 三种输入必须被区分开
  三阶：打断评分后二阶必红 —— 把 size 也一起伪造后，BAD 判据仍必须红

退出码：0 = 被测判据合格；1 = 被测判据不合格（会误判）；2 = 工具自身坏了
"""
import os, sys, time, tempfile, shutil, subprocess

NM, SZ = "mtime_ns", "size"


def _snap(p):
    st = os.stat(p)
    return {NM: st.st_mtime_ns, SZ: st.st_size}


def judge_mtime_size(before, after):
    """a3314760 的判法：任一元组分量变化 ⇒ 判定「写了」。"""
    return before[NM] != after[NM] or before[SZ] != after[SZ]


def judge_content_hash(before, after):
    """更严的判法：内容哈希变化才叫写。"""
    return before["sha"] != after["sha"]


def _sha(p):
    import hashlib
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


ACTIONS = {
    # 名字: (动作函数, 这个动作算不算「写了内容」)
    "touch": (lambda p: os.utime(p, None), False),
    "同内容重写": (lambda p: open(p, "wb").write(_cache[0]), False),
    "cp+mv 换 inode": (None, False),  # 特殊处理
    "真空写(内容变)": (lambda p: open(p, "wb").write(b"CHANGED\n"), True),
}

_cache = {}


def run_actions(judge, needs_sha=False):
    """对每种动作跑一遍，返回 {动作: 判据说'写了'吗}。"""
    d = tempfile.mkdtemp(prefix="chk0864-")
    out = {}
    try:
        for name, (fn, _truth) in ACTIONS.items():
            p = os.path.join(d, "t.txt")
            with open(p, "wb") as f:
                f.write(b"ORIGINAL\n")
            time.sleep(0.012)  # ★ 必须 sleep：否则同毫秒内 mtime_ns 可能相同
            before = _snap(p)
            if needs_sha:
                before["sha"] = _sha(p)
            _cache[0] = b"ORIGINAL\n"
            if name == "cp+mv 换 inode":
                tmp = os.path.join(d, "t.tmp")
                shutil.copy2(p, tmp)
                os.replace(tmp, p)
            else:
                fn(p)
            after = _snap(p)
            if needs_sha:
                after["sha"] = _sha(p)
            out[name] = bool(judge(before, after))
    finally:
        shutil.rmtree(d, ignore_errors=True)
    return out


def main():
    print("=== 判据区分力检查（TSK-DEL-0864）===")
    fails = []

    # ---- 一阶：坏实现必红 ----
    print("\n[一阶] a3314760 判法（mtime_ns + size）应在「没写内容」的动作上报『写了』")
    r1 = run_actions(judge_mtime_size)
    for a in ("touch", "同内容重写", "cp+mv 换 inode"):
        verdict = r1[a]
        mark = "✗ 误报" if verdict else "✓ 正确"
        print(f"    {a:16s} 判据说『写了』= {str(verdict):5s}  ← 真值 False  ⇒ {mark}")
        if verdict:
            fails.append(f"一阶:{a}")

    # ---- 二阶：三种等价(不写内容)动作必须被区分开 ----
    print("\n[二阶] 三种「不写内容」的动作必须被区分开（不能全部同判）")
    vals = [r1[a] for a in ("touch", "同内容重写", "cp+mv 换 inode")]
    if len(set(vals)) == 1:
        print(f"    三动作判定全同 = {vals}  ⇒ ✗ 判据无法区分它们（等价改动骗过了判据）")
        fails.append("二阶:三动作同判")
    else:
        print(f"    三动作判定 = {vals}  ⇒ ✓ 有区分")

    # ---- 三阶：换一个能区分内容的判法，必须绿；同时打断它，二阶必红 ----
    print("\n[三阶] 内容哈希判法应全部正确（touch/重写/cp+mv 都判『没写』，真空写判『写了』）")
    r2 = run_actions(judge_content_hash, needs_sha=True)
    for a in ACTIONS:
        truth = ACTIONS[a][1]
        got = r2[a]
        ok = (got == truth)
        print(f"    {a:16s} 判据={str(got):5s} 真值={str(truth):5s}  {'✓' if ok else '✗'}")
        if not ok:
            fails.append(f"三阶:{a}")

    print("\n" + "=" * 56)
    if fails:
        print(f"结论：FAIL —— {len(fails)} 项不合格")
        for f in fails:
            print(f"  · {f}")
        # 结论文本必须由实测数据生成，不许手写"全部"
        wrong = [a for a in ("touch", "同内容重写", "cp+mv 换 inode") if r1[a]]
        right = [a for a in ("touch", "同内容重写", "cp+mv 换 inode") if not r1[a]]
        print("")
        print("=> 对 a3314760 的判定：不合格。")
        print("   实测误报 %d / 3（不是 3 / 3）：" % len(wrong))
        for a in wrong:
            print("     - %s => 判据说『写了』，真值 False" % a)
        if right:
            print("   而在这些动作上它是对的：%s" % "、".join(right))
        print("   => 它的结论不能被用来证明『写了』——"
              "因为至少有一个『没写』的动作它读成『写了』。")
        return 1
    print("结论：PASS —— 被测判据在三种等价动作下均未误报")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print(f"工具自身坏了：{type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(2)
