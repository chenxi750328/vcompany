#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check-node.py — 结构化验交付件（不绑任何人/模板的写法）

判据类型：
  md_section  : 存在匹配 heading_re 的小节，且其下条目数 ≥ min_items，每条含 item_fields 里所有字段词
  codes       : 全文可解析出 ≥min 个匹配 pattern 的码，且每个码在文中出现处附近有 min_context 字符说明
  must_contain: 纯字符串（保留给"必须有这一行原文"的强约束，慎用）

用法：python3 tools/flow-sim/check-node.py <node_id> <deliverable_path>
退出码：0 全过 / 1 有未过项 / 2 参数错
"""
import json, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RULES = json.load(open(os.path.join(ROOT, "data/workflow/sim/node_rules_structural.json"), encoding="utf-8"))

def sections(body):
    """返回 [(level, title, start, end)]"""
    lines = body.split("\n"); out = []; stack = []
    for i, ln in enumerate(lines):
        m = re.match(r"^(#{1,6})\s+(.*)$", ln)
        if m: out.append((len(m.group(1)), m.group(2).strip(), i))
    res = []
    for k, (lvl, title, i) in enumerate(out):
        end = len(lines)
        for lvl2, _, i2 in out[k+1:]:
            if lvl2 <= lvl: end = i2; break
        res.append((lvl, title, i, end))
    return lines, res

def run_rule(lines, secs, rule, path=None):
    kind = rule.get("kind")
    body = "\n".join(lines)
    if kind == "must_contain":
        miss = [x for x in rule["must_contain"] if x not in body]
        return (not miss), (f"缺 {miss}" if miss else "")
    if kind == "contains_any":
        # 语义是「或」不是「与」：结论写「通过」还是「PASS」都算，别逼作者猜判据口味
        hit = [x for x in rule["any"] if x in body]
        return bool(hit), ("" if hit else f"这些都没出现：{rule['any']}")
    if kind == "section_contains":
        # 小节级「取值必须是什么」：评审结论必须写 PASS —— 写 REJECT 就该红
        rx = re.compile(rule["heading_re"])
        hit = [x for x in secs if rx.search(x[1])]
        if not hit: return False, f"找不到匹配 /{rule['heading_re']}/ 的小节"
        lvl, title, st, en = hit[0]
        inner_lines = lines[st+1:en]
        # ★ 只取「第一行非空结论行」。注意 inner 必须是行列表：
        #   第一版写成 next(x for x in inner ...) 而 inner 是字符串 ⇒ 逐字符迭代，
        #   结论行 "PASS（…）" 被读成 "P"，把合格件判红（当场被 N6 复算揭穿）。
        first = next((x.strip() for x in inner_lines if x.strip()), "")
        ok = [w for w in rule["any"] if w in first]
        if not ok:
            return False, f"结论行不是 {'/'.join(rule['any'])}（原文：{first[:40]}）"
        return True, f"结论行 = {ok[0]}"
    if kind == "md_section":
        rx = re.compile(rule["heading_re"])
        hit = [s for s in secs if rx.search(s[1])]
        if not hit: return False, f"找不到匹配 /{rule['heading_re']}/ 的小节"
        lvl, title, st, en = hit[0]
        inner = lines[st+1:en]
        # ★ 2026-12-02 18:0x 现场抓到的判据自身缺陷：正则只认 `- * | ###`，**不认有序列表 `1.`**
        #   ⇒ N9 的 release.md 写了 3 条编号变更记录，被判「条目 1 < 2」连红三次。
        #   这是"判据把合格件判红"，比"把坏件判绿"更常见也更伤人（作者会去改本来对的东西）。
        items = [l for l in inner if re.match(r"^\s*(#{3,6}\s+|[-*]\s+|\d+[.)]\s+|\|)", l)]
        if not items:
            # 无项目符号也认：每个非空行就是一条（三行三条链不能被算成 1 条）；
            # 单行结论（「PASS」「v0.1.0」）自然就是 1 条。
            items = [x for x in inner if x.strip()]
        if len(items) < rule.get("min_items", 1):
            return False, f"小节「{title}」条目 {len(items)} < {rule.get('min_items',1)}"
        need_any = rule.get("item_fields_any") or []
        for group in need_any:
            if not any(w in "\n".join(inner) for w in group):
                return False, f"小节「{title}」缺 {'/'.join(group)} 其一"
        need = rule.get("item_fields") or []
        if need:
            missing_fields = [f for f in need if f not in "\n".join(inner)]
            if missing_fields: return False, f"小节「{title}」缺字段词 {missing_fields}"
        return True, f"小节「{title}」条目 {len(items)}"
    if kind == "json_fields":
        # 交付件是 JSON（如 CI 状态）：按字段值判，不靠字符串匹配
        try:
            d = json.load(open(path, encoding="utf-8")) if path else {}
        except Exception as e:
            return False, f"JSON 解析失败：{e}"
        bad = []
        for k, want in (rule.get("fields") or {}).items():
            got = d.get(k)
            if got != want:
                bad.append(f"{k}={got!r}≠{want!r}")
        if bad:
            return False, "字段不符：" + "，".join(bad)
        return True, f"JSON 字段全符（{len(rule.get('fields') or {})} 项）"

    if kind == "codes":
        rx = re.compile(rule["pattern"])
        found = sorted(set(rx.findall(body)))
        if len(found) < rule.get("min", 1):
            return False, f"码 {len(found)} 个 < {rule.get('min',1)}（找到 {found[:5]}）"
        thin = [c for c in found if len(body.split(c, 1)[1][:rule.get("min_context", 40)]) < rule.get("min_context", 40)]
        return (not thin), (f"码 {len(found)} 个，说明过短 {thin[:3]}" if thin else f"码 {len(found)} 个")
    if kind == "run_ok":
        # 只查"有没有 assert 字样"是假判据：文件自测跑不起来照样能过（本轮实测：
        # 自测 rc=1 的 impl.py 被 4 条文本判据判成"通过"，而评审席驳回才是对的）。
        # 这里真跑一遍，退出码非 0 就是红。
        import subprocess as _sp
        _dir = os.path.dirname(os.path.abspath(path)) if path else os.getcwd()
        _cmd = (rule.get("cmd") or "python3 {file}").replace("{file}", os.path.basename(path))
        try:
            _r = _sp.run(["bash", "-lc", _cmd], cwd=_dir, capture_output=True, text=True,
                         timeout=rule.get("timeout", 120))
            _rc = _r.returncode
            _tail = ((_r.stdout or "") + (_r.stderr or "")).strip().splitlines()[-2:]
        except Exception as _e:
            _rc, _tail = 99, [repr(_e)[:120]]
        if _rc == 0:
            return True, f"实跑 `{_cmd}` rc=0"
        return False, f"实跑 `{_cmd}` rc={_rc}：" + " ".join(_tail)[:160]

    return False, f"未知判据类型 {kind}"

def main():
    if len(sys.argv) != 3: print("用法: check-node.py <node_id> <path>"); sys.exit(2)
    node, path = sys.argv[1], sys.argv[2]
    rules = RULES.get(node)
    if not rules: print(f"域=node {node} 无结构判据定义"); sys.exit(2)
    body = open(path, encoding="utf-8").read()
    lines, secs = sections(body)
    bad = []
    print(f"域=node-{node} 交付件={os.path.basename(os.path.dirname(path))}/{os.path.basename(path)} 字节={len(body.encode())}")
    for r in rules:
        ok, msg = run_rule(lines, secs, r, path)
        print(f"  {'✓' if ok else '✗'} {r['id']}: {msg}")
        if not ok: bad.append(r["id"])
    print(f"坏项={len(bad)} 判定={'通过' if not bad else '不通过'}")
    sys.exit(0 if not bad else 1)

if __name__ == "__main__":
    main()
