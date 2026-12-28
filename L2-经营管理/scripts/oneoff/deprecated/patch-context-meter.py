#!/usr/bin/env python3
"""⚠️ DANGEROUS / 已废（2026-11-19 TSK-DEL-0370 处置，VP 批准）
原位置 tools/patch-context-meter.py；一次性脚本/无调用方/写死历史快照或直接改产物。
保留仅为历史取证。默认拒绝执行：必须 ALLOW_ONEOFF_OVERWRITE=1 且带 --apply 才写。
"""
import os as _os, sys as _sys
if _os.environ.get("ALLOW_ONEOFF_OVERWRITE") != "1" or "--apply" not in _sys.argv:
    print("REFUSED: 一次性脚本默认不执行（ALLOW_ONEOFF_OVERWRITE=1 + --apply 才写）", file=_sys.stderr)
    _sys.exit(2)

#!/usr/bin/env python3
"""tools/patch-context-meter.py — 把网页"上下文已用"浮层从 3 档扩成 6 档

总裁 2026-11-02：「为何不能还放在这里呢」——要的是原来的上下文浮层里有明细，
不是另开一个看板。DSH 原版的浮层只有 3 档（系统提示/工具定义/对话消息），
因为服务端 projection `contextBreakdown` 只算这 3 个数。

本脚本做两处补丁（幂等，重复跑安全）：
  ① 服务端 @deepseek-ai/dsh-token-meter
     breakdown 增加 subagentTokens / rulesTokens / skillsTokens
  ② 客户端 @deepseek-ai/dsh-client-ui-conversation（ContextMeter）
     ROWS 增加对应三行，breakdownTotal 计入新增字段

⚠ 这是**改 vendor 包**：DSH 升级会覆盖，升级后重新跑本脚本即可。

用法：
  python3 tools/patch-context-meter.py --check     # 只看是否已打补丁
  python3 tools/patch-context-meter.py             # 打补丁（自动备份 .bak-<时间>）
"""
import argparse
import datetime
import pathlib
import shutil
import sys

ROOT = pathlib.Path("/home/cx/.local/dsh-02/node_modules/@deepseek-ai")
SERVER = ROOT / "dsh-token-meter/lib/index.js"
CLIENT = ROOT / "dsh-client-ui-conversation/lib/client.js"

TS = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")


def backup(p):
    dst = p.with_suffix(p.suffix + f".bak-{TS}")
    if not dst.exists():
        shutil.copy2(p, dst)
    return dst


def patch_server(dry=False):
    s = SERVER.read_text(encoding="utf-8")
    if "subagentTokens" in s:
        return "already"
    old_schema = """const breakdownSchema = z$1.object({
	systemTokens: tokenCount,
	toolsTokens: tokenCount,
	messageTokens: tokenCount
}).strict();"""
    new_schema = """const breakdownSchema = z$1.object({
	systemTokens: tokenCount,
	toolsTokens: tokenCount,
	subagentTokens: tokenCount.default(0),
	rulesTokens: tokenCount.default(0),
	skillsTokens: tokenCount.default(0),
	messageTokens: tokenCount
}).strict();"""
    if old_schema not in s:
        return "schema-not-found"
    s = s.replace(old_schema, new_schema, 1)

    # 关键：bump stateVersion，旧持久化状态作废后按日志重算。
    # 2026-11-02 事故：只加字段不改版本 → 旧状态校验失败 → failed to project session
    old_ver = "const contextBreakdownProjectionDefinition = {\n\tkey: \"contextBreakdown\",\n\tstateVersion: 5,"
    new_ver = "const contextBreakdownProjectionDefinition = {\n\tkey: \"contextBreakdown\",\n\tstateVersion: 6,"
    if old_ver not in s:
        return "stateversion-anchor-not-found"
    s = s.replace(old_ver, new_ver, 1)

    old_init = """		breakdown: {
			systemTokens: 0,
			toolsTokens: 0,
			messageTokens: 0
		}"""
    new_init = """		breakdown: {
			systemTokens: 0,
			toolsTokens: 0,
			subagentTokens: 0,
			rulesTokens: 0,
			skillsTokens: 0,
			messageTokens: 0
		}"""
    if old_init in s:
        s = s.replace(old_init, new_init, 1)

    # request/header 分支：补算子代理/规则两类
    old_hdr = """			const toolsTokens = estimateToolsTokens(canonicalHeader(event.data.header));
			return toolsTokens === state.breakdown.toolsTokens ? state : {
				...state,
				breakdown: {
					...state.breakdown,
					toolsTokens
				}
			};"""
    new_hdr = """			const hdr = canonicalHeader(event.data.header);
			const toolsTokens = estimateToolsTokens(hdr);
			const SUBAGENT_PREFIXES = ["subagent", "spawn_teammate", "team_task", "list_agents", "send_message", "wait_agent", "interrupt_agent"];
			let subagentTokens = 0;
			for (const item of hdr?.tools ?? []) {
				const nm = item?.function?.name ?? item?.name ?? "";
				if (SUBAGENT_PREFIXES.some((p) => nm.startsWith(p))) {
					subagentTokens += Math.ceil(JSON.stringify(item).length / CHARS_PER_TOKEN) + 4;
				}
			}
			const rulesTokens = readRulesTokens();
			return toolsTokens === state.breakdown.toolsTokens && subagentTokens === state.breakdown.subagentTokens && rulesTokens === state.breakdown.rulesTokens ? state : {
				...state,
				breakdown: {
					...state.breakdown,
					toolsTokens,
					subagentTokens,
					rulesTokens
				}
			};"""
    if old_hdr not in s:
        return "header-branch-not-found"
    s = s.replace(old_hdr, new_hdr, 1)

    # 规则文件读取（带 mtime 缓存）
    if 'import fs from "node:fs";' not in s:
        s = s.replace('import { Service } from "@deepseek-ai/cordis";',
                      'import fs from "node:fs";\nimport { Service } from "@deepseek-ai/cordis";', 1)
    helper = """
/** 规则文件 token 估算（config/rules/ag-rules.md，mtime 缓存）。 */
let __rulesCache = { mtime: -1, tokens: 0 };
function readRulesTokens() {
	try {
		const p = "/home/cx/dptest/config/rules/ag-rules.md";
		const st = fs.statSync(p);
		if (st.mtimeMs !== __rulesCache.mtime) {
			const text = fs.readFileSync(p, "utf8");
			__rulesCache = { mtime: st.mtimeMs, tokens: Math.ceil(text.length / 4) };
		}
		return __rulesCache.tokens;
	} catch {
		return __rulesCache.tokens;
	}
}
"""
    anchor = "function estimateToolsTokens(header) {"
    if anchor not in s:
        return "helper-anchor-not-found"
    s = s.replace(anchor, helper + anchor, 1)

    if not dry:
        backup(SERVER)
        SERVER.write_text(s, encoding="utf-8")
    return "patched"


def patch_client(dry=False):
    s = CLIENT.read_text(encoding="utf-8")
    if 'key: "subagentTokens"' in s:
        return "already"
    old_rows = """		const ROWS = [
			{
				key: "systemTokens",
				label: "context.system",
				color: ContextMeter_module_css_default.colorSystem
			},
			{
				key: "toolsTokens",
				label: "context.tools",
				color: ContextMeter_module_css_default.colorTools
			},
			{
				key: "messageTokens",
				label: "context.messages",
				color: ContextMeter_module_css_default.colorMessages
			}
		];"""
    new_rows = """		const ROWS = [
			{
				key: "systemTokens",
				label: "context.system",
				color: ContextMeter_module_css_default.colorSystem
			},
			{
				key: "toolsTokens",
				label: "context.tools",
				color: ContextMeter_module_css_default.colorTools
			},
			{
				key: "subagentTokens",
				label: "子代理定义",
				color: ContextMeter_module_css_default.colorTools
			},
			{
				key: "rulesTokens",
				label: "规则",
				color: ContextMeter_module_css_default.colorSystem
			},
			{
				key: "skillsTokens",
				label: "技能",
				color: ContextMeter_module_css_default.colorMessages
			},
			{
				key: "messageTokens",
				label: "context.messages",
				color: ContextMeter_module_css_default.colorMessages
			}
		];"""
    if old_rows not in s:
        return "rows-not-found"
    s = s.replace(old_rows, new_rows, 1)

    old_total = "const breakdownTotal = breakdown === void 0 ? 0 : breakdown.systemTokens + breakdown.toolsTokens + breakdown.messageTokens;"
    new_total = "const breakdownTotal = breakdown === void 0 ? 0 : (breakdown.systemTokens || 0) + (breakdown.toolsTokens || 0) + (breakdown.subagentTokens || 0) + (breakdown.rulesTokens || 0) + (breakdown.skillsTokens || 0) + (breakdown.messageTokens || 0);"
    if old_total in s:
        s = s.replace(old_total, new_total, 1)

    if not dry:
        backup(CLIENT)
        CLIENT.write_text(s, encoding="utf-8")
    return "patched"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    if a.check:
        s1 = "已打" if "subagentTokens" in SERVER.read_text(encoding="utf-8") else "未打"
        s2 = "已打" if 'key: "subagentTokens"' in CLIENT.read_text(encoding="utf-8") else "未打"
        print(f"服务端 dsh-token-meter: {s1}")
        print(f"客户端 ContextMeter   : {s2}")
        return 0
    print("服务端:", patch_server(), "→", SERVER)
    print("客户端:", patch_client(), "→", CLIENT)
    print("\n下一步：systemctl --user restart dsh-02-web.service（服务端补丁要重启才生效）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
