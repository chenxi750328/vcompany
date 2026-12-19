#!/usr/bin/env python3
"""「目标项不存在」回归（2026-11-27 总裁：「出现过很多次了」）。

被测件：reviews-site/serve.py::_find_pending_item
缺陷：原实现只读 d["items"]，而生成器自 WB-FIX② 起写 president_items ⇒
     所有非 TSK- 卡（RUL-* / WG-* / 老 id）点裁决永远 404，确定性失败。

三阶：
  一阶 正例：真实生产文件里的 RUL-* 卡必须找得到（旧实现为 None）
  二阶 反例：不存在的 id 必须返回 None（防"改成永远能找到"）
  三阶 mutation：把实现改回只读 items，一阶必须变红（证明判据真咬住缺陷）
"""
import importlib.util
import json
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVE = os.path.join(BASE, "reviews-site", "serve.py")
PENDING = os.path.join(BASE, "reviews-site", "data", "pending-rulings.json")


def load_serve():
    spec = importlib.util.spec_from_file_location("reviews_serve_test", SERVE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def real_doc():
    return json.load(open(PENDING, encoding="utf-8"))


def main():
    fails = []

    m = load_serve()
    d = real_doc()
    # 挑一张真实的非 TSK- 卡（生产文件当前一定有 RUL-*）
    rid = next((x.get("id") for x in (d.get("president_items") or [])
                if isinstance(x, dict) and str(x.get("id", "")).startswith("RUL-")), None)
    if not rid:
        fails.append("一阶：生产文件里找不到任何 RUL-* 卡，判据无法成立（先查数据）")
        rid = "RUL-PLACEHOLDER-00000000-000000"

    got = m._find_pending_item(d, rid)
    ok1 = isinstance(got, dict) and str(got.get("id")) == rid
    print(f"{'✅' if ok1 else '❌'} 一阶 真实 RUL 卡可定位 id={rid} found={bool(got)}")
    if not ok1:
        fails.append("一阶：president_items 里的卡找不到")

    # 一阶补：TSK- 卡同样要找得到（两类卡走同一查找）
    tid = next((x.get("id") for x in (d.get("president_items") or [])
                if isinstance(x, dict) and str(x.get("id", "")).startswith("TSK-")), None)
    if tid:
        ok1b = isinstance(m._find_pending_item(d, tid), dict)
        print(f"{'✅' if ok1b else '❌'} 一阶 TSK 卡可定位 id={tid}")
        if not ok1b:
            fails.append("一阶：TSK 卡找不到")

    # 二阶 反例
    ok2 = m._find_pending_item(d, "RUL-DOES-NOT-EXIST-00000000-000000") is None
    print(f"{'✅' if ok2 else '❌'} 二阶 不存在的 id 返回 None")
    if not ok2:
        fails.append("二阶：不存在的 id 竟然找到了（判据被改成永远成立）")

    # 二阶补：旧 schema（只有 items 键）仍要兼容
    old = {"items": [{"id": "RUL-LEGACY-1"}]}
    ok2b = isinstance(m._find_pending_item(old, "RUL-LEGACY-1"), dict)
    print(f"{'✅' if ok2b else '❌'} 二阶 旧 schema items[] 兼容")
    if not ok2b:
        fails.append("二阶：旧 schema 不兼容")

    # 三阶 mutation：把实现换成"只读 items"
    src = open(SERVE, encoding="utf-8").read()
    start = src.index("def _find_pending_item(")
    end = src.index("    def _post_ruling_choice(self):")
    bad_body = '''def _find_pending_item(d, rid):
    items = d.get("items") if isinstance(d, dict) else None
    if isinstance(items, dict):
        return items.get(rid)
    if isinstance(items, list):
        return next((x for x in items if str(x.get("id")) == rid), None)
    return None


'''
    mutant_src = src[:start] + bad_body + src[end:]
    tmp = os.path.join("/tmp", "_mutant_serve_%d.py" % os.getpid())
    open(tmp, "w", encoding="utf-8").write(mutant_src)
    spec = importlib.util.spec_from_file_location("reviews_serve_mutant", tmp)
    mut = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mut)
    ok3 = mut._find_pending_item(d, rid) is None
    print(f"{'✅' if ok3 else '❌'} 三阶 mutation 回退到只读 items ⇒ 一阶复发（found=None）")
    if not ok3:
        fails.append("三阶：mutation 没有让一阶变红 ⇒ 判据没咬住缺陷")
    os.unlink(tmp)

    print()
    if fails:
        print(f"结果：{len(fails)} 条红")
        for f in fails:
            print("  -", f)
        return 1
    print("结果：全部通过（4 断言 + 1 mutation）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
