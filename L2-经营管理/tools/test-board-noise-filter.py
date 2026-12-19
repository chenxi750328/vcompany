#!/usr/bin/env python3
"""board_test_noise_verdict 单测 —— 判"一张卡会不会被当测试卡吞掉"。

为什么要有这份测试：TSK-DEC-0373 在总裁台面上消失了 4 小时，V1 卡、四选项、VP 补全过，
但 API president_items 里没有它，且**任何清单里都没有**。查到底发现是测试噪声门吞的，
而那段判据内联在 1600 行的方法里，除了"上线看卡在不在"没有别的验证手段。
VP 的复算口径：①豁免必须读未截断原文 ②吞卡必须留痕。两条都用样本钉住。

用例（S1..S6）：
  S1 长 note（六要素落 300 字之外）+ note 提到"测试卡" ⇒ 必须保留（0373 的形状）
  S2 title 自带 "e2e test" 且六要素不齐             ⇒ 必须吞掉（那张 e2e 测试卡）
  S3 note 写「陈正齐=test」但六要素齐               ⇒ 必须保留（TSK-DEC-0356 形状，弱词不该杀卡）
  S4 六要素齐但 title 真的写"测试卡…"                ⇒ 保留（正式裁决项豁免优先）
  S5 无 note_full、note 被截断且缺要素 + 含「测试项」⇒ 吞掉，且 missing 要报出来
  S6 普通卡（无任何测试字样）                        ⇒ 保留，drop=False
  S7 豁免位必须与"保留"分开：普通卡保留但 exempt=False（0373 那个 bug 就是混用了这两位）
"""
import json
import os
import sys

sys.path.insert(0, "/home/cx/dptest/reviews-site")
import serve  # noqa: E402  (模块级纯函数，import 无副作用)

SIX = "【问题】x 【背景】x 【描述】x 【根因】x 【措施】x 【决策建议】x"
PADDING = "填" * 300          # 模拟展示截断（note 只留 300 字）
LONG_TAIL = SIX               # 六要素故意放在 300 字之后


def case(name, item, expect_drop, expect_missing=None):
    drop, matched, missing, exempt = serve.board_test_noise_verdict(item)
    ok = drop is expect_drop
    if expect_missing is not None:
        ok = ok and (len(missing) == expect_missing)
    print(("  ✅" if ok else "  ❌"), name,
          "→ drop=%s matched=%r missing=%d exempt=%s" % (drop, matched, len(missing), exempt))
    return ok


def main():
    results = []

    # S1：0373 的形状 —— 原文六要素齐（在 300 字之后），展示 note 已被截断且含「测试卡」
    s1 = {"id": "TSK-DEC-0373", "title": "AG 用您的 token 代签了裁决和答复",
          "note": "【问题】两张卡被判测试卡…", "note_full": "【问题】…" + PADDING + LONG_TAIL}
    results.append(case("S1 长卡原文六要素齐 ⇒ 保留（0373 形状）", s1, False))

    # S2：真测试卡
    s2 = {"id": "RUL-CCB-UNRULED-20261028-175358", "title": "e2e test，请裁。",
          "note": "e2e test"}
    results.append(case("S2 title 含 e2e test 且要素不齐 ⇒ 吞掉", s2, True, 6))

    # S3：弱词不该杀卡（TSK-DEC-0356 形状）
    s3 = {"id": "TSK-DEC-0356", "title": "C5 六要素", "note": "责任席：陈正齐=test\n" + SIX}
    results.append(case("S3 note 含 =test 但要素齐 ⇒ 保留", s3, False))

    # S4：豁免优先于 title 关键词
    s4 = {"id": "TSK-DEC-9001", "title": "测试卡口径要不要统一", "note": SIX}
    results.append(case("S4 正式裁决项豁免优先 ⇒ 保留", s4, False))

    # S5：没有 note_full（老数据）+ 被截断 + 含强特征
    s5 = {"id": "TSK-DEC-9002", "title": "某裁决", "note": "【问题】这是测试项" + PADDING}
    results.append(case("S5 无 note_full、缺要素、含测试项 ⇒ 吞掉并报缺几段", s5, True, 5))

    # S6：普通卡
    s6 = {"id": "TSK-DEC-9003", "title": "路径B 采用哪个方案", "note": "【问题】…"}
    results.append(case("S6 普通卡 ⇒ 保留", s6, False))

    # S7：exempt 是"六要素齐的正式裁决项"，与"没被吞"不是一回事
    d7, m7, miss7, ex7 = serve.board_test_noise_verdict({"id": "TSK-DEC-9004", "title": "普通", "note": "x"})
    ok7 = (d7 is False) and (ex7 is False)
    print(("  ✅" if ok7 else "  ❌"), "S7 普通卡 drop=False 但 exempt=False", "→", (d7, ex7))
    results.append(ok7)

    # S8：恢复卡（restored_orphan）即使六要素齐也不豁免 —— 来源是备份，不是台账
    s8 = {"id": "RUL-CCB-UNRULED-20261028-175358", "title": "某议题", "note": SIX,
          "restored_from_backup": True, "resurfaced_from": "restored_orphan"}
    d8, m8, miss8, ex8 = serve.board_test_noise_verdict(s8)
    ok8 = (d8 is False) and (m8 == "restored_without_ledger") and (ex8 is False)
    print(("  ✅" if ok8 else "  ❌"), "S8 恢复卡失去豁免但仍保留（不替人丢卡）", "→", (d8, m8, ex8))

    # S8b：恢复卡 + 标题像测试 ⇒ 才丢（e2e 那张的形状）
    s8b = {"id": "RUL-CCB-UNRULED-20261028-175358", "title": "e2e test，请裁。", "note": SIX,
           "restored_from_backup": True}
    d8b, m8b, _, ex8b = serve.board_test_noise_verdict(s8b)
    ok8b = (d8b is True) and (m8b == "e2e") and (ex8b is False)
    print(("  ✅" if ok8b else "  ❌"), "S8b 恢复卡且标题像测试 ⇒ 丢", "→", (d8b, m8b))
    results.append(ok8b)
    results.append(ok8)

    # S9：台账来源的正常卡仍可豁免（别把 S8 的规则误伤到它）
    s9 = {"id": "TSK-DEC-0373", "title": "正常卡", "note": SIX}
    d9, _, _, ex9 = serve.board_test_noise_verdict(s9)
    ok9 = (d9 is False) and (ex9 is True)
    print(("  ✅" if ok9 else "  ❌"), "S9 非恢复卡豁免不受影响", "→", (d9, ex9))
    results.append(ok9)

    # S10：作废名单是真源（append-only）—— 能读、坏行不炸、缺文件返回空
    import json as _j, tempfile as _tf, os as _os
    with _tf.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as f:
        f.write(_j.dumps({"id": "X-1", "reason": "synthetic_e2e_test_card"}, ensure_ascii=False) + "\n")
        f.write("{坏行不要炸}\n")
        _tmp = f.name
    m10 = serve.board_void_map(_tmp)
    ok10 = ("X-1" in m10) and (m10["X-1"]["reason"] == "synthetic_e2e_test_card")
    _os.unlink(_tmp)
    m10b = serve.board_void_map("/nonexistent/board-void.jsonl")
    ok10b = (m10b == {})
    ok10 = ok10 and ok10b
    print(("  ✅" if ok10 else "  ❌"), "S10 作废名单可读/坏行不炸/缺文件返回空", "→", list(m10))
    results.append(ok10)

    passed, total = sum(results), len(results)
    verdict = {"verdict": "PASS" if passed == total else "FAIL",
               "ok": passed == total, "passed": passed, "failed": total - passed,
               "suite": "board_test_noise_verdict"}
    print(json.dumps(verdict, ensure_ascii=False))
    return 0 if verdict["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
