/**
 * 插件入口：解析**主机自己那一份** BasicCompactionEngine，再交给 engine.mjs 生成子类。
 * 直接 `import "@deepseek-ai/dsh-compaction-basic"` 会解析到 0.1 副本（实测），故用 createRequire。
 */
import { createRequire } from "node:module";
import { pathToFileURL } from "node:url";
import { makeEngine } from "./engine.mjs";

const HOST_ROOT = process.env.DSH_HOST_PKG_ROOT || "/home/cx/.local/dsh-02/package.json";

const require = createRequire(HOST_ROOT);
const resolvedPath = require.resolve("@deepseek-ai/dsh-compaction-basic");
const { default: HostBasic } = await import(pathToFileURL(resolvedPath).href);

const Engine = makeEngine(HostBasic);
export default Engine;
export const __meta = { resolvedPath, hostRoot: HOST_ROOT };
