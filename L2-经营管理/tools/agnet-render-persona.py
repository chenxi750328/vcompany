#!/usr/bin/env python3
# tools/agnet-render-persona.py — 从 AGNET 渲染 persona 身份块（persona 是派生视图，不是手写真源）
# 用法: python3 tools/agnet-render-persona.py [--apply] [--clone QWFN]
import argparse, datetime, json, os, re, sys, yaml

AGNET = "/home/cx/dptest/config/agnet/chenxiaojiu.agnet.yaml"
CLONES = "/home/cx/dptest/config/agnet/clones.json"
BUNDLE = "/home/cx/dsh-bundles/vcompany-chenxiaojiu/cordis.patch.yml"

def render(clone_id=None):
    a = yaml.safe_load(open(AGNET, encoding="utf-8"))
    c = json.load(open(CLONES, encoding="utf-8"))
    ident = a["L2_role"]["identity"]
    backends = a["L1_backend_physical"]["backends"]
    clone = next((x for x in c["clones"] if x["clone_id"] == clone_id), None) if clone_id else None
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = [
        "身份（AGNET 渲染 · 复算 " + ts + "，真源 config/agnet/chenxiaojiu.agnet.yaml）：",
        "- 席位：" + ident["org_seat"] + "｜编制对应：" + ident["feishu_identity"],
        "- 项目责任：" + a["L3_project_responsibility"]["primary_role"],
        "- 后端能力集（可扩展）：" + ", ".join(
            b["name"] + "(" + b["kind"] + "," + str(b.get("cost_cny_per_1k_tokens", "?")) + ")" for b in backends),
        "- 后端选择：" + a["L1_backend_physical"]["selection_policy"]["rule"],
        "- 编排能力：" + "; ".join(a["L1_backend_physical"]["orchestration"]["can_call"]),
    ]
    if clone:
        lines.append("- 当前分身：" + clone["clone_id"] + "（" + clone["role"] + "）｜台账 actor：" + clone["ledger_actor"]
                     + "｜roles：" + ",".join(clone.get("session_roles") or clone.get("roles_allowed") or [])
                     + "｜scope：" + ",".join(clone.get("scope") or []))
        if clone.get("sid_current"):
            lines.append("- 本会话 sid：" + clone["sid_current"] + "（会话↔分身绑定，以 clones.json 为准；闸门 tools/identity-gate.py 可复算）")
        lines.append("- 红线（本分身：" + ",".join(clone.get("session_roles") or clone.get("roles_allowed") or []) + "）："
                     + "; ".join(a["L2_role"]["discipline"]))
    else:
        lines.append("- 红线：" + "; ".join(a["L2_role"]["discipline"][:2]))
    lines.append("- 身份纪律：Git 提交用公司身份经 scripts/vcompany-commit.sh；重要改动合并 main 须总裁 approve；"
                 "AG/分身注册信息（clones.json / agnet.yaml）只随总裁裁定变更，任何会话不得手改。")
    view = "/home/cx/dptest/reports/memory-views/" + (clone["clone_id"] if clone else "<clone>") + ".md"
    lines.append("- 记忆纪律：开工先读 data/chenxiaojiu/memory/recent.md（现行口径）+ 本分身 scope 视图 " + view
                 + "；跨席共享认知在 reports/claims.jsonl；写入一律经 tools/mem-write.py（禁裸写）。")
    return lines

def splice_preset(path, block, clone):
    """按 prefix: |- 块的真实缩进写入；写完立即跑 preset-yaml-check.py，失败自动回滚。
    2026-11-21 22:11 事故：手写 splice 用 l.strip() + join 未补缩进 ⇒ 块内容顶格、YAML 坏。
    """
    import shutil, subprocess
    s = open(path, encoding="utf-8").read()
    lines = s.split("\n")
    idx = next((i for i, l in enumerate(lines) if re.match(r"^\s*prefix: \|[-+]?\s*$", l)), None)
    if idx is None:
        print("找不到 prefix: |- 块: " + path, file=sys.stderr)
        return 1
    base = len(lines[idx]) - len(lines[idx].lstrip())
    j = idx + 1
    content_indent = None
    while j < len(lines):
        l = lines[j]
        if l.strip():
            ind = len(l) - len(l.lstrip())
            if ind <= base:
                break
            content_indent = ind if content_indent is None else content_indent
        j += 1
    prefix_str = " " * (content_indent or base + 2)
    # 只替换「身份（AGNET 渲染 …）」这一段：块首的"你是 vcompany 的 AG …"是手写人设，不能被抹掉
    keep = []
    k = idx + 1
    while k < j:
        if lines[k].strip().startswith("身份（AGNET 渲染"):
            break
        keep.append(lines[k])
        k += 1
    start_idx = idx + 1 + len(keep)
    body = [prefix_str + l for l in block]
    new_lines = lines[:start_idx] + body + lines[j:]
    bak = path + ".bak-persona-" + datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    shutil.copy2(path, bak)
    open(path, "w", encoding="utf-8").write("\n".join(new_lines))
    chk = subprocess.run([sys.executable, "/home/cx/dptest/tools/preset-yaml-check.py", path],
                         capture_output=True, text=True)
    if chk.returncode != 0:
        shutil.copy2(bak, path)
        print("写坏已回滚（备份 " + bak + "）\n" + chk.stdout[-500:], file=sys.stderr)
        return 1
    print("persona 已写入 " + path + "（clone=" + str(clone) + "，缩进 " + str(len(prefix_str)) + " 空格，校验通过）")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--clone", default=None)
    ap.add_argument("--preset", default=None, help="把 persona 段写进指定 preset cordis.patch.yml（自动备份+校验+失败回滚）")
    args = ap.parse_args()
    block = render(args.clone)
    indent = "                "
    new_text = "\n".join(indent + l for l in block) + "\n"
    if args.preset:
        return splice_preset(args.preset, block, args.clone)
    if not args.apply:
        print(new_text)
        return 0
    s = open(BUNDLE, encoding="utf-8").read()
    start = s.find("                编制定位")
    if start < 0:
        print("未找到 编制定位 块", file=sys.stderr)
        return 1
    end = s.find("                身份纪律", start)
    if end < 0:
        print("未找到 身份纪律 块", file=sys.stderr)
        return 1
    s = s[:start] + new_text + "\n" + s[end:]
    open(BUNDLE, "w", encoding="utf-8").write(s)
    print("persona 身份块已从 AGNET 渲染落格（clone=" + str(args.clone) + "）")
    return 0

if __name__ == "__main__":
    sys.exit(main())
