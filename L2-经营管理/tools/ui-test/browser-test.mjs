#!/usr/bin/env node
/**
 * browser-test.mjs —— 用 Playwright 真实浏览器验证评审台页面渲染（防空白页）
 *
 * 复算：
 *   node tools/ui-test/browser-test.mjs
 * 退出码：0 通过；1 失败
 */
import playwright from "playwright-core";

const CHROMIUM = process.env.CHROMIUM || "/usr/bin/chromium-browser";
const BASE = "http://127.0.0.1:8300";

const results = [];
function check(name, pass, detail) { results.push({ name, pass: Boolean(pass), detail: detail || "" }); }

async function main() {
	let browser;
	try {
		browser = await playwright.chromium.launch({
			executablePath: CHROMIUM,
			args: ["--no-sandbox", "--headless=new"]
		});
	} catch (e) {
		console.error("❌ 无法启动浏览器:", e.message);
		console.error("复算：", CHROMIUM, "--version");
		return 1;
	}

	const page = await browser.newPage();
	const errors = [];
	const notFound = [];
	page.on("pageerror", (e) => errors.push(e.message));
	page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
	page.on("response", (r) => { if (r.status() === 404) notFound.push(r.url()); });

	// 1) 首页 = 汇总与状态
	await page.goto(BASE + "/", { waitUntil: "networkidle", timeout: 20000 });
	const chips = await page.textContent("#chips");
	check("首页标题为汇总与状态", (await page.textContent("h2")).includes("汇总与状态"), chips.slice(0, 60));
	const chapterRows = await page.$$eval("#chapters tbody tr", (r) => r.length);
	const docRows = await page.$$eval("#docs tbody tr", (r) => r.length);
	check("章节表有行", chapterRows > 0, `${chapterRows} 行`);
	check("逐篇表有行", docRows > 0, `${docRows} 行`);
	check("门禁表有行", (await page.$$eval("#gates tbody tr", (r) => r.length)) > 0, "门禁表为空");
	const realErrors = errors.filter((e) => !/Failed to load resource/i.test(e));
	const bad404 = notFound.filter((u) => !/favicon/i.test(u));
	check("首页无 JS 错误", realErrors.length === 0, realErrors.slice(0, 3).join(" | "));
	check("首页无非 favicon 的 404", bad404.length === 0, bad404.slice(0, 3).join(" | ") || `仅 favicon 404 (${notFound.length})`);

	// 2) 总表页
	const errs2 = [];
	const page2 = await browser.newPage();
	page2.on("pageerror", (e) => errs2.push(e.message));
	await page2.goto(BASE + "/summary.html", { waitUntil: "networkidle", timeout: 20000 });
	check("summary.html 渲染章节索引", (await page2.$$eval("#chapters tbody tr", (r) => r.length)) > 0, "无章节行");
	check("summary.html 无 JS 错误", errs2.length === 0, errs2.slice(0, 3).join(" | "));

	// 3) API 契约
	const api = await page2.evaluate(async () => (await fetch("/api/summary", { cache: "no-store" })).json());
	check("API 返回 docs/chapters/gates", api && Array.isArray(api.docs) && Array.isArray(api.chapters) && api.gates,
		`docs=${(api.docs || []).length} chapters=${(api.chapters || []).length}`);
	check("状态字段合法", (api.docs || []).every((d) => ["open", "reviewing", "closed", "released"].includes(d.status)),
		"出现未知状态值");

	await browser.close();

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
