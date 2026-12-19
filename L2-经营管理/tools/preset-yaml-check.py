#!/usr/bin/env python3
# tools/preset-yaml-check.py — 预设(cordis.patch.yml)结构与内容校验
# 起因：2026-11-21 22:11 agnet 渲染 splice 把 persona `prefix: |-` 块写坏（只有首行缩进，
#       其余行顶格）⇒ preset 内容泄漏出块、persona 失效。当时的"缩进扫描"逻辑有短路 bug，
#       扫出"0 异常"是假绿。本工具改用【语义判据】：先解析 YAML，再断言 prefix 里真的含身份行。
# 用法: python3 tools/preset-yaml-check.py [--json] [文件...]
import glob, json, os, re, sys

try:
    import yaml
except ImportError:
    print("需要 PyYAML", file=sys.stderr)
    sys.exit(2)

TARGETS = (glob.glob(os.path.expanduser("~/.dsh-02/profiles/web/node_modules/@vcompany/dsh-preset-*/cordis.patch.yml"))
           + glob.glob("/home/cx/dsh-bundles/*/cordis.patch.yml"))

def load_tolerant(path):
    txt = open(path, encoding="utf-8").read()
    # DSH 预设用 !!js 自定义标签；PyYAML 不认，替换成占位串
    txt = re.sub(r"!!js\s+[^\n]*", '"__JS_EXPR__"', txt)
    return yaml.safe_load(txt), open(path, encoding="utf-8").read()

def prefixes(node, out):
    if isinstance(node, dict):
        p = node.get("prefix")
        if isinstance(p, str) and len(p) > 40:
            out.append(p)
        for v in node.values():
            prefixes(v, out)
    elif isinstance(node, list):
        for v in node:
            prefixes(v, out)
    return out

def leak_lines(raw):
    """prefix: |- 块之后，若出现缩进不足且不像 YAML 键的行 = 内容泄漏出块"""
    lines = raw.split("\n")
    bad = []
    for i, l in enumerate(lines):
        m = re.match(r"^(\s*)prefix: \|[-+]?\s*$", l)
        if not m:
            continue
        base = len(m.group(1))
        for j in range(i + 1, min(i + 40, len(lines))):
            s = lines[j]
            if not s.strip():
                continue
            ind = len(s) - len(s.lstrip())
            if ind > base:
                continue
            # 块已结束：这一行必须是合法的 YAML 结构行
            if re.match(r"^\s*(#|- |[A-Za-z_@'\"][^:]*:)", s):
                break
            bad.append((j + 1, ind, s[:60]))
            break
    return bad

SEAT_SUBCLONES = {}
try:
    _cl = json.load(open("/home/cx/dptest/config/agnet/clones.json", encoding="utf-8"))
    for c in _cl.get("clones", []):
        cid, seat, inst = (c.get("clone_id") or "").lower(), (c.get("seat") or "").lower(), (c.get("instance_of") or "").lower()
        if cid and seat and inst != cid:          # 只算真分身（instance_of 指向席位本体）
            SEAT_SUBCLONES.setdefault(seat, set()).add(cid)
except Exception:
    pass


def is_clone_preset(path):
    """目录名形如 <...>-<seat>-<clone>，且 <clone> 是该 seat 的真分身 ⇒ 必须含「当前分身」段"""
    parts = os.path.basename(os.path.dirname(path)).lower().split("-")
    if len(parts) < 3:
        return False
    seat, clone = parts[-2], parts[-1]
    return clone in SEAT_SUBCLONES.get(seat, set())


def check(path):
    r = {"file": path, "ok": True, "problems": []}
    try:
        data, raw = load_tolerant(path)
    except Exception as e:
        r["ok"] = False
        r["problems"].append("YAML 解析失败: " + str(e).split("\n")[0][:160])
        return r
    ps = prefixes(data, [])
    if not ps:
        r["skip"] = True   # 非 persona 预设（工具 bundle 等），不参与判定
        return r
    persona = max(ps, key=len)
    # 只对「本机制负责的预设」加内容判据，避免给历史静态预设乱报：
    #   - 文案由 agnet 渲染器写出（含「AGNET 渲染」戳）⇒ 必须含身份段与红线（否则就是块被截断/泄漏）
    #   - 分身预设（<seat>-<clone>）⇒ 必须含「当前分身」
    must = []
    if "AGNET 渲染" in raw:
        must += ["身份（AGNET 渲染", "红线"]
    if is_clone_preset(path):
        must.append("当前分身")
    for m in must:
        if m not in persona:
            r["ok"] = False
            r["problems"].append("persona 段缺「%s」（实际 %d 字符，疑似块被截断/泄漏）" % (m, len(persona)))
    for j, ind, txt in leak_lines(raw):
        r["ok"] = False
        r["problems"].append("第 %d 行缩进 %d 顶格（块内容泄漏）: %s" % (j, ind, txt))
    r["persona_len"] = len(persona)
    return r

def main(argv):
    as_json = "--json" in argv
    files = [a for a in argv if not a.startswith("--")] or TARGETS
    results = [check(f) for f in files]
    results = [r for r in results if not r.get("skip")]
    bad = [r for r in results if not r["ok"]]
    if as_json:
        print(json.dumps({"checked": len(results), "failed": len(bad), "results": results}, ensure_ascii=False, indent=1))
    else:
        for r in results:
            tag = "OK  " if r["ok"] else "FAIL"
            print("%s %-52s persona=%d" % (tag, os.path.basename(os.path.dirname(r["file"]))[:52], r.get("persona_len", 0)))
            for p in r["problems"]:
                print("      -", p)
        print("\n合计 %d 个，失败 %d 个" % (len(results), len(bad)))
    return 1 if bad else 0

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
