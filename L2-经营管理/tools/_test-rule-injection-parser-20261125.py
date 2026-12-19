#!/usr/bin/env python3
"""守则提醒器「解析格式与渲染格式不一致」· 变异自证（2026-11-25 DP）

现场：系统提示报「R-20261212 已批但**未进注入件**…注入件现 0 条」。
实测 `config/rules/ag-rules.md` 第 12 行**就是** R-20261212，注入段共 40 条。
根因：`injected_ids()` 用 `\\*\\*(R-…)\\*\\*`（要求加粗）抓 id，而 rules-render 渲染的是裸列表项
`- R-20261212〔…〕` ⇒ 一个都抓不到 ⇒ 恒返回 [] ⇒ 每条已批守则都被报成「未进注入件」。

判据的解析格式必须与渲染格式对齐 —— 这就是今晚第 N 次「判据比实现旧」。
"""
import importlib.util
import pathlib
import shutil
import sys
import tempfile

ROOT = pathlib.Path("/home/cx/dptest")
spec = importlib.util.spec_from_file_location("nt", str(ROOT / "tools/rules-rework-notify.py"))
nt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(nt)

fails = []


def chk(name, ok, detail=""):
    print(("  ✅ " if ok else "  ❌ ") + name + (("  " + str(detail)) if detail != "" else ""))
    if not ok:
        fails.append(name)


print("【1】生产注入件：必须抓到真实条数，且包含被报「未进注入件」的那一条")
ids = nt.injected_ids()
txt = (ROOT / "config/rules/ag-rules.md").read_text(encoding="utf-8")
seg = txt.split("<!-- REGISTRY-AUTO:BEGIN -->")[-1].split("<!-- REGISTRY-AUTO:END -->")[0]
grep_count = sum(1 for l in seg.splitlines() if l.strip().startswith("- R-"))
chk("TC1 抓到的条数 = 文件里实际的列表项数", len(ids) == grep_count, f"{len(ids)} vs {grep_count}")
chk("TC1 R-20261212 在注入件里（这才是事实）", "R-20261212" in ids, ids[:2])

print("\n【2】负向对照：旧正则（要求加粗）在同一份文件上必须抓到 0 条")
import re
old = re.findall(r"\*\*(R-[0-9A-Za-z-]+)\*\*", seg)
chk("TC2 旧正则抓到 0 条 ⇒ 证明「注入件现 0 条」是解析造成的", len(old) == 0, len(old))

print("\n【3】兼容性：加粗格式也必须能抓到（防止下次渲染改风格又静默归零）")
tmp = pathlib.Path(tempfile.mkdtemp(prefix="ruleinj-"))
(tmp / "config/rules").mkdir(parents=True)
(tmp / "config/rules/ag-rules.md").write_text(
    "头\n<!-- REGISTRY-AUTO:BEGIN -->\n- **R-0001**〔必须〕加粗风格\n- R-0002〔参数〕裸列表风格\n"
    "<!-- REGISTRY-AUTO:END -->\n尾\n", encoding="utf-8")
nt.BASE = str(tmp)
got = nt.injected_ids()
chk("TC3 两种渲染风格都能抓到", got == ["R-0002", "R-0001"] or set(got) == {"R-0001", "R-0002"}, got)

print("\n【4】不误报：文件里没有的 id 不得出现")
chk("TC4 未注入的 id 不在结果里", "R-9999" not in got, got)
(tmp / "config/rules/ag-rules.md").unlink()
chk("TC4 注入件不存在 ⇒ 返回空表而不是抛异常", nt.injected_ids() == [], "ok")
shutil.rmtree(tmp, ignore_errors=True)

print("\n【5】消息层：同一条守则改前报「未进注入件」、改后必须报「已进注入件」")
nt.BASE = str(ROOT)
msg = nt.approved_message("R-20261212", [])
chk("TC5 消息里出现「已进注入件」", "已进注入件" in msg, msg.splitlines()[0][:90])
chk("TC5 且不再出现「未进注入件」", "未进注入件" not in msg, msg.splitlines()[0][:90])
old_msg_would = "未进注入件" if 0 == len(old) else "已进注入件"
chk("TC6 负向对照：旧解析下同一条必报「未进注入件」", old_msg_would == "未进注入件", old_msg_would)

# ═════════ R-20261211 二阶 / 三阶自证（2026-11-25 DP 补）═════════
# 坑：injected_ids() 里的路径是 f"{BASE}/config/rules/ag-rules.md"，且只解析
# REGISTRY-AUTO 标记之间的内容 —— 桩必须改 BASE 并带上标记，否则夹具全落空（首版就栽在这）。

def _judge_with(block_txt, rid="R-20261212"):
    root = pathlib.Path(tempfile.mkdtemp(prefix="inj-"))
    (root / "config/rules").mkdir(parents=True)
    (root / "config/rules/ag-rules.md").write_text(block_txt, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(
        "nt2", str(pathlib.Path("/home/cx/dptest/tools/rules-rework-notify.py")))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.BASE = str(root)                      # ← 关键：改 BASE，不是改 INJECTION_FILE
    return rid in set(mod.injected_ids())


def _wrap(body):
    return ("# 规则\n\n<!-- REGISTRY-AUTO:BEGIN -->\n## 注册表已批准规则\n"
            + body + "<!-- REGISTRY-AUTO:END -->\n")


BASE_T = _wrap("- R-20261212〔必须·全员〕三阶自证必须齐\n- R-20261211〔必须〕规则台账 kind 只三种\n")
E1 = _wrap("- R-20261211〔必须〕规则台账 kind 只三种\n- R-20261212〔必须·全员〕三阶自证必须齐\n")
E2 = _wrap("\n- R-20261212〔必须·全员〕三阶自证必须齐   \n\n- R-20261211〔必须〕规则台账 kind 只三种\n\n")
E3 = _wrap("- **R-20261211**〔必须〕规则台账 kind 只三种\n- R-20261212〔必须·全员〕三阶自证必须齐\n")
NOT_EQUIV = _wrap("- R-20261211〔必须〕规则台账 kind 只三种\n")

print("\n【二阶】等价改动必须「无区分力」（判定不许变）")
base = _judge_with(BASE_T)
chk("S2-a 等价变异 E1（顺序颠倒）⇒ 判定与基线一致", _judge_with(E1) == base, f"{_judge_with(E1)} vs {base}")
chk("S2-b 等价变异 E2（空行/行尾空格）⇒ 判定与基线一致", _judge_with(E2) == base, f"{_judge_with(E2)} vs {base}")
chk("S2-c 等价变异 E3（加粗混排）⇒ 判定与基线一致", _judge_with(E3) == base, f"{_judge_with(E3)} vs {base}")
chk("S2-anchor 锚点：非等价变异（删掉该条）必须改判 ⇒ 判据有区分力",
    _judge_with(NOT_EQUIV) != base, f"删条={_judge_with(NOT_EQUIV)} 基线={base}")


def second_order_proof(forced=None):
    g = forced or _judge_with
    no_discrimination = (g(BASE_T) == g(E1) == g(E2) == g(E3))
    anchor = (g(NOT_EQUIV) != g(BASE_T))
    return {"无区分力": no_discrimination, "锚点": anchor,
            "结论": "二阶成立" if (no_discrimination and anchor) else "二阶失败"}


print("\n【三阶】强制判定出口恒真 / 恒假 ⇒ 二阶自证必须失败")
real = second_order_proof()
chk("S3-a 正常出口：二阶成立", real["结论"] == "二阶成立", real)
ft = second_order_proof(lambda *a, **k: True)
ff = second_order_proof(lambda *a, **k: False)
chk("S3-b 出口恒真 ⇒ 二阶必须失败（锚点崩）", ft["结论"] == "二阶失败" and ft["锚点"] is False, ft)
chk("S3-c 出口恒假 ⇒ 二阶必须失败（连无区分力都是假的）", ff["结论"] == "二阶失败", ff)

print("\n结果：%s（失败 %d 条）" % ("全部通过" if not fails else "有失败: " + ", ".join(fails), len(fails)))
sys.exit(0 if not fails else 1)
