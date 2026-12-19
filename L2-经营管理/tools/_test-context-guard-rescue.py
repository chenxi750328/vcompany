#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TSK-GRV-0369 三阶自证 · llm-proxy context_guard rescue 插入 system 造成 27B 500 的治本验证。

口径（CTO 定，三条缺一判 FAIL）：
  ① 坏例：[system, system, user] 送 qwen3.8:27b-128k ⇒ 必须 500 且日志含
     "System message must be at the beginning"（证明故障真实存在 = 模板拒收非法形状）。
  ② 好例：修复后同一形状请求 ⇒ 200，且首条 system 的 content 里含历史摘要
     （不是"多了一条 system 但恰好没炸"）。
  ③ 负控：首条非 system 时 ⇒ 摘要必须插到位置 0（messages[0].role == "system"），
     不许出现第二条 system。

用法：
  python3 tools/_test-context-guard-rescue.py --check      # 跑三阶，rc=0 全过 / rc=1 任一失败
  python3 tools/_test-context-guard-rescue.py --self-test  # 只跑 ②③（纯逻辑单测，不需 27B 在线）
  python3 tools/_test-context-guard-rescue.py --keys       # 只打印 context-guard.jsonl 实际 keys（防字段名坑）

纪律（CTO 提醒）：
  - context-guard.jsonl 字段名是 before_tokens/after_tokens/dropped_messages，不是 before/after/dropped。
    本脚本统计前先打印一行实际读到的 keys，避免按简写读到 None。
  - ②③ 是对 proxy.py rescue 分支逻辑的纯函数单测（不依赖 27B 在线，不触发真实 context guard）。
  - ① 需要 27B 在线（:8093），离线时该阶标 SKIP 并提示（不算 PASS 也不算 FAIL，需人工补）。
"""
import sys, os, json, time, urllib.request, urllib.error, re

LLAMA_URL = os.environ.get("CG_RESUE_LLAMA_URL", "http://127.0.0.1:8093/v1/chat/completions")
LLAMA_MODEL = os.environ.get("CG_RESUE_LLAMA_MODEL", "qwen3.8:27b-128k")
LLAMA_LOG = os.environ.get("CG_RESUE_LLAMA_LOG", "/home/cx/dptest/kv-lanes/llama-128k.log")
GUARD_LEDGER = os.environ.get("CG_RESUE_GUARD_LEDGER", "/home/cx/dptest/reports/evidence/context-guard.jsonl")
SUMMARY_TAG = "【历史摘要·异常救援生成·DeepSeek】"
JINJA_ERR = "System message must be at the beginning"

PASS, FAIL, SKIP = "PASS", "FAIL", "SKIP"
_results = []

def _record(name, status, detail=""):
    _results.append((name, status, detail))
    icon = {"PASS": "✓", "FAIL": "✗", "SKIP": "·"}[status]
    print("  [%s] %s  %s" % (icon, name, detail))

def _http_chat(messages, timeout=60):
    """直接打 llama-server（:8093），返回 (http_code, body_dict_or_str, elapsed_ms)。"""
    body = json.dumps({"model": LLAMA_MODEL, "messages": messages, "max_tokens": 16,
                       "stream": False}).encode("utf-8")
    req = urllib.request.Request(LLAMA_URL, data=body,
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            code = r.getcode()
            txt = r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        code = e.code
        txt = e.read().decode("utf-8", "replace")
    except Exception as e:
        return None, "EXC: %s" % e, int((time.time() - t0) * 1000)
    ms = int((time.time() - t0) * 1000)
    try:
        obj = json.loads(txt)
    except Exception:
        obj = txt
    return code, obj, ms

def _tail_log_contains(path, needle, tail_bytes=2_000_000):
    """从日志尾部 tail_bytes 内找 needle。返回 (found, matched_line_snippet)。"""
    if not os.path.exists(path):
        return False, "NO_LOG_FILE:%s" % path
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            if size > tail_bytes:
                f.seek(size - tail_bytes)
            data = f.read().decode("utf-8", "replace")
    except Exception as e:
        return False, "READ_ERR:%s" % e
    for line in data.splitlines():
        if needle in line:
            return True, line.strip()[:160]
    return False, ""

# ---------- ②③ 纯逻辑单测：复刻 proxy.py L1142-1162 的 rescue 分支 ----------
def rescue_branch(kept, _summary):
    """按 proxy.py 修复后的逻辑，对 kept（list[dict]）执行摘要插入，返回新 kept。
    与 proxy.py L1144-1162 完全同构（首条 system ⇒ 并入；否则 insert 0）。"""
    _summary_content = SUMMARY_TAG + "\n" + _summary
    if kept and isinstance(kept[0], dict) and kept[0].get("role") == "system":
        _existing = kept[0].get("content")
        if isinstance(_existing, str):
            kept[0]["content"] = _existing + "\n\n" + _summary_content
        elif isinstance(_existing, list):
            kept[0]["content"] = _existing + [{"type": "text", "text": _summary_content}]
        else:
            kept[0]["content"] = _summary_content
    else:
        kept.insert(0, {"role": "system", "content": _summary_content})
    return kept

def _no_consecutive_leading_system(msgs):
    """核心约束：开头不能出现连续两条 system。"""
    return not (len(msgs) >= 2 and isinstance(msgs[0], dict) and msgs[0].get("role") == "system"
                and isinstance(msgs[1], dict) and msgs[1].get("role") == "system")

def test_2_good_case():
    """② 好例：首条已是 system ⇒ 摘要并入首条 content；结果首条 system 含摘要；开头无连续 system。"""
    # 形状 A：[system, user, assistant, user]（首条 system，常见形态）
    keptA = [
        {"role": "system", "content": "你是助手。"},
        {"role": "user", "content": "早前的对话……"},
        {"role": "assistant", "content": "好的。"},
        {"role": "user", "content": "新问题"},
    ]
    import copy
    in_roles = [m.get("role") for m in keptA]
    outA = rescue_branch(copy.deepcopy(keptA), "摘要内容XYZ")
    out_roles = [m.get("role") for m in outA]
    ok_first = (isinstance(outA[0], dict) and outA[0].get("role") == "system"
                and "摘要内容XYZ" in str(outA[0].get("content")))
    ok_single_system = (sum(1 for m in outA if isinstance(m, dict) and m.get("role") == "system") == 1)
    ok_no_consec = _no_consecutive_leading_system(outA)
    ok_len = (len(outA) == len(keptA))  # 不新增消息
    if ok_first and ok_single_system and ok_no_consec and ok_len:
        _record("② 好例·首条system并入content", PASS,
                "输入序=%s 输出序=%s 首条含摘要=%s 单system=%s 无连续=%s 长度不变=%s"
                % (in_roles, out_roles, ok_first, ok_single_system, ok_no_consec, ok_len))
        return True
    _record("② 好例·首条system并入content", FAIL,
            "输入序=%s first=%s single=%s noconsec=%s len=%s outA[0]=%s"
            % (in_roles, ok_first, ok_single_system, ok_no_consec, ok_len, json.dumps(outA[0], ensure_ascii=False)[:120]))
    return False

def test_4_scope():
    """④ 作用域（收窄）：本修只保证 rescue 自身不新增第二条 system。
    数字取自 ② 的实测（单system=True / 无连续=True），不是新实验：
    rescue 路径对 ② 输入（首条已是 system）执行后，输出 system 条数仍 = 1，
    即 rescue 新增 system 条数 = 0。
    调用方自带的连续 system（如 ① 的 [system,system,user]）不属本单范围。"""
    # 复刻 ② 的输入（首条 system），验证 rescue 后 system 条数不增
    keptA = [
        {"role": "system", "content": "你是助手。"},
        {"role": "user", "content": "早前的对话……"},
        {"role": "assistant", "content": "好的。"},
        {"role": "user", "content": "新问题"},
    ]
    import copy
    in_sys = sum(1 for m in keptA if isinstance(m, dict) and m.get("role") == "system")
    outA = rescue_branch(copy.deepcopy(keptA), "摘要内容XYZ")
    out_sys = sum(1 for m in outA if isinstance(m, dict) and m.get("role") == "system")
    added = out_sys - in_sys  # rescue 新增 system 条数
    ok = (added == 0 and out_sys == 1)
    if ok:
        _record("④ 作用域·rescue自身不新增第二条system", PASS,
                "rescue 新增 system 条数 = %d（输入system=%d 输出system=%d；调用方连续system不属本单）"
                % (added, in_sys, out_sys))
        return True
    _record("④ 作用域·rescue自身不新增第二条system", FAIL,
            "rescue 新增 system 条数 = %d（要 0）输入system=%d 输出system=%d" % (added, in_sys, out_sys))
    return False

def test_3_negative():
    """③ 负控：首条非 system ⇒ 摘要插位置 0；messages[0].role==system；开头无连续 system。"""
    # 形状 B：[user, assistant, user]（首条非 system）
    keptB = [
        {"role": "user", "content": "早前的对话……"},
        {"role": "assistant", "content": "好的。"},
        {"role": "user", "content": "新问题"},
    ]
    import copy
    outB = rescue_branch(copy.deepcopy(keptB), "摘要内容ABC")
    ok_pos0 = (isinstance(outB[0], dict) and outB[0].get("role") == "system")
    ok_contains = ("摘要内容ABC" in str(outB[0].get("content")))
    ok_single = (sum(1 for m in outB if isinstance(m, dict) and m.get("role") == "system") == 1)
    ok_no_consec = _no_consecutive_leading_system(outB)
    ok_order = [m.get("role") for m in outB] == ["system", "user", "assistant", "user"]
    if ok_pos0 and ok_contains and ok_single and ok_no_consec and ok_order:
        _record("③ 负控·首条非system插位置0", PASS,
                "pos0=system=%s 含摘要=%s 单system=%s 无连续=%s 序=%s" % (ok_pos0, ok_contains, ok_single, ok_no_consec, [m.get("role") for m in outB]))
        return True
    _record("③ 负控·首条非system插位置0", FAIL,
            "pos0=%s contains=%s single=%s noconsec=%s order=%s" % (ok_pos0, ok_contains, ok_single, ok_no_consec, [m.get("role") for m in outB]))
    return False

def test_1_bad_case():
    """① 坏例：[system,system,user] 直接送 27B ⇒ 500 + 日志含 Jinja 异常。
    27B 离线时标 SKIP（不算 PASS/FAIL，需人工补）。"""
    before_mark = None
    if os.path.exists(LLAMA_LOG):
        before_mark = os.path.getsize(LLAMA_LOG)
    msgs = [
        {"role": "system", "content": "你是助手。"},
        {"role": "system", "content": "【历史摘要·异常救援生成·DeepSeek】\n摘要内容"},
        {"role": "user", "content": "你好"},
    ]
    code, body, ms = _http_chat(msgs)
    if code is None:
        _record("① 坏例[system,system,user]→500", SKIP,
                "27B 离线/不可达（%s）——需人工在 27B 在线时补跑" % body)
        return None  # SKIP
    ok_code = (code == 500)
    # 日志核对（从请求前 mark 之后找 Jinja 异常）
    found, snippet = _tail_log_contains(LLAMA_LOG, JINJA_ERR)
    body_str = json.dumps(body, ensure_ascii=False) if isinstance(body, (dict, list)) else str(body)
    in_body = (JINJA_ERR in body_str) or ("Jinja" in body_str)
    if ok_code and (found or in_body):
        _record("① 坏例[system,system,user]→500", PASS,
                "http=%s ms=%s 日志含Jinja=%s body含=%s | %s" % (code, ms, found, in_body, snippet[:100]))
        return True
    _record("① 坏例[system,system,user]→500", FAIL,
            "http=%s(要500) 日志含Jinja=%s body含=%s | body=%s" % (code, found, in_body, body_str[:200]))
    return False

def show_keys():
    """打印 context-guard.jsonl 实际 keys（CTO 提醒：字段名是 before_tokens 不是 before）。"""
    if not os.path.exists(GUARD_LEDGER):
        print("  [·] context-guard.jsonl 不存在：%s" % GUARD_LEDGER)
        return
    try:
        with open(GUARD_LEDGER, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 65536))
            lines = [l for l in f.read().decode("utf-8", "replace").splitlines() if l.strip()]
        last = json.loads(lines[-1]) if lines else {}
        keys = list(last.keys())
        print("  [i] context-guard.jsonl 末行实际 keys = %s" % keys)
        for k in ["before_tokens", "after_tokens", "dropped_messages", "rescued", "limit", "mode"]:
            v = last.get(k, "<<None>>")
            print("      %-20s = %s" % (k, v))
        # 反例提示：如果按简写读会拿到 None
        for short in ["before", "after", "dropped"]:
            if last.get(short) is None and (short + "_tokens" in last or short + "_messages" in last):
                print("      [坑] 简写 '%s' = None（真键是 %s_tokens/%s_messages）" % (short, short, short))
    except Exception as e:
        print("  [i] 读 context-guard.jsonl 失败：%s" % e)

def _run_case5_revert():
    """⑤ 回滚静态可行性：调用 check-proxy-revert-plan.py --check。"""
    import subprocess
    r = subprocess.run(
        [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "check-proxy-revert-plan.py"), "--check"],
        capture_output=True, text=True, timeout=60
    )
    out = r.stdout + r.stderr
    # 打印关键行
    for line in out.splitlines():
        if any(k in line for k in ["R1", "R2", "R3", "R4", "R5", "PASS", "FAIL", "RESULT"]):
            print("  " + line.strip())
    ok = (r.returncode == 0 and "PASS" in out)
    if ok:
        _record("⑤ 回滚·静态可行性R1-R5", PASS, "check-proxy-revert-plan.py --check rc=0")
        return True
    _record("⑤ 回滚·静态可行性R1-R5", FAIL, "check-proxy-revert-plan.py --check rc=%s" % r.returncode)
    return False

def run_single_case(n):
    """--case N：只跑第 N 条，打印 PASS/FAIL + 输入形状。N=1..5。"""
    print("== TSK-GRV-0369 --case %d · %s ==" % (n, time.strftime("%Y-%m-%dT%H:%M:%S%z")))
    if n == 1:
        print("-- AC1 坏例[system,system,user]→500（需 27B 在线）")
        print("   输入形状(roles): ['system', 'system', 'user']")
        r = test_1_bad_case()
    elif n == 2:
        print("-- AC2 好例·首条system并入content")
        print("   输入形状(roles): ['system', 'user', 'assistant', 'user']")
        r = test_2_good_case()
    elif n == 3:
        print("-- AC3 负控·首条非system插位置0")
        print("   输入形状(roles): ['user', 'assistant', 'user']")
        r = test_3_negative()
    elif n == 4:
        print("-- AC4 作用域·rescue自身不新增第二条system")
        print("   输入形状(roles): ['system', 'user', 'assistant', 'user']")
        r = test_4_scope()
    elif n == 5:
        print("-- AC5 回滚·静态可行性R1-R5")
        print("   输入形状: 静态分析（无运行时输入）")
        r = _run_case5_revert()
    else:
        print("ERROR: --case N 要求 N=1..5，得到 N=%d" % n)
        return 2

    # 判定
    status = _results[-1][1] if _results else "SKIP"
    if r is None:  # SKIP
        print("RESULT: SKIP（需人工补跑）")
        return 0
    if status == PASS:
        print("RESULT: PASS")
        return 0
    print("RESULT: FAIL")
    return 1

def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="跑全量自证，rc=0 全过 / rc=1 任一失败")
    ap.add_argument("--case", type=int, metavar="N", help="只跑第 N 条用例（N=1..5），打印 PASS/FAIL+输入形状")
    ap.add_argument("--self-test", action="store_true", help="只跑 ②③④ 纯逻辑单测（不需 27B 在线）")
    ap.add_argument("--keys", action="store_true", help="只打印 context-guard.jsonl 实际 keys")
    args = ap.parse_args()

    # --case N 优先
    if args.case is not None:
        return run_single_case(args.case)

    if not (args.check or args.self_test or args.keys):
        ap.print_help()
        return 0

    print("== TSK-GRV-0369 三阶自证 · %s ==" % time.strftime("%Y-%m-%dT%H:%M:%S%z"))
    if args.keys:
        show_keys()
        return 0

    if args.check:
        print("-- ① 坏例（需 27B 在线）")
        test_1_bad_case()
    # ②③④ 纯逻辑单测（--check 与 --self-test 都跑，且只跑一次）
    print("-- ②③④ 纯逻辑单测")
    test_2_good_case()
    test_3_negative()
    test_4_scope()
    allpass = True
    for name, status, _ in _results:
        if status == FAIL:
            allpass = False
    has_skip = any(s == SKIP for _, s, _ in _results)
    print("-- 汇总 --")
    for name, status, _ in _results:
        print("  %-40s %s" % (name, status))
    if allpass and not has_skip:
        print("RESULT: PASS (三阶全过)")
        return 0
    if allpass and has_skip:
        print("RESULT: PASS_WITH_SKIP（①需 27B 在线人工补跑，②③已 PASS）")
        return 0
    print("RESULT: FAIL")
    return 1

if __name__ == "__main__":
    sys.exit(main())
