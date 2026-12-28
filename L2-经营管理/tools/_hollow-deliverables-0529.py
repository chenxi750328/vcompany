#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEC-0529 二阶自证（R-20261211）：挖空 → 必须变红 → 还原 → 必须回绿。

**为什么改成临时树（陈正齐 2026-11-25 二轮复核 ⑤）**
原版原地改 `tools/task-update.py`（主工作树、全席位共享）。窗口期内 28/29/30/31 四条护栏
对所有会话静默关闭；且 `finally` 恢复会连别人并发写进同一文件的内容一起擦掉——即便最后
sha256 报「与挖空前一致」。⇒ 现在一律在 `tempfile.mkdtemp()` 里的 **tools/ 副本**上挖空，
主工作树只读：跑前跑后对主树文件算 sha256，**变了就必须报错退出**（不许说成通过）。

**相对导入为什么不再破**：拷的是整个 `tools/`（顶层文件），被测代码 `__file__` 落在副本里，
`sys.path.insert(0, dirname(__file__))` 与测试的 `ROOT=dirname(dirname(__file__))` 都指向副本，
所以「拷到 /tmp 就假红」这条旧顾虑在整目录拷贝 + ROOT 由 `__file__` 推导之后不成立（实测 16/16 绿）。

三阶：① 基线在副本里必须全绿（否则环境不可信，先修环境，不许拿红当自证）
      ② 每个变体必须**至少一条预期断言**变红，且红的那条正是被挖空护栏对应的用例
      ③ 主树 sha256 前后必须逐字节相同；任一变体的挖空串若找不到 ⇒ 挖空不成立，报错退出

**唯一可定位（陈正齐 四维标准 ④，二轮复核 B2）**：变体声明「必须仍绿」的用例若也红了，
说明这个变体证明不了它想证明的事（红可能是别的护栏的代偿），驱动自己报错。
实测红图（2026-11-26T02:14 一轮）：
  V1 → T3 T5 T6 T7a T7b T8 T9 T10（拒绝动作没了，审计行也就没写，T9/T10 连带红）
  V2 → T12a T12b
  V3 → T9 T10 T11 T14（整块审计没了 ⇒ 成功路径与失败态一起消失）
  V4 → **只有 T14**，T11 仍绿 ⇒ exit 32 的上报本身有牙，不是靠 V3 蹭出来的
用法：python3 tools/_hollow-deliverables-0529.py   （rc=0 = 三阶全过）
"""
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))          # <主树>/tools
MAIN_TU = os.path.join(HERE, "task-update.py")             # 只读，绝不被本脚本改写

# 挖空只改副本；这些大目录/缓存不拷（被测代码不需要）
SKIP_DIRS = {"feishu-bridge", "ui-test", "browserctl", "cog-tr2", "cog-tr3",
             "lrt-e2e", "__pycache__", ".git"}

# (变体名, [(原文, 挖空后), ...], [预期必须出现在 FAIL 里的用例号], [必须仍绿的用例号])
# 第 4 列是「唯一可定位」判据（陈正齐 四维标准 ④）：挖 A 的护栏不许把 B 一起打红，
# 否则红了也说明不了是 A 的牙——红了可能是 B 的代偿。空列表 = 本变体不设此约束。
VARIANTS = [
    ("V1 挖空三条护栏的拒绝动作（28/29/30/31）",
     [("            sys.exit(28)", "            pass"),
      ("            sys.exit(30)", "            pass"),
      ("            sys.exit(29)", "            pass"),
      ("                sys.exit(31)", "                pass")],
     ["T3", "T5", "T6", "T7a", "T7b", "T8"],
     []),
    ("V2 挖空 C1–C5 探针的写后镜像",
     [('                _probe["deliverables"] = list(new_row.get("deliverables") or [])',
       "                pass")],
     ["T12"],
     []),
    ("V3 挖空历史条目 + 整块审计（成功路径与失败态一起没了）",
     [("    if _dl_audit:\n        _hist", "    if False:\n        _hist"),
      ("    if _dl_audit:\n        _audit_path", "    if False:\n        _audit_path")],
     ["T9", "T10", "T11", "T14"],
     []),
    # exit 32 的失败态自证：只摘掉「审计写失败要当场喊」这一条上报（sys.exit(32) → pass），
    # 审计成功路径原封不动。V3 把整块 `if _dl_audit` 都挖了，T14 红只能证明「审计这块被拆了」，
    # 证明不了「失败态上报本身有牙」——陈正齐 二轮复核 B2 指的就是这个：靠 V3 覆盖 exit 32
    # 等于失败态仍只能靠人读代码相信。故本变体必须 T14 红、且 T11（审计行照写）仍绿。
    ("V4 只摘审计失败态的上报（成功路径保留）",
     [("            sys.exit(32)", "            pass")],
     ["T14"],
     ["T11"]),
]


def build_tree():
    """把主树的 tools/ 顶层文件拷到临时目录（不含大子目录/缓存）。"""
    root = tempfile.mkdtemp(prefix="hollow0529-")
    dst = os.path.join(root, "tools")
    os.makedirs(dst)
    for name in sorted(os.listdir(HERE)):
        src = os.path.join(HERE, name)
        if name in SKIP_DIRS or os.path.isdir(src):
            continue
        shutil.copy2(src, os.path.join(dst, name))
    return root


def run_suite(root):
    r = subprocess.run([sys.executable, os.path.join(root, "tools", "_test-deliverables-0529.py")],
                       capture_output=True, text=True, cwd=root)
    fails = [l.strip() for l in r.stdout.splitlines() if l.strip().startswith("FAIL")]
    return r.returncode, fails


def fail_ids(text):
    return [m.group(1) for m in re.finditer(r"FAIL\s+(T\d+[ab]?)", text)]


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def main():
    h_before = sha(MAIN_TU)
    mtime_before = os.stat(MAIN_TU).st_mtime_ns
    pristine = open(MAIN_TU, encoding="utf-8").read()

    root = build_tree()
    tu = os.path.join(root, "tools", "task-update.py")
    print("副本树：%s" % root)
    print("主树被测件（只读）：%s" % MAIN_TU)

    rc0, fails0 = run_suite(root)
    ok = True
    print("\n③ 基线（副本，未挖空）：rc=%d，FAIL=%d" % (rc0, len(fails0)))
    if rc0 != 0 or fails0:
        print("  ✗ 基线不绿 ⇒ 环境不可信，先修环境（不许拿红当自证）")
        for f in fails0:
            print("    " + f)
        ok = False

    for name, subs, expect, must_green in VARIANTS:
        text = pristine
        miss = []
        for old, new in subs:
            if old not in text:
                miss.append(old.splitlines()[0].strip())
                continue
            text = text.replace(old, new, 1)
        if miss:
            print("\n%s\n  ✗ 挖空不成立：模式未命中 %s ⇒ 驱动自己必须报错" % (name, miss))
            ok = False
            continue
        with open(tu, "w", encoding="utf-8") as f:
            f.write(text)
        rc, fails = run_suite(root)
        _ids = fail_ids("\n".join(fails))
        hit = [e for e in expect if any(i == e or i.startswith(e) for i in _ids)]
        # 反例分支：预期红一条都没红 ⇒ 必须报错，不许说成通过
        good = rc != 0 and hit
        print("\n%s：rc=%d，红的用例 %d 条 %s" % (name, rc, len(fails), fail_ids("\n".join(fails))))
        for f in fails:
            print("    " + f)
        print("  %s 预期红：%s" % ("✓" if good else "✗", ", ".join(expect)))
        if not good:
            print("  ✗ 挖空后没红（或红的不是被打的那条）⇒ 套件对该护栏没有牙")
        ok = ok and good
        # 鉴别力（可定位）分支：本变体声明「必须仍绿」的用例红了 ⇒ 红不是唯一指向被打的那条，
        # 该变体证明不了它想证明的事，驱动必须自己报错，不许把「多红了几条」当成更强的证据。
        broke = [g for g in must_green if any(i == g or i.startswith(g) for i in _ids)]
        if broke:
            print("  ✗ 越界变红：本变体声明必须仍绿的 %s 也红了 ⇒ 红不唯一，该变体不成立" % broke)
            ok = False
        elif must_green:
            print("  ✓ 隔离成立：%s 仍绿 ⇒ 红只指向 %s" % (", ".join(must_green), ", ".join(expect)))
        # 还原副本（不是主树）
        with open(tu, "w", encoding="utf-8") as f:
            f.write(pristine)

    rc1, fails1 = run_suite(root)
    print("\n③ 还原副本后：rc=%d，FAIL=%d ⇒ %s" % (rc1, len(fails1), "回绿" if rc1 == 0 else "仍红"))
    ok = ok and rc1 == 0

    h_after = sha(MAIN_TU)
    mtime_after = os.stat(MAIN_TU).st_mtime_ns
    print("\n③ 主树未被触碰：sha256 %s（前后%s），mtime %s（前后%s）"
          % (h_before[:16], "一致" if h_before == h_after else "不一致",
             mtime_before, "一致" if mtime_before == mtime_after else "不一致"))
    if h_before != h_after or mtime_before != mtime_after:
        print("  ✗ 主树被测件被改动了 ⇒ 这正是禁止原地挖空的理由，本脚本必须报错")
        ok = False

    shutil.rmtree(root, ignore_errors=True)
    print("\n%s" % ("三阶全过（基线绿 · %d 个变体各自变红且红得可定位 · 主树零改动）" % len(VARIANTS)
                    if ok else "三阶未过"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
