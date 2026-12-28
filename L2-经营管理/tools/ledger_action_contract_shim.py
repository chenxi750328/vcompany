#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ledger_action_contract_shim —— 让 `from ledger_action_contract_shim import check_write` 可用。

为什么要有这个 shim：声明表真源是 `tools/ledger-action-contract.py`（带连字符，不能直接 import）。
本文件只做一件事：把真源的 `check_write` 暴露成可导入的名字，**不复制任何枚举**
（复制枚举就是"第二份真源"，必然漂移 —— 今晚的教训）。
"""
from __future__ import annotations

import importlib.util
import os

_HERE = os.path.dirname(os.path.abspath(__file__))
_SRC = os.path.join(_HERE, "ledger-action-contract.py")


def _load():
    spec = importlib.util.spec_from_file_location("_ledger_action_contract", _SRC)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_mod = _load()
check_write = _mod.check_write
DECLARED = _mod.DECLARED
EXEMPT = _mod.EXEMPT
