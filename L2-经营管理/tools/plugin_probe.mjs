#!/usr/bin/env node
/**
 * plugin_probe.mjs —— 在桩环境里真加载一个 DSH client bundle，输出它的导出面。
 *
 * 为什么不用正则判断导出：bundle 的导出有三种写法（`exports.apply=` / getter 描述符 / ESM export），
 * 正则必然漏判（2026-10-26 实测把 dsh-subagent-router 误判成"没有 apply"）。
 *
 * 用法：node plugin_probe.mjs <client.js>   → stdout 一行 JSON
 *   { ok, apply: "function"|"missing", inject: [...]|null, exports: [...], error }
 */
import { pathToFileURL } from "node:url";

const file = process.argv[2];
const out = (o) => { console.log(JSON.stringify(o)); process.exit(0); };
if (!file) out({ ok: false, error: "no file" });

const noop = () => {};
const anyStub = new Proxy(function () {}, {
  get: (_t, p) => (p === "then" ? undefined : anyStub),
  apply: () => anyStub,
  construct: () => anyStub,
});
const fakeEl = () => ({
  dataset: {}, style: {}, classList: { add: noop, remove: noop },
  setAttribute: noop, appendChild: noop, addEventListener: noop, removeEventListener: noop,
  querySelector: () => null, textContent: "",
});

function def(name, value) {
  try {
    if (globalThis[name] === undefined) {
      Object.defineProperty(globalThis, name, { value, configurable: true, writable: true });
    }
  } catch { /* 内建只读属性，跳过 */ }
}

def("window", {});
def("document", {
  querySelector: () => null,
  querySelectorAll: () => [],
  createElement: fakeEl,
  createTextNode: fakeEl,
  head: { appendChild: noop },
  body: { appendChild: noop },
  addEventListener: noop,
  removeEventListener: noop,
  documentElement: fakeEl(),
  readyState: "complete",
  visibilityState: "visible",
  getElementById: () => null,
});
def("location", { hostname: "127.0.0.1", origin: "http://127.0.0.1:3081", href: "http://127.0.0.1:3081/", protocol: "http:", search: "", pathname: "/" });
def("localStorage", { getItem: () => null, setItem: noop, removeItem: noop });
def("sessionStorage", { getItem: () => null, setItem: noop, removeItem: noop });
def("fetch", async () => ({ ok: true, status: 200, json: async () => ({}), text: async () => "" }));
def("matchMedia", () => ({ matches: false, addEventListener: noop, removeEventListener: noop }));
def("requestAnimationFrame", (cb) => setTimeout(cb, 0));
def("cancelAnimationFrame", noop);
def("MutationObserver", class { observe() {} disconnect() {} });
def("ResizeObserver", class { observe() {} disconnect() {} });
def("IntersectionObserver", class { observe() {} disconnect() {} });
def("HTMLElement", class {});
def("CustomEvent", class { constructor(t) { this.type = t; } });
def("getComputedStyle", () => anyStub);
def("alert", noop);

let factory = null;
globalThis.window.__ModuleLoader__ = { load: (m) => { factory = m && m.factory; } };
globalThis.window.addEventListener = noop;
globalThis.window.removeEventListener = noop;
globalThis.window.matchMedia = () => ({ matches: false, addEventListener: noop, removeEventListener: noop });

const result = { ok: false, apply: "missing", inject: null, exports: [], error: null };

const stubRequire = (name) => {
  if (name === "react") {
    return {
      createElement: () => null, useState: (v) => [v, noop], useEffect: noop,
      useCallback: (f) => f, useMemo: (f) => f(), useRef: (v) => ({ current: v }),
      useReducer: (r, i) => [i, noop], useContext: () => anyStub,
      createContext: () => ({ Provider: anyStub }), Fragment: "Fragment",
      memo: (f) => f, forwardRef: (f) => f, createPortal: () => null,
    };
  }
  if (name === "react/jsx-runtime" || name === "react/jsx-dev-runtime") {
    return { jsx: () => null, jsxs: () => null, Fragment: "Fragment" };
  }
  return anyStub;   // 其它宿主服务（primitives / layout / sidebar / locale …）
};

try {
  await import(pathToFileURL(file).href);
} catch (e) {
  result.error = `load: ${e && e.message}`;
}

let mod = null;
if (factory) {
  try {
    mod = factory(stubRequire);
  } catch (e) {
    result.error = `factory: ${e && e.message}`;
  }
}
if (!mod) {
  try {
    const ns = await import(pathToFileURL(file).href);
    if (Object.keys(ns).length) mod = ns;
  } catch { /* ignore */ }
}

if (mod) {
  try {
    result.exports = Object.keys(mod).filter((k) => k !== "default");
    const a = mod.apply ?? (mod.default && mod.default.apply);
    result.apply = typeof a === "function" ? "function" : "missing";
    const inj = mod.inject ?? (mod.default && mod.default.inject);
    if (Array.isArray(inj)) result.inject = inj.map(String);
    else if (inj === undefined || inj === null) result.inject = null;
    else result.inject = [`<${typeof inj}>`];
    result.ok = true;
  } catch (e) {
    result.error = `inspect: ${e && e.message}`;
  }
}

out(result);
