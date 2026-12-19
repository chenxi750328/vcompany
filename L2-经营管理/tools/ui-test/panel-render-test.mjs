#!/usr/bin/env node
/**
 * panel-render-test.mjs —— 评审工作台面板的渲染回归测试（防「空白页」）
 *
 * 复算：
 *   node tools/ui-test/panel-render-test.mjs
 * 退出码：0 全部通过；1 有断言失败
 */
import fs from "node:fs";
import React from "react";
import { renderToString } from "react-dom/server";

const BUNDLE = "/home/cx/dptest/gui-review-bundle/lib/client.js";
const API = "http://127.0.0.1:8300";

function loadBundle(path) {
	const src = fs.readFileSync(path, "utf8");
	let captured = null;
	globalThis.window = { __ModuleLoader__: { load: (m) => { captured = m; } } };
	new Function(src)();
	if (!captured || typeof captured.factory !== "function") {
		throw new Error("bundle 未通过 __ModuleLoader__.load 暴露 factory");
	}
	const fakeRequire = (name) => {
		if (name === "react") return React;
		if (name === "@deepseek-ai/dsh-client-ui-primitives") {
			return { IconChecklistOutlineRegular: () => null };
		}
		throw new Error("测试桩缺少依赖: " + name);
	};
	return captured.factory(fakeRequire);
}

async function fetchJson(url) {
	const r = await fetch(url, { cache: "no-store" });
	if (!r.ok) throw new Error(url + " → HTTP " + r.status);
	return r.json();
}

const results = [];
function check(name, cond, detail) {
	results.push({ name, pass: Boolean(cond), detail: detail || "" });
}

async function main() {
	const mod = loadBundle(BUNDLE);
	if (!mod.SummaryView) {
		console.error("FAIL: bundle 未导出 SummaryView（无法测试）");
		return 1;
	}

	// 1) 空态：summary=null 必须渲染提示，而不是空白
	const emptyHtml = renderToString(React.createElement(mod.SummaryView, {
		summary: null, err: "", docs: [], doc: "summary", setDoc: () => {}, setView: () => {}
	}));
	check("空态不空白（有可读提示）", emptyHtml.includes("读取 /api/summary"), emptyHtml.slice(0, 80));

	// 2) 错误态：显示错误文本
	const errHtml = renderToString(React.createElement(mod.SummaryView, {
		summary: null, err: "评审总表不可达（8300 未运行）", docs: [], doc: "summary", setDoc: () => {}, setView: () => {}
	}));
	check("错误态显示原因", errHtml.includes("不可达"), errHtml.slice(0, 80));

	// 3) 真实数据：章节表与逐篇表行数与 API 一致
	let summary;
	try {
		summary = await fetchJson(API + "/api/summary");
	} catch (e) {
		console.error("FAIL: 无法读取 /api/summary ——", e.message);
		return 1;
	}
	const html = renderToString(React.createElement(mod.SummaryView, {
		summary, err: "", docs: ["summary", ...summary.docs.map((d) => d.doc)],
		doc: "summary", setDoc: () => {}, setView: () => {}
	}));

	const chapterRows = (html.match(/<td style="[^"]*">C[0-9?]<\/td>/g) || []).length;
	check("章节表行数 == API chapters", chapterRows === summary.chapters.length,
		`渲染 ${chapterRows} 行，API ${summary.chapters.length} 条`);
	check("逐篇表含全部篇目", summary.docs.every((d) => html.includes(">" + d.doc + "</a>")),
		"缺篇目链接");
	check("门禁芯片存在", html.includes("门禁 " + summary.gates.total) && html.includes("FAIL " + summary.gates.fail),
		`gates=${summary.gates.total} fail=${summary.gates.fail}`);
	check("状态模型文案含 released", html.includes("released"), "状态模型缺失 released 档位");
	check("渲染无 undefined/NaN", !html.includes("undefined") && !html.includes("NaN"),
		"渲染中出现 undefined/NaN");

	// 4) 契约：/api/docs 首项必须是 summary（面板默认视图依赖它）
	const docs = await fetchJson(API + "/api/docs");
	check("/api/docs 首项为 summary", docs.docs[0] === "summary", `实际首项 ${docs.docs[0]}`);

	// 5) 语法与结构：声明先于调用（TDZ 回归防护）
	const src = fs.readFileSync(BUNDLE, "utf8");
	const decl = src.indexOf("function SummaryView");
	const call = src.indexOf("SummaryView({");
	check("SummaryView 定义先于调用", decl >= 0 && call > decl, `定义 ${decl} 调用 ${call}`);

	let fail = 0;
	for (const r of results) {
		console.log((r.pass ? "✅ " : "❌ ") + r.name + (r.detail ? "  [" + r.detail + "]" : ""));
		if (!r.pass) fail++;
	}
	console.log(`total=${results.length} pass=${results.length - fail} fail=${fail}`);
	return fail ? 1 : 0;
}

main().then((rc) => process.exit(rc)).catch((e) => {
	console.error("测试执行异常:", e.message);
	process.exit(1);
});
