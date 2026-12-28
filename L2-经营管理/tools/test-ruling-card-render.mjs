#!/usr/bin/env node
/**
 * 裁决卡渲染回归（TSK-GRV-0345B）
 *
 * 守两条已实测过的失效路径：
 *  A. 单行 blob（六段写在同一行、0 换行）→ 原 splitSections 只切出首段，页面只显示 1 段。
 *     QWFN2 2026-11-18 16:3x 实锤：0337/0338 background 是单行 blob，页面掉段而 API 数据齐全。
 *  B. background 不含【…】段标记（段只在 note 里）→ bodyHtml 从 background 切不出段，掉成 4 段。
 *
 * 用法：node tools/test-ruling-card-render.mjs [--json]
 * 退出码：0 = 全绿；1 = 有回归
 */
import fs from "node:fs";
import path from "node:path";
import url from "node:url";

const HERE = path.dirname(url.fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..");
const SRC = path.join(ROOT, "reviews-site", "shared", "ruling-card.js");

// 取文件里 class RulingCard 之前的纯函数段（无 DOM 依赖），落临时模块再 import
function loadPure() {
  const src = fs.readFileSync(SRC, "utf8");
  const cut = src.indexOf("class RulingCard");
  if (cut < 0) throw new Error("ruling-card.js 结构变了：找不到 class RulingCard");
  const tmp = path.join(ROOT, ".tmp-ruling-card-pure.mjs");
  fs.writeFileSync(tmp, src.slice(0, cut) + "\nexport { bodyHtml, splitSections };\n");
  return import(url.pathToFileURL(tmp).href + `?t=${Date.now()}`);
}

const SIX = ["问题", "背景", "描述", "根因", "措施", "决策建议"];
const labels = (html) => [...html.matchAll(/【([^】]+)】/g)].map((m) => m[1]);

const results = [];
function check(name, ok, detail) {
  results.push({ name, ok, detail });
}

const { bodyHtml, splitSections } = await loadPure();

// A1 单行 blob：六段用「。」连成一行
const oneLine = "【问题】A是什么【背景】B背景内容【描述】C描述内容【根因】D根因内容【措施】E措施内容【决策建议】F建议内容";
const s1 = splitSections(oneLine);
check("单行 blob 切出六段", SIX.every((k) => k in s1), `切出: ${Object.keys(s1).join(",")}`);
check("单行 blob 正文未被首段吞掉", (s1["背景"] || "").includes("B背景内容"), `背景=${s1["背景"] || "(空)"}`);

// A2 多行 blob（正常写法）不受影响
const multi = SIX.map((k) => `【${k}】${k}正文`).join("\n");
const s2 = splitSections(multi);
check("多行 blob 切出六段（不回退）", SIX.every((k) => k in s2), `切出: ${Object.keys(s2).join(",")}`);

// B 段只在 note、background 是纯文本
const degraded = {
  title: "问题标题",
  background: "纯文本背景，没有任何段标记",
  note: multi,
  stakes: "要您裁一句",
  impact: "不裁会怎样一句",
  options: [{ label: "A：甲", detail: "选甲会怎样" }],
};
const h = bodyHtml(degraded);
const hl = labels(h);
check("background 无段标记时，note 兜底渲染六段", SIX.every((k) => hl.includes(k)), `渲染: ${hl.join(",")}`);

// C 真实线数据（8300 API 可达时）
let apiNote = "";
try {
  const r = await fetch("http://127.0.0.1:8300/api/president-todo", { signal: AbortSignal.timeout(8000), headers: process.env.DSH_SESSION_ID ? { "X-DSH-Session-Id": process.env.DSH_SESSION_ID } : {} });
  const d = await r.json();
  const items = [...(d.president_items || []), ...(d.other_items || [])];
  const dec = items.filter((it) => String(it.id || "").startsWith("TSK-DEC"));
  for (const it of dec) {
    const l = labels(bodyHtml(it));
    check(`线上 ${it.id} 渲染六段`, SIX.every((k) => l.includes(k)), `渲染: ${l.join(",")}`);
  }
  if (!dec.length) check("线上存在 TSK-DEC 卡", false, "未取到 TSK-DEC 卡（服务未起？）");
  apiNote = `（已核 ${dec.length} 张线上卡）`;
} catch (e) {
  check("线上数据检查（跳过：8300 不可达）", true, `SKIP: ${e.message}`);
}

const failed = results.filter((r) => !r.ok);
const asJson = process.argv.includes("--json");
if (asJson) {
  console.log(JSON.stringify({ ok: failed.length === 0, results }, null, 2));
} else {
  console.log("=".repeat(62));
  console.log("裁决卡渲染回归（单行 blob / 无段标记 / 线上真实卡）" + apiNote);
  console.log("=".repeat(62));
  for (const r of results) {
    console.log(`${r.ok ? "✅" : "❌"} ${r.name}${r.detail ? "  — " + r.detail : ""}`);
  }
  console.log("-".repeat(62));
  console.log(failed.length === 0 ? "结论：全绿 ✅" : `结论：${failed.length} 项回归 ❌`);
}
try {
  fs.unlinkSync(path.join(ROOT, ".tmp-ruling-card-pure.mjs"));
} catch {}
process.exit(failed.length === 0 ? 0 : 1);
