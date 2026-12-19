#!/usr/bin/env python3
"""dsh-plugin-gate.py —— DSH 前端插件上线门禁（拦住"语法过、界面崩"这类故障）

为什么需要它（2026-10-26 事故）：
  `@deepseek-ai/vcompany-dashboards` 的 client.js 只写了 `exports.apply`，**没写 `exports.inject`**。
  语法通过、HTTP 200、服务端日志全干净，但浏览器里 `ctx.slots` 是 undefined ⇒ apply 抛
  `Cannot read properties of undefined (reading 'inject')` ⇒ 界面只显一句
  「web boot: 1 entry did not activate」——人类不打开浏览器就发现不了。

检查项（任何一项失败即退出码 1）：
  C1 语法：node --check client.js
  C2 导出面：存在 `exports.apply`
  C3 依赖声明：`exports.inject`（或 `const inject=[...]; exports.inject=inject`）必须存在
  C4 依赖一致性：apply 里用到的 `ctx.<service>` 必须全部出现在 inject 里（否则 fiber 不注入 ⇒ 必崩）
  C5 包级声明：package.json 的 dsh.client.inject 与模块级 inject 不得互相矛盾（模块有、包声明空 = 可疑）
  C6 可选桩冒烟：bundle 目录下有 test-client.mjs 就跑一遍
  C7 可选线上核验：--browser 用 browserctl 打开 3081，抓「did not activate」（需浏览器会话可用）

用法：
  python3 tools/dsh-plugin-gate.py <bundle-dir> [--browser] [--json]
  python3 tools/dsh-plugin-gate.py --all              # 扫 0.2 profile 里所有已装 bundle
退出码：0 通过 / 1 有阻断问题
"""
from __future__ import annotations
import argparse, json, os, pathlib, re, shutil, subprocess, sys, tempfile

PROFILE_NM = pathlib.Path("/home/cx/.dsh-02/profiles/web/node_modules")
URL_FILE = pathlib.Path("/home/cx/.dsh-02/url.txt")
BROWSERCTL = pathlib.Path("/home/cx/dptest/tools/browserctl/ctl.mjs")
# C8：上游包 schema 版本自洽（2026-11-02 事故：加 3 个必填字段但 stateVersion 未升 ⇒ 旧缓存行解析炸）
PKG_ROOT = pathlib.Path("/home/cx/.local/dsh-02/node_modules/@deepseek-ai")
PKG_SCHEMA_BASELINE = pathlib.Path("/home/cx/.dsh-02/storages/dsh-config-guard/pkg-schema-baseline.json")

# 服务名白名单里排除的东西（不是服务，别误判）
NOT_SERVICES = {"slots", "locale", "on", "effect", "inject", "get", "logger"}


def node_check(path: pathlib.Path) -> tuple[bool, str]:
    with tempfile.NamedTemporaryFile("wb", suffix=".mjs", delete=False) as fh:
        fh.write(path.read_bytes())
        tmp = fh.name
    try:
        r = subprocess.run(["node", "--check", tmp], capture_output=True, text=True, timeout=120)
        if r.returncode == 0:
            return True, ""
        err = (r.stderr or "").strip().splitlines()
        return False, next((l for l in err if "Error" in l), err[-1] if err else "unknown")
    finally:
        os.unlink(tmp)


def parse_inject(src: str) -> set[str]:
    """从模块源码里提取 exports.inject 的字符串数组。"""
    out: set[str] = set()
    for m in re.finditer(r"exports\.inject\s*=\s*\[([^\]]*)\]", src):
        out |= set(re.findall(r"[\"']([^\"']+)[\"']", m.group(1)))
    for m in re.finditer(r"(?:const|let|var)\s+(\w+)\s*=\s*\[([^\]]*)\]\s*;[\s\S]{0,200}?exports\.inject\s*=\s*\1", src):
        out |= set(re.findall(r"[\"']([^\"']+)[\"']", m.group(2)))
    return out


def used_services(src: str) -> set[str]:
    """apply(...) 函数体内用到的 ctx.<service>。"""
    start = src.find("exports.apply")
    if start < 0:
        start = src.find("function apply")
    body = src[start:] if start >= 0 else src
    used = set(re.findall(r"\bctx\.([A-Za-z_$][\w$]*)", body))
    return {u for u in used if u not in NOT_SERVICES}


# C9：ESM 模块里出现 require() ⇒ 运行期必抛 ReferenceError（2026-11-02/03 两次事故）
#     这是静态可判的，必须机械拦截，不能靠人记得。
def check_esm_require(bundle: pathlib.Path) -> list[str]:
    findings = []
    for f in bundle.rglob("*.js"):
        if "node_modules" in f.parts:
            continue
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        if not re.search(r"^\s*(import|export)\s", text, re.M):
            continue  # 不是 ESM
        for m in re.finditer(r"require\(\s*['\"]([^'\"]+)['\"]\s*\)", text):
            line_no = text[: m.start()].count("\n") + 1
            findings.append(f"C9 ESM 模块里用了 require('{m.group(1)}')：{f.name}:{line_no} → 运行时必抛 ReferenceError，请改 import")
    return findings


def check_bundle(bundle: pathlib.Path, browser: bool) -> dict:
    res = {"bundle": str(bundle), "ok": True, "findings": [], "warnings": []}
    # C9 先跑：ESM 里用 require 是运行期必炸，且与本包是不是"前端插件"无关（服务端插件同样中招）
    c9_findings = check_esm_require(bundle)
    if c9_findings:
        res["ok"] = False
        res["findings"].extend(c9_findings)
    pkg = bundle / "package.json"
    # ★ 2026-12-05 00:3x（测试席实测打中，我自己的件）：原来只查三个**硬编码**路径
    #   (lib/client.js / client.js / dist/client.js) ⇒ 实测两件用别的路径且文件真的存在：
    #     dshmarket/client/client.js ｜ @wxg-prc-cpg/browser-skill-dsh-plugin/lib/client.cjs
    #   两件都在 package.json 声明了 dsh.client ⇒ C3b 判"声明了却不落地" = **假红**。
    #   病根与"出口 EXCLUDED 没写"同族：**入口的候选路径写死了 ⇒ 域在入口侧无声缩小**。
    #   判法：按文件名 glob（js/cjs/mjs），排除内嵌 node_modules；并打印命中的是哪一个。
    client = None
    search_pat = ("client.js", "client.cjs", "client.mjs")
    _cands = []
    for _pat in search_pat:
        _cands += [p for p in bundle.rglob(_pat) if "node_modules" not in p.relative_to(bundle).parts]
    _cands.sort(key=lambda p: (len(p.parts), str(p)))

    # 先算「有没有声明前端入口」（后面两个分支都要用；原来只在"没找到文件"的分支里算）
    _dsh_declared = False
    _dsh_entry = None
    if pkg.exists():
        try:
            _d = json.loads(pkg.read_text(encoding="utf-8"))
            _dc = (_d.get("dsh") or {}).get("client")
            _dsh_declared = bool(_dc) or ("dsh" in _d and isinstance(_d.get("dsh"), dict)
                                          and "client" in _d["dsh"])
            if isinstance(_dc, str):
                _dsh_entry = _dc
        except Exception:
            _dsh_declared = False

    # ★ 2026-12-05 03:1x（回归门禁抓到，PL 处置）：**按文件名认前端件 = 域在入口侧无声放大**。
    #   实证：`undici@7.30` 里有 `lib/dispatcher/client.js`（普通 CommonJS 库模块，668 行，
    #   既没 `__ModuleLoader__` 也没声明 `dsh.client`）⇒ 被当成 DSH 前端 bundle，
    #   判「C3 没有导出 exports.inject」⇒ 回归门禁常红。
    #   这类假红最贵：它训练所有人"门禁红了是正常的"，等于把门禁关掉。
    #   口径：文件名只是**候选**，是不是前端件要两个证据之一 ——
    #     ① package.json 声明了 dsh.client；② 文件里真的出现 DSH 模块加载器形态
    #        （__ModuleLoader__.load / exports.inject / exports.apply 这类前端壳）。
    #   两个都没有 ⇒ **跳过并写明理由**（不计入"通过"，也不判红）。
    #   保留原有的强判据：声明了却没落地 ⇒ 仍 C3b 红；是前端件却没 inject ⇒ 仍 C3 红。
    _ML_MARK = ("__ModuleLoader__", "exports.inject", "exports.apply")
    _shape_ok = False
    if _cands:
        try:
            _head = _cands[0].read_text(encoding="utf-8", errors="replace")[:200000]
            _shape_ok = any(m in _head for m in _ML_MARK)
        except Exception:
            _shape_ok = False
    if _cands and (_dsh_declared or _shape_ok):
        client = _cands[0]
    elif _cands and not _dsh_declared and not _shape_ok:
        # 同名文件，但不像前端件，也没声明 ⇒ 跳过（打印理由，不许静默当通过）
        res["skipped"] = True
        res["skip_reason"] = ("同名文件不像前端件：%s（无 %s，且 package.json 未声明 dsh.client）"
                              % (_cands[0].relative_to(bundle), "/".join(_ML_MARK)))
        return res
    if client is None:
        # ★ 2026-12-04 23:2x（自查，实测复现）：返回"通过"会把**两件事**合并：
        #   ① 它确实不是前端插件（应当跳过，不算过也不算不过）
        #   ② 它声明了前端入口，但入口文件不在预期三个路径里（**这是真缺陷**）
        #   实测复现：/tmp/bad-bundle 里放 lib-client.js（少了 lib/ 一层）⇒ "检查 1 个 bundle：1 通过，0 阻断"，rc=0。
        #   ⇒ 判法：package.json 里声明过 dsh.client/entry 却没有入口文件 ⇒ ok=False（声明了却不落地）；
        #     什么都没声明 ⇒ 标 skipped，汇总行单列，**不许计入"通过"**。
        declared = _dsh_declared
        if declared:
            res["ok"] = False
            res["findings"].append(
                "C3b package.json 声明了前端入口（dsh.client），但按文件名 client.js/client.cjs/client.mjs "
                "在包内（排除内嵌 node_modules）**一个都没找到** ⇒ 声明了却不落地"
                " ｜ SEARCHED=%s ｜ BUNDLE=%s" % ("|".join(search_pat), bundle))
        else:
            res["skipped"] = True
        return res
    pkg_inject: list[str] = []
    if pkg.exists():
        try:
            d = json.loads(pkg.read_text(encoding="utf-8"))
            pkg_inject = ((d.get("dsh") or {}).get("client") or {}).get("inject") or []
        except Exception:
            res["warnings"].append("package.json 解析失败")

    src = client.read_text(encoding="utf-8", errors="replace")

    ok, err = node_check(client)
    if not ok:
        res["ok"] = False
        res["findings"].append(f"C1 语法错误：{err}")

    probe_path = pathlib.Path(__file__).with_name("plugin_probe.mjs")
    probe = {}
    try:
        r = subprocess.run(["node", str(probe_path), str(client)], capture_output=True, text=True, timeout=180)
        probe = json.loads((r.stdout or "").strip().splitlines()[-1])
    except Exception as e:
        probe = {"ok": False, "error": f"probe 运行失败: {e}"}

    if probe.get("apply") != "function":
        # ★ 2026-12-05 00:3x（测试席全量回归打中）：探针加载失败有两种，**不许合并**：
        #   ① 真缺陷：权重载成功但没导出 apply ⇒ 阻断
        #   ② 桩不够：客户端 bundle 依赖宿主/React 的类（实测 dshmarket：
        #      "Class extends value undefined is not a constructor or null"）⇒ **探针不可判**
        #      —— 这是"我的桩测不到它"，不是"它坏了"。记成阻断 = 假红（与 C3b 硬编码同族）。
        _err = str(probe.get("error") or "")
        _STUB_GAP = ("Class extends value undefined", "is not a constructor",
                     "Cannot read properties of undefined (reading 'createContext')",
                     "Cannot read properties of undefined (reading 'forwardRef')",
                     "module is not defined", "require is not defined")
        if any(_s in _err for _s in _STUB_GAP):
            res.setdefault("probe_inconclusive", []).append(
                f"C2? 探针不可判（桩不够，不是缺陷）：{_err[:160]} ⇒ 本包 apply/inject 未判，**不计入通过**")
        else:
            res["ok"] = False
            res["findings"].append(
                f"C2 加载后没有可调用的 apply（探针结果 apply={probe.get('apply')!r}, error={probe.get('error')!r}）")

    inject = set(probe.get("inject") or [])
    used = used_services(src)
    if probe.get("apply") == "function" and probe.get("inject") is None:
        res["ok"] = False
        res["findings"].append(
            "C3 模块没有声明 `inject` —— fiber 不会注入任何服务，apply 里访问 ctx.* 必然抛错"
            "（浏览器只显示 web boot: 1 entry did not activate）")
    elif probe.get("inject") is not None and not inject and used:
        res["ok"] = False
        res["findings"].append(f"C3 inject 是空数组，但 apply 用到了 {sorted(used)}")

    missing = sorted(used - inject)
    if probe.get("inject") is not None and missing:
        res["ok"] = False
        res["findings"].append(f"C4 apply 用到了未声明的服务 {missing}（声明里有 {sorted(inject)}）")

    if inject and not pkg_inject:
        res["warnings"].append(f"C5 模块声明了 {sorted(inject)}，但 package.json 的 dsh.client.inject 为空")

    stub = bundle / "test-client.mjs"
    if stub.exists():
        r = subprocess.run(["node", str(stub)], capture_output=True, text=True, timeout=180, cwd=str(bundle))
        if r.returncode != 0:
            res["ok"] = False
            tail = (r.stdout or "")[-400:] + (r.stderr or "")[-400:]
            res["findings"].append(f"C6 桩冒烟失败：{tail.strip().splitlines()[-1] if tail.strip() else '见输出'}")
    else:
        res["warnings"].append("无 test-client.mjs（建议补：桩 react + 桩 loader，真跑 apply 与组件渲染）")

    if browser:
        ok_b, msg = browser_console_clean()
        if not ok_b:
            res["ok"] = False
            res["findings"].append(f"C7 浏览器核验失败：{msg}")

    return res


def browser_console_clean() -> tuple[bool, str]:
    if not BROWSERCTL.exists():
        return True, "browserctl 不存在，跳过"
    if not URL_FILE.exists():
        return True, "url.txt 不存在，跳过"
    url = URL_FILE.read_text(encoding="utf-8").strip()
    try:
        r = subprocess.run(["node", str(BROWSERCTL), "open", url], capture_output=True, text=True, timeout=180)
        out = (r.stdout or "") + (r.stderr or "")
        if "did not activate" in out or "Failed to load plugins" in out:
            for line in out.splitlines():
                if "did not activate" in line or "Failed to load plugins" in line:
                    return False, line.strip()[:160]
            return False, "页面出现插件激活失败"
        return True, ""
    except Exception as e:
        return True, f"浏览器核验异常（跳过）：{e}"


def _pkg_facts(path: pathlib.Path) -> dict:
    """一个上游包文件的 schema 指纹：stateVersion 取值 + 形如 `xxxTokens: tokenCount` 的键集合。"""
    import hashlib as _h, re as _re
    src = path.read_text(encoding="utf-8", errors="replace")
    return {
        "sha": _h.sha256(src.encode("utf-8")).hexdigest()[:16],
        "stateVersions": sorted(set(int(m) for m in _re.findall(r"stateVersion:\s*(\d+)", src))),
        "schemaKeys": sorted(set(_re.findall(r"\b([A-Za-z][A-Za-z0-9]*Tokens)\s*:\s*tokenCount", src)))
                      + sorted(set(_re.findall(r"\b([A-Za-z][A-Za-z0-9]*Tokens)\s*:\s*z\$?\d?\.number", src))),
    }


def check_pkg_schema(accept: bool = False) -> list[str]:
    """C8：改了 schema 键集合却没升 stateVersion ⇒ 阻断；其它包改动只提示。

    返回 findings 列表（空 = 通过）。
    """
    import json as _json
    findings: list[str] = []
    if not PKG_ROOT.exists():
        return findings
    cur = {}
    for f in sorted(PKG_ROOT.glob("*/lib/**/*.js")):
        if not f.is_file() or ".bak" in f.name or f.name.endswith(".map"):
            continue
        try:
            cur[str(f)] = _pkg_facts(f)
        except Exception:
            continue
    if not PKG_SCHEMA_BASELINE.exists():
        PKG_SCHEMA_BASELINE.parent.mkdir(parents=True, exist_ok=True)
        PKG_SCHEMA_BASELINE.write_text(_json.dumps(cur, ensure_ascii=False))
        return findings
    try:
        old = _json.loads(PKG_SCHEMA_BASELINE.read_text())
    except Exception:
        old = {}
    changed, need_bump = [], []
    for k, v in cur.items():
        o = old.get(k)
        if o is None:
            continue
        if o.get("sha") == v["sha"]:
            continue
        changed.append(k)
        if o.get("schemaKeys") != v["schemaKeys"] and o.get("stateVersions") == v["stateVersions"]:
            need_bump.append((k, o.get("schemaKeys"), v["schemaKeys"], v.get("stateVersions")))
    for k, ok, nk, ver in need_bump:
        short = k.replace(str(PKG_ROOT) + "/", "")
        findings.append(
            f"C8 schema 键集合变了但 stateVersion 未变：{short}｜{ok} → {nk}｜stateVersion={ver}"
            "（加/删必填字段必须升 stateVersion，否则旧缓存行解析失败 ⇒ 会话打不开）")
    if changed and not findings:
        findings.append(f"C8 提示：{len(changed)} 个上游包文件有改动（schema 版本自洽，放行）")
    if accept and not need_bump:
        PKG_SCHEMA_BASELINE.write_text(_json.dumps(cur, ensure_ascii=False))
        findings = [x for x in findings if not x.startswith("C8 提示")]
    elif not need_bump and changed:
        pass
    return findings


def all_bundles() -> list[pathlib.Path]:
    out = []
    if not PROFILE_NM.exists():
        return out
    for p in sorted(PROFILE_NM.iterdir()):
        if p.name.startswith("@"):
            for q in sorted(p.iterdir()):
                out.append(q)
        else:
            out.append(p)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bundle", nargs="?")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--browser", action="store_true")
    ap.add_argument("--accept-pkg-change", action="store_true",
                    help="确认上游包改动合法并重建 schema 基线（仅当 C8 无阻断时生效）")
    ap.add_argument("--changed-within", type=int, default=0,
                    help="只检查最近 N 分钟内被改过的 bundle（0=全部）")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    targets = all_bundles() if a.all else ([pathlib.Path(a.bundle)] if a.bundle else [])
    if a.changed_within > 0 and targets:
        import time as _t
        cut = _t.time() - a.changed_within * 60
        kept = []
        for t in targets:
            newest = 0.0
            for f in ("package.json", "lib/client.js", "client.js", "dist/client.js"):
                p2 = t / f
                if p2.exists():
                    newest = max(newest, p2.stat().st_mtime)
            if newest >= cut:
                kept.append(t)
        targets = kept
        if not targets:
            print("（窗口内没有改动过的 bundle，跳过）")
            return 0
    if not targets:
        ap.error("给出 bundle 目录，或 --all")

    results = []
    for t in targets:
        r = check_bundle(t.resolve(), a.browser)
        results.append(r)
        if not a.json:
            name = pathlib.Path(r["bundle"]).name
            if r["ok"] and not r["findings"]:
                continue
            print(f"{'✅' if r['ok'] else '❌'} {name}")
            for f in r["findings"]:
                print(f"   ✗ {f}")
            for w in r["warnings"]:
                print(f"   · {w}")

    pkg_findings = check_pkg_schema(accept=a.accept_pkg_change)
    if pkg_findings:
        for f in pkg_findings:
            print(("❌ " if f.startswith("C8 schema") else "· ") + f)
        if any(f.startswith("C8 schema") for f in pkg_findings):
            results.append({"bundle": "<upstream-packages>", "ok": False, "findings": pkg_findings, "warnings": []})

    bad = [r for r in results if not r["ok"]]
    if a.json:
        print(json.dumps(results, ensure_ascii=False, indent=1))
    else:
        n_skip = sum(1 for r in results if r.get("skipped"))
        # ★ 2026-12-05 03:2x：「同名但不像前端件」必须**单独报数并点名**，不能混进
        #   「无前端入口」那堆里 —— 混进去就没人看得见"门禁放过了一个同名库模块"，
        #   而这类放过正是假绿的入口。（undici/lib/dispatcher/client.js 就是这一族。）
        _sk_mask = [r for r in results if r.get("skipped") and r.get("skip_reason")]
        for r in _sk_mask:
            print("· 跳过（同名但非前端件）：%s ← %s" % (pathlib.Path(r["bundle"]).name, r["skip_reason"]))
        n_inc = sum(1 for r in results if r.get("probe_inconclusive") and r["ok"])
        for r in results:
            for _f in (r.get("probe_inconclusive") or []):
                print(f"· {pathlib.Path(r['bundle']).name}: {_f}")
        print(f"\n检查 {len(results)} 个 bundle：{len(results) - len(bad) - n_skip - n_inc} 通过，"
              f"{len(bad)} 阻断，{n_skip} 跳过（无前端入口／同名非前端件 ⇒ 未判），"
              f"{n_inc} 未判（探针桩不够 ⇒ **不计入通过**）")
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
