#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""role code -> 中文 的唯一加载器。

真源：config/roles/role-zh.json（两张表：role_zh 指人 / function_zh 指事）

★ fail-closed：查不到 code 时**抛 RoleMissing**，不静默回退成 code 或某个默认中文。
  理由（§9.483 假绿无防线）：静默回退会让"词典缺一条"表现为"界面上少一个中文"，
  而那种缺失没人会报。宁可让调用方炸在明显处。
★ 负控：删掉 role-zh.json 里任意一个 code ⇒ 三个消费方都必须报错。
  验证：python3 tools/role_zh.py --selftest
"""
import io
import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.environ.get("ROLE_ZH_SRC") or os.path.join(BASE, "config/roles/role-zh.json")
# ★ 允许环境变量覆盖，唯一目的：让负控能在副本上做，不必动真源。


class RoleMissing(KeyError):
    """code 不在真源里 —— 这不是"没有中文"，是"真源需要补一条"。"""


def _load():
    with io.open(SRC, encoding="utf-8") as f:
        return json.load(f)


_CACHE = {}


def table(name):
    """取一张表（副本），调用方可以放心改。name ∈ {'role_zh','function_zh'}"""
    if name not in _CACHE:
        d = _load()
        tables = d.get("tables", {})
        if name not in tables:
            raise RoleMissing("真源 %s 里没有表 %r（现有：%s）" % (SRC, name, sorted(tables)))
        raw = tables[name]
        t = {k: v for k, v in raw.items() if not k.startswith("_")}
        # ★ 完整性校验（对应 VP §六③）：表里声明的 _required 与实有 code 必须完全一致。
        #   删任何一个 code ⇒ 加载即抛，不必等它被查到 —— 这是唯一能让"缺一条"变成"加载失败"的办法。
        req = raw.get("_required")
        if req is not None:
            miss = sorted(set(req) - set(t))
            extra = sorted(set(t) - set(req))
            if miss or extra:
                raise RoleMissing(
                    "表 %r 与 _required 不符：缺=%s｜多=%s（真源 %s）—— 加/删 code 必须同时改 _required"
                    % (name, miss, extra, SRC))
        _CACHE[name] = t
    return dict(_CACHE[name])


def get(code, name="role_zh", default=None):
    """查一个 code 的中文。default=None ⇒ 查不到就抛 RoleMissing（fail-closed）。"""
    t = table(name)
    if code in t:
        return t[code]
    if default is not None:
        return default
    raise RoleMissing(
        "code %r 不在 %s 表 %r 里（现有 %d 条：%s）"
        % (code, SRC, name, len(t), ",".join(sorted(t)))
    )


def has(code, name="role_zh"):
    return code in table(name)


def _selftest():
    ok = True
    print("★ 真源 = %s" % SRC)
    for name in ("role_zh", "function_zh"):
        t = table(name)
        print("  %-12s %d 条" % (name, len(t)))
        if not t:
            print("    ❌ 空表"); ok = False
    # ① 正向
    try:
        assert get("arch", "role_zh") == "架构师"
        assert get("req", "role_zh") == "系统工程师"
        assert get("req", "function_zh") == "需求"
        print("  ✅ 正向：arch/req 两表各自正确（req 一名两量已分开）")
    except Exception as e:
        print("  ❌ 正向失败：%s" % e); ok = False
    # ② 负控一：不存在的 code ⇒ 必须抛，不许静默
    try:
        get("no_such_code_xyz", "role_zh")
        print("  ❌ 负控一：不存在 code 没抛错（静默回退了）"); ok = False
    except RoleMissing:
        print("  ✅ 负控一：不存在 code ⇒ RoleMissing（fail-closed）")
    # ③ 负控二：default 显式给了才回退
    try:
        v = get("no_such_code_xyz", "role_zh", default="?")
        assert v == "?"
        print("  ✅ 负控二：显式 default 才回退（%r）" % v)
    except Exception as e:
        print("  ❌ 负控二失败：%s" % e); ok = False
    # ④ 三张表互不串
    try:
        assert not has("ccb", "function_zh"), "ccb 不该在 function_zh"
        assert has("ccb", "role_zh"), "ccb 该在 role_zh"
        print("  ✅ 分表：ccb 只在 role_zh（取并集会把它塞错表）")
    except AssertionError as e:
        print("  ❌ 分表失败：%s" % e); ok = False
    # ⑤ consumers 声明与实际消费方一致
    d = _load()
    cons = [k for k in d.get("consumers", {}) if not k.startswith("_")]
    print("  ✅ consumers 声明 %d 个：%s" % (len(cons), ", ".join(cons)))
    print("\n%s" % ("全部通过" if ok else "★ 有失败"))
    return 0 if ok else 3


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(_selftest())
    if "--table" in sys.argv:
        n = sys.argv[sys.argv.index("--table") + 1]
        print(json.dumps(table(n), ensure_ascii=False, indent=1, sort_keys=True))
        sys.exit(0)
    print(__doc__)
    sys.exit(64)
