/**
 * toLossless() 回归（2026-11-24，session_inbox 报 "value is not lossless JSON" 根因修复）
 *
 * 背景：历史信箱行可能缺 tag/to（dispatch-poll 早期写入路径未带）；旧映射无条件写全 6 键
 * ⇒ 产生 `tag: undefined` 自有属性 ⇒ DSH 无损判据
 *   `isDeepStrictEqual(JSON.parse(JSON.stringify(v)), v)` 为 false
 * ⇒ 整份 inbox 读不出来（包括其中正常的绝大多数记录）。
 *
 * 本测试自建隔沙箱（复制 lib + 软链 @deepseek-ai），不碰真实信箱、不改插件真源。
 * 用法：node tools/dsh-session-mail/test/to-lossless.test.mjs   （rc=0 全过）
 */
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { isDeepStrictEqual } from "node:util";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SRC = path.resolve(HERE, "..", "lib", "index.js");
const DSH_PKGS = "/home/cx/.local/dsh-02/node_modules/@deepseek-ai";

function buildSandbox() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "lossless-"));
  fs.mkdirSync(path.join(dir, "pkg", "lib"), { recursive: true });
  fs.copyFileSync(SRC, path.join(dir, "pkg", "lib", "index.js"));
  fs.writeFileSync(path.join(dir, "pkg", "package.json"),
    JSON.stringify({ name: "dsh-session-mail", type: "module", exports: "./lib/index.js" }));
  const nm = path.join(dir, "node_modules");
  fs.mkdirSync(nm, { recursive: true });
  fs.symlinkSync(DSH_PKGS, path.join(nm, "@deepseek-ai"), "dir");
  return dir;
}

let bad = 0;
const check = (name, got, want, extra = "") => {
  const ok = got === want;
  if (!ok) bad++;
  console.log(`[${ok ? "PASS" : "FAIL"}] ${name} :: 实测=${got} 期望=${want}${extra ? " " + extra : ""}`);
};

const dir = buildSandbox();
const { toLossless } = await import(path.join(dir, "pkg", "lib", "index.js"));

const rows = [
  { id: "missing-tag", from: "dispatch-poll", ts: "2026-11-19T01:00:00Z", text: "缺 tag（历史行形态）" },
  { id: "full", from: "chenzhengfei", ts: "t", tag: "notice", text: "六字段齐全" },
  { id: "sparse", ts: "t" },                                    // 只 id + ts
];
const read = new Set(["full"]);

for (const r of rows) {
  const m = toLossless({ id: r.id, from: r.from, ts: r.ts, tag: r.tag, text: r.text, read: read.has(r.id) });
  const roundtrip = JSON.parse(JSON.stringify(m));
  check(`${r.id} 无损往返`, isDeepStrictEqual(roundtrip, m), true);
  check(`${r.id} 无 undefined 键`, Object.keys(m).some((k) => m[k] === undefined), false);
  check(`${r.id} read 字段保留`, typeof m.read, "boolean");
}

// 负例对照：修复前的直接映射必须判非无损（证明判据有效，不是空跑绿）
const oldStyle = { id: "missing-tag", from: "dispatch-poll", ts: "t", tag: undefined, text: "x", read: false };
check("负例 修复前映射判非无损",
  isDeepStrictEqual(JSON.parse(JSON.stringify(oldStyle)), oldStyle), false);

// 正例：全字段行删 undefined 后键集不变
const full = toLossless({ id: "f", from: "a", ts: "t", tag: "notice", text: "x", read: true });
check("全字段行键集不变", Object.keys(full).sort().join(","), "from,id,read,tag,text,ts");

fs.rmSync(dir, { recursive: true, force: true });
console.log(bad ? `\n失败 ${bad} 条` : "\n全部通过（3 行 × 3 判据 + 1 负例对照 + 1 键集）");
process.exit(bad ? 1 : 0);
