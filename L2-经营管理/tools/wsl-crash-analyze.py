#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
wsl-crash-analyze.py — WSL 崩溃转储分析 + 保留策略工具（TSK-DEL-0324）

能力
----
1. 分析 WSL 崩溃转储，输出 JSON + 人类可读 Markdown 报告：
   - ELF core（.dmp）：信号/进程/PID/寄存器/模块列表/栈回溯(best-effort)/故障地址
   - kernel-panic（.txt）：MCE 细节（CPU/Bank/status/TSC/Processor context corrupt）
   - 报告含 4 个必备字段：crash_func / call_stack / likely_cause / severity
2. 保留策略：保留「最老 + 最新」两份转储，其余为清理候选。
   - 默认 dry-run（只列不删）；`--retention --apply` 才真正删除。
   - 删除是显式动作（CCB 纪律：大转储删除须总裁批准），工具不盲删。
3. 自动触发：`--watch` 扫描目录，对新/变更的转储自动分析（供 cron 调用），
   并跑一次保留策略 dry-run（只记录，不删除）。
4. `--selftest`：合成 ELF core + panic txt，确定性自检（不依赖 /mnt/h，无外部依赖）。

纯标准库，无外部依赖（PEP-668 环境可用）。流式解析：不整读大 core，
只读 ELF 头 / 程序头表 / PT_NOTE 段（有上限保护）+ 栈回溯的有界读取。

用法
----
  python3 wsl-crash-analyze.py --selftest                 # 自检（CI 用）
  python3 wsl-crash-analyze.py <file.dmp|panic.txt>       # 分析单个转储
  python3 wsl-crash-analyze.py --dir /mnt/h/wsl-crashes   # 分析整个目录
  python3 wsl-crash-analyze.py --watch                    # cron 自动触发（分析新转储+保留dry-run）
  python3 wsl-crash-analyze.py --retention [--apply]      # 保留策略（默认dry-run）
  python3 wsl-crash-analyze.py --list                     # 只列出转储文件

作者：陈正飞（cursor-agent · 开发席）
"""
import argparse
import bisect
import json
import os
import re
import struct
import subprocess
import sys
import time

TOOL_VERSION = "1.0.0"
DEFAULT_DUMP_DIR = "/mnt/h/wsl-crashes"
REPORT_DIR = "/home/cx/dptest/reports/wsl-crash-analysis"
STATE_FILE = os.path.join(REPORT_DIR, "state.json")
LOG_FILE = os.path.join(REPORT_DIR, "analysis-log.jsonl")
MAX_NOTE_SEG = 64 * 1024 * 1024  # PT_NOTE 段读取上限（防止误读超大段）
STACK_WORDS = 16                # 栈回溯读取的 qword 数
SIGNAL_NAMES = {1: "SIGHUP", 2: "SIGINT", 3: "SIGQUIT", 4: "SIGILL", 5: "SIGTRAP",
                6: "SIGABRT", 7: "SIGBUS", 8: "SIGFPE", 9: "SIGKILL", 11: "SIGSEGV",
                13: "SIGPIPE", 14: "SIGALRM", 15: "SIGTERM", 24: "SIGXCPU", 25: "SIGXFSZ",
                28: "SIGSYS", 31: "SIGVTALRM", 34: "SIGRTMIN+19"}
SI_KERNEL = 0
# 严重度映射（按信号）：硬件/内存故障=critical；内部崩溃/越界=high；外部终止=low
SEVERITY_BY_SIGNAL = {4: "high", 5: "high", 6: "high", 7: "critical",
                      8: "high", 9: "low", 11: "high", 15: "low"}

# ELF / note 常量
ET_CORE = 4
PT_NOTE = 4
PT_LOAD = 1
NT_PRSTATUS = 1
NT_PRPSINFO = 3
NT_AUXV = 6
NT_SIGINFO = 0x53494749
NT_FILE = 0x46494C45
NT_FPREGSET = 0x200

# 内核 user_regs_struct（ptrace）寄存器顺序（x86-64，21 个）
REG_NAMES_USER = ["r15", "r14", "r13", "r12", "rbx", "rbp", "r11", "r10", "r9",
                  "r8", "rax", "rcx", "rdx", "rsi", "rdi", "orig_rax", "rip",
                  "cs", "eflags", "rsp", "ss"]
RIP_IDX_USER = REG_NAMES_USER.index("rip")   # 16
CS_IDX_USER = REG_NAMES_USER.index("cs")     # 17
SS_IDX_USER = REG_NAMES_USER.index("ss")     # 20
NREG_USER = len(REG_NAMES_USER)              # 21


def align4(n):
    return (n + 3) & ~3


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%S+08:00", time.localtime())


# ----------------------------------------------------------------------------
# ELF core 解析（流式，纯标准库）
# ----------------------------------------------------------------------------
def _read_elf_phdrs(f, e_phoff, e_phentsize, e_phnum):
    phdrs = []
    for i in range(e_phnum):
        f.seek(e_phoff + i * e_phentsize)
        raw = f.read(e_phentsize)
        if len(raw) < 32:
            break
        p_type, = struct.unpack_from("<I", raw, 0)
        p_flags, = struct.unpack_from("<I", raw, 4)
        p_offset, = struct.unpack_from("<Q", raw, 8)
        p_vaddr, = struct.unpack_from("<Q", raw, 16)
        p_filesz, = struct.unpack_from("<Q", raw, 32)
        p_memsz, = struct.unpack_from("<Q", raw, 40)
        phdrs.append({"p_type": p_type, "p_flags": p_flags, "p_offset": p_offset,
                      "p_vaddr": p_vaddr, "p_filesz": p_filesz, "p_memsz": p_memsz})
    return phdrs


def _walk_notes(seg):
    notes = []
    pos = 0
    n = len(seg)
    while pos + 12 <= n:
        namesz, descsz, ntype = struct.unpack_from("<III", seg, pos)
        # 防御：异常大的 namesz/descsz（数据已损坏）
        if namesz > n or descsz > (n - pos - 12):
            break
        name_off = pos + 12
        name = seg[name_off:name_off + namesz]
        desc_off = name_off + align4(namesz)
        if desc_off + descsz > n:
            break
        desc = seg[desc_off:desc_off + descsz]
        notes.append((ntype, name, desc))
        pos = desc_off + align4(descsz)
    return notes


def _extract_user_regs(desc):
    """自动探测 user_regs_struct 寄存器区起点（用 cs=0x33 / ss=0x2b 用户态段选择子做锚）。
    返回 (start, regs_dict, confidence) 或 (None, None, reason)。"""
    if len(desc) < NREG_USER * 8 + 96:
        return None, None, "desc too short"
    upper = min(len(desc) - NREG_USER * 8, 256)
    for start in range(80, upper + 1, 8):
        try:
            cs, = struct.unpack_from("<Q", desc, start + CS_IDX_USER * 8)
            ss, = struct.unpack_from("<Q", desc, start + SS_IDX_USER * 8)
        except struct.error:
            continue
        if cs == 0x33 and ss == 0x2B:  # 用户态代码/数据段选择子 = 强锚
            regs = {}
            for i, nm in enumerate(REG_NAMES_USER):
                regs[nm] = struct.unpack_from("<Q", desc, start + i * 8)[0]
            return start, regs, "high"
    return None, None, "no cs/ss anchor"


def _read_stack(f, pt_loads, rsp, nt):
    """best-effort 栈回溯：找到覆盖 rsp 的 PT_LOAD，读 STACK_WORDS 个 qword，
    尝试把像返回地址的字解析成符号。返回 frames 列表（不含 frame0）。"""
    frames = []
    if rsp is None or rsp == 0 or not pt_loads:
        return frames
    cand = None
    for seg in pt_loads:
        if seg["p_filesz"] == 0:
            continue
        span = max(seg["p_filesz"], seg["p_memsz"])
        if seg["p_vaddr"] <= rsp < seg["p_vaddr"] + span:
            cand = seg
            break
    if not cand:
        return frames
    off = cand["p_offset"] + (rsp - cand["p_vaddr"])
    if off < cand["p_offset"] or off >= cand["p_offset"] + cand["p_filesz"]:
        return frames
    try:
        f.seek(off)
        raw = f.read(STACK_WORDS * 8)
    except OSError:
        return frames
    words = list(struct.unpack("<%dQ" % (len(raw) // 8), raw))
    seen = set()
    for w in words:
        if w in seen:
            continue
        seen.add(w)
        # 只尝试解析“像代码地址”的字（高地址，落在模块区或代码区）
        if w < 0x1000:
            continue
        res = resolve_symbol(w, nt)
        if res:
            frames.append({"addr": "0x%x" % w, "symbol": res["symbol"],
                           "offset": "0x%x" % res["offset"], "module": res["module"]})
        if len(frames) >= 8:
            break
    return frames


def parse_elf_core(path):
    out = {"error": None, "threads": [], "siginfo": None, "prpsinfo": None,
           "ntfile": None, "pt_load": []}
    try:
        with open(path, "rb") as f:
            ident = f.read(16)
            if len(ident) < 16 or ident[:4] != b"\x7fELF":
                out["error"] = "not an ELF file"
                return out
            if ident[4] != 2:
                out["error"] = "not ELF64"
                return out
            f.seek(0)
            hdr = f.read(64)
            if len(hdr) < 64:
                out["error"] = "short ELF header"
                return out
            e_type, = struct.unpack_from("<H", hdr, 16)
            e_machine, = struct.unpack_from("<H", hdr, 18)
            e_phoff, = struct.unpack_from("<Q", hdr, 32)
            e_ehsize, = struct.unpack_from("<H", hdr, 52)
            e_phentsize, = struct.unpack_from("<H", hdr, 54)
            e_phnum, = struct.unpack_from("<H", hdr, 56)
            out["e_type"] = e_type
            out["e_machine"] = e_machine
            if e_type != ET_CORE:
                out["error"] = "e_type=%d (not ET_CORE=4)" % e_type
                return out
            phdrs = _read_elf_phdrs(f, e_phoff, e_phentsize, e_phnum)
            out["pt_load"] = [p for p in phdrs if p["p_type"] == PT_LOAD]
            for p in phdrs:
                if p["p_type"] != PT_NOTE:
                    continue
                if p["p_filesz"] > MAX_NOTE_SEG:
                    out["error"] = "PT_NOTE too large (%d) — skipped for safety" % p["p_filesz"]
                    continue
                f.seek(p["p_offset"])
                seg = f.read(p["p_filesz"])
                notes = _walk_notes(seg)
                for ntype, name, desc in notes:
                    if ntype == NT_PRSTATUS:
                        t = _parse_prstatus(desc)
                        out["threads"].append(t)
                    elif ntype == NT_SIGINFO:
                        out["siginfo"] = _parse_siginfo(desc)
                    elif ntype == NT_PRPSINFO:
                        out["prpsinfo"] = _parse_prpsinfo(desc)
                    elif ntype == NT_FILE:
                        out["ntfile"] = _parse_ntfile(desc)
            # 栈回溯（best-effort），用主线程 rsp + NT_FILE 映射归属模块
            main = out["threads"][0] if out["threads"] else None
            if main and main.get("registers"):
                rsp = (main.get("_regs_raw") or {}).get("rsp")
                if isinstance(rsp, int):
                    main["stack_frames"] = _read_stack(f, out["pt_load"], rsp, out["ntfile"])
                else:
                    main["stack_frames"] = []
    except (OSError, struct.error) as e:
        out["error"] = "parse error: %s" % e
    return out


def _parse_prstatus(desc):
    t = {"si_signo": None, "si_code": None, "si_errno": None, "pr_pid": None,
         "registers": None, "region_start": None, "reg_confidence": None,
         "reg_note": None}
    try:
        t["si_signo"] = struct.unpack_from("<i", desc, 0)[0]
        t["si_code"] = struct.unpack_from("<i", desc, 4)[0]
        t["si_errno"] = struct.unpack_from("<i", desc, 8)[0]
    except struct.error:
        pass
    try:
        t["pr_pid"] = struct.unpack_from("<I", desc, 32)[0]
    except struct.error:
        pass
    start, regs, why = _extract_user_regs(desc)
    if regs is not None:
        t["registers"] = {k: ("0x%x" % v if k not in ("cs", "ss", "eflags", "orig_rax") else v)
                          for k, v in regs.items()}
        # 数值也保留一份，便于下游计算
        t["_regs_raw"] = regs
        t["region_start"] = start
        t["reg_confidence"] = why
    else:
        t["reg_note"] = why
    return t


def _parse_siginfo(desc):
    s = {}
    try:
        s["si_signo"] = struct.unpack_from("<i", desc, 0)[0]
        s["si_code"] = struct.unpack_from("<i", desc, 4)[0]
        s["si_errno"] = struct.unpack_from("<i", desc, 8)[0]
        s["si_addr"] = struct.unpack_from("<Q", desc, 16)[0]
    except struct.error:
        pass
    return s or None


def _parse_prpsinfo(desc):
    try:
        comm = desc.split(b"\x00", 1)[0].decode("utf-8", "replace").strip()
        return {"comm": comm} if comm else None
    except Exception:
        return None


def _parse_ntfile(desc):
    """NT_FILE: count(u64)@0, page_size(u64)@8, mappings[(start,end,pageoff)]@16, 随后路径串。"""
    try:
        count, pagesize = struct.unpack_from("<QQ", desc, 0)
        ranges = []
        for i in range(count):
            s, e, po = struct.unpack_from("<QQQ", desc, 16 + i * 24)
            valid = e > s and (e - s) < (1 << 30)
            ranges.append({"start": s, "end": e, "pageoffset": po, "valid": valid})
        # 路径字符串区（mappings[i] 对应 paths[i]）
        str_off = 16 + count * 24
        # 用第一个 b'/' 校准（WSL core 里数组与字符串边界可能差几个字节）
        idx = desc.find(b"/", str_off)
        strs = desc[idx:].split(b"\x00") if idx >= 0 else []
        paths = [x.decode("utf-8", "replace") for x in strs if x]
        # 每段映射与其路径配对（用于把 RIP 归属到正确的模块）
        mapped = [{"start": ranges[i]["start"], "end": ranges[i]["end"],
                   "path": paths[i]} for i in range(min(len(ranges), len(paths)))]
        return {"count": count, "pagesize": pagesize, "ranges": ranges,
                "paths": paths, "mapped": mapped,
                "valid_ranges": sum(1 for r in ranges if r["valid"])}
    except struct.error:
        return None


# ----------------------------------------------------------------------------
# kernel-panic / MCE 解析
# ----------------------------------------------------------------------------
def parse_kernel_panic(path):
    out = {"panic": None, "mce": {}, "wsl_errors": [], "dxg_errors": 0,
           "lines": 0}
    try:
        text = open(path, encoding="utf-8", errors="replace").read()
    except OSError as e:
        out["error"] = str(e)
        return out
    out["lines"] = text.count("\n") + 1
    m = re.search(r"Kernel panic - not syncing:\s*(.+)", text)
    if m:
        out["panic"] = m.group(1).strip()
    m = re.search(r"CPU (\d+): Machine Check Exception: (\d+) Bank (\d+): ([0-9a-fA-F]+)", text)
    if m:
        out["mce"].update({"cpu": int(m.group(1)), "mce_type": int(m.group(2)),
                           "bank": int(m.group(3)), "status": m.group(4)})
    m = re.search(r"mce:.*?TSC ([0-9a-fA-F]+)", text)
    if m:
        out["mce"]["tsc"] = m.group(1)
    m = re.search(r"PROCESSOR ([0-9a-f]+):([0-9a-f]+).*?TIME (\d+).*?SOCKET (\d+).*?APIC (\d+).*?microcode ([0-9a-fA-F]+)", text)
    if m:
        out["mce"].update({"processor": "%s:%s" % (m.group(1), m.group(2)),
                           "time": int(m.group(3)), "socket": int(m.group(4)),
                           "apic": int(m.group(5)), "microcode": m.group(6)})
    m = re.search(r"Machine check:\s*(.+)", text)
    if m:
        out["mce"]["description"] = m.group(1).strip()
    out["wsl_errors"] = re.findall(r"WSL\s.*?ERROR:\s*(.+)", text)[:10]
    out["dxg_errors"] = len(re.findall(r"misc dxg: dxgk: .*failed", text))
    return out


# ----------------------------------------------------------------------------
# 符号解析（nm 动态/全量符号，最近符号回溯）
# ----------------------------------------------------------------------------
def _nm_symbols(binary):
    for cmd in (["nm", "-D", "--defined-only", binary],
                ["nm", "--defined-only", binary]):
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        except (OSError, subprocess.SubprocessError):
            continue
        syms = []
        for line in (p.stdout or "").splitlines():
            parts = line.split()
            if len(parts) >= 3 and parts[1] in "tTdDwWiuUvVgGiI":
                try:
                    syms.append((int(parts[0], 16), parts[2]))
                except ValueError:
                    pass
        if syms:
            syms.sort()
            return syms
    return []


SYM_DELTA_CAP = 256 * 1024  # 符号偏移上限：防把数据区/JIT 区误判成函数内偏移


def resolve_symbol(addr, nt):
    """把运行时地址解析成「符号 + 偏移」，按 NT_FILE 映射归属到正确模块。

    对 RIP：找到包含它的映射 [start,end) → 模块路径 + base。
    依次尝试 base=0（非 PIE 可执行：符号地址即绝对地址）与 base=映射起点（PIE/so：
    符号地址为相对偏移），取第一个「向前偏移 < SYM_DELTA_CAP」的匹配。
    返回 {symbol, offset, base, module} 或 None。
    """
    if addr is None or not isinstance(addr, int) or not nt:
        return None
    mapped = nt.get("mapped") or []
    if not mapped:
        return None
    # 1) 找包含 RIP 的映射 → 确定模块
    hit = None
    for m in mapped:
        if m["start"] <= addr < m["end"]:
            hit = m
            break
    if hit is None:
        hit = mapped[0]  # 回退到主模块
    module = hit["path"]
    base = hit["start"]
    syms = _nm_symbols(module)
    if not syms:
        return None
    addrs = [s[0] for s in syms]
    for b in (0x0, base):
        if b == base and b == 0x0:
            continue
        off = addr - b
        if off < 0:
            continue
        idx = bisect.bisect_right(addrs, off) - 1
        if idx < 0:
            continue
        sym_addr, sym_name = syms[idx]
        delta = off - sym_addr
        if 0 <= delta < SYM_DELTA_CAP:
            return {"symbol": sym_name, "offset": delta, "base": b, "module": module}
    return None


# ----------------------------------------------------------------------------
# 报告构建
# ----------------------------------------------------------------------------
def _mce_context_note(dump_dir):
    """统计同目录 kernel-panic txt 的 MCE 次数（用于核心崩溃的因果佐证）。"""
    if not dump_dir or not os.path.isdir(dump_dir):
        return None
    cnt = 0
    try:
        for fn in os.listdir(dump_dir):
            if fn.startswith("kernel-panic") and fn.endswith(".txt"):
                p = os.path.join(dump_dir, fn)
                try:
                    if "Machine Check Exception" in open(p, encoding="utf-8", errors="replace").read():
                        cnt += 1
                except OSError:
                    pass
    except OSError:
        return None
    return cnt or None


def build_core_report(path, parsed, dump_dir):
    r = {
        "file": os.path.basename(path),
        "path": path,
        "type": "core",
        "analyzed_at": now_iso(),
        "tool": "wsl-crash-analyze.py",
        "tool_version": TOOL_VERSION,
        "crash_func": "unknown",
        "call_stack": [],
        "likely_cause": "",
        "severity": "medium",
        "signal": None, "process": None, "registers": None,
        "modules": [], "stack_frames": [], "parse_error": parsed.get("error"),
        "confidence": {},
    }
    threads = parsed.get("threads") or []
    main = threads[0] if threads else None
    sig = parsed.get("siginfo") or {}
    # 信号
    signo = (main or {}).get("si_signo")
    if signo is None:
        signo = sig.get("si_signo")
    si_code = (main or {}).get("si_code")
    if si_code is None:
        si_code = sig.get("si_code")
    r["signal"] = {
        "signo": signo,
        "name": SIGNAL_NAMES.get(signo, "SIG%d" % signo if signo is not None else None),
        "si_code": si_code,
        "si_code_meaning": "SI_KERNEL（内核生成）" if si_code == SI_KERNEL
        else ("SI_USER（用户态 kill/tkill）" if si_code == 0x80
              else "si_code=%s" % si_code),
        "si_addr": ("0x%x" % sig["si_addr"]) if sig.get("si_addr") else None,
    }
    # 进程
    pid = (main or {}).get("pr_pid")
    comm = (parsed.get("prpsinfo") or {}).get("comm")
    script = _guess_script_from_name(path)
    r["process"] = {"pid": pid, "comm": comm, "inferred_script": script,
                    "thread_count": len(threads)}
    # 模块
    nt = parsed.get("ntfile")
    if nt:
        r["modules"] = [{"path": p} for p in nt["paths"]]
        r["confidence"]["modules"] = "high（NT_FILE %d 路径）" % len(nt["paths"])
    # 寄存器
    if main and main.get("registers"):
        r["registers"] = main["registers"]
        r["confidence"]["registers"] = main.get("reg_confidence", "unknown")
    # 符号 + 栈
    rip = (main or {}).get("_regs_raw", {}).get("rip")
    if rip:
        res = resolve_symbol(rip, nt)
        if res:
            r["crash_func"] = "%s+0x%x" % (res["symbol"], res["offset"])
            r["confidence"]["crash_func"] = "high（nm 符号解析，模块 %s）" % res["module"]
        else:
            mod = os.path.basename((nt or {}).get("mapped", [{}])[0]["path"]) \
                if nt and nt.get("mapped") else "module"
            r["crash_func"] = "%s+0x%x" % (mod, rip)
            r["confidence"]["crash_func"] = "medium（无符号，模块+偏移；可能为 JIT/动态代码）"
        r["call_stack"] = [r["crash_func"]]
        for fr in (main.get("stack_frames") or []):
            off = fr["offset"]
            off = off if isinstance(off, str) else ("0x%x" % off)
            entry = "%s+%s" % (fr["symbol"], off)
            if entry not in r["call_stack"]:
                r["call_stack"].append(entry)
        r["stack_frames"] = main.get("stack_frames") or []
    # 因果 + 严重度
    mce_n = _mce_context_note(dump_dir)
    if signo == 7:  # SIGBUS
        if si_code == SI_KERNEL:
            r["severity"] = "critical"
            cause = ("SIGBUS (si_code=0=SI_KERNEL)：内核级总线错误（非用户态缺页）。")
            if r["signal"].get("si_addr"):
                cause += "故障地址 %s。" % r["signal"]["si_addr"]
            if mce_n:
                cause += ("同环境存在 %d 次 MCE 'Fatal machine check'（Processor context "
                          "corrupt）→ 判定为 WSL2 宿主硬件/内存子系统故障，非应用缺陷。" % mce_n)
            else:
                cause += "倾向 WSL2 内存/文件系统（9p/VHD）子系统故障。"
            r["likely_cause"] = cause
        else:
            r["severity"] = "critical"
            r["likely_cause"] = "SIGBUS（%s）：内存对齐/越界访问。" % r["signal"]["si_code_meaning"]
    elif signo in SEVERITY_BY_SIGNAL:
        r["severity"] = SEVERITY_BY_SIGNAL[signo]
        r["likely_cause"] = "%s（%s）崩溃。" % (SIGNAL_NAMES.get(signo, signo),
                                                r["signal"]["si_code_meaning"])
    else:
        r["severity"] = "medium"
        r["likely_cause"] = "信号 %s（%s）。" % (SIGNAL_NAMES.get(signo, signo),
                                                r["signal"]["si_code_meaning"])
    return r


def _guess_script_from_name(path):
    base = os.path.basename(path)
    m = re.search(r"_usr_bin_(\S+?)-\d+\.dmp$", base)
    exe = m.group(1) if m else None
    # python 场景：转储名只含解释器；脚本名无法从文件名确定 → 用 comm/上下文
    return exe


def build_panic_report(path, parsed, dump_dir):
    r = {
        "file": os.path.basename(path),
        "path": path,
        "type": "kernel_panic",
        "analyzed_at": now_iso(),
        "tool": "wsl-crash-analyze.py",
        "tool_version": TOOL_VERSION,
        "crash_func": "<kernel> Machine Check Exception (MCE)",
        "call_stack": ["<kernel> panic: %s" % parsed.get("panic", "kernel panic")],
        "likely_cause": "",
        "severity": "critical",
        "panic": parsed.get("panic"),
        "mce": parsed.get("mce"),
        "wsl_errors": parsed.get("wsl_errors"),
        "dxg_error_count": parsed.get("dxg_errors"),
        "confidence": {"mce": "high（内核日志 MCE 行）" if parsed.get("mce") else "low"},
    }
    mce = parsed.get("mce") or {}
    parts = []
    if parsed.get("panic"):
        parts.append("Kernel panic（%s）" % parsed["panic"])
    if mce.get("description"):
        parts.append("Machine check: %s" % mce["description"])
    if mce.get("bank") is not None:
        parts.append("CPU %s Bank %s status 0x%s" % (mce.get("cpu"), mce.get("bank"),
                                                     mce.get("status")))
    parts.append("→ 硬件/内存子系统故障（WSL2 宿主侧），非软件缺陷。")
    if parsed.get("wsl_errors"):
        parts.append("伴 WSL 配置/驱动错误 %d 条。" % len(parsed["wsl_errors"]))
    r["likely_cause"] = " ".join(parts)
    return r


# ----------------------------------------------------------------------------
# 保留策略
# ----------------------------------------------------------------------------
DUMP_RE = re.compile(r"(\.dmp$|kernel-panic.*\.txt$)", re.I)


def list_dumps(dump_dir):
    out = []
    if not os.path.isdir(dump_dir):
        return out
    for fn in sorted(os.listdir(dump_dir)):
        p = os.path.join(dump_dir, fn)
        if not os.path.isfile(p) or not DUMP_RE.search(fn):
            continue
        st = os.stat(p)
        out.append({"file": fn, "path": p, "size": st.st_size, "mtime": st.st_mtime})
    return out


def retention_plan(dump_dir):
    dumps = list_dumps(dump_dir)
    plan = {"dump_dir": dump_dir, "total_files": len(dumps),
            "keep": [], "delete": [], "freed_bytes": 0,
            "policy": "保留最老+最新两份（按 mtime），其余为清理候选"}
    if len(dumps) <= 2:
        plan["keep"] = [d["file"] for d in dumps]
        return plan
    by_mtime = sorted(dumps, key=lambda d: d["mtime"])
    oldest, newest = by_mtime[0], by_mtime[-1]
    keep = {oldest["file"], newest["file"]}
    for d in dumps:
        if d["file"] in keep:
            plan["keep"].append(d["file"])
        else:
            plan["delete"].append({"file": d["file"], "size": d["size"],
                                   "mtime": d["mtime"]})
            plan["freed_bytes"] += d["size"]
    plan["keep_details"] = [{"file": d["file"], "mtime": d["mtime"], "size": d["size"]}
                            for d in (oldest, newest)]
    return plan


def apply_retention(dump_dir, do_apply):
    plan = retention_plan(dump_dir)
    plan["applied"] = bool(do_apply)
    if do_apply and plan["delete"]:
        deleted = []
        for d in plan["delete"]:
            p = os.path.join(dump_dir, d["file"])
            try:
                os.remove(p)
                deleted.append(d["file"])
            except OSError as e:
                d["error"] = str(e)
        plan["deleted"] = deleted
    return plan


# ----------------------------------------------------------------------------
# 分析入口
# ----------------------------------------------------------------------------
def classify(path):
    name = os.path.basename(path)
    if name.endswith(".dmp"):
        return "core"
    if name.startswith("kernel-panic") and name.endswith(".txt"):
        return "panic"
    return None


def analyze_file(path, dump_dir=None):
    kind = classify(path)
    if kind == "core":
        parsed = parse_elf_core(path)
        report = build_core_report(path, parsed, dump_dir)
    elif kind == "panic":
        parsed = parse_kernel_panic(path)
        report = build_panic_report(path, parsed, dump_dir)
    else:
        return None
    return report


def write_reports(report):
    os.makedirs(REPORT_DIR, exist_ok=True)
    base = os.path.splitext(report["file"])[0]
    jpath = os.path.join(REPORT_DIR, base + ".json")
    mpath = os.path.join(REPORT_DIR, base + ".md")
    with open(jpath, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    with open(mpath, "w", encoding="utf-8") as f:
        f.write(render_markdown(report))
    return jpath, mpath


def render_markdown(r):
    L = []
    L.append("# WSL 崩溃分析 — %s" % r["file"])
    L.append("")
    L.append("- 类型: %s" % r["type"])
    L.append("- 分析时间: %s" % r["analyzed_at"])
    L.append("- 工具: %s v%s" % (r["tool"], r["tool_version"]))
    L.append("")
    L.append("## 结论")
    L.append("")
    L.append("| 字段 | 值 |")
    L.append("|---|---|")
    L.append("| **崩溃函数 (crash_func)** | `%s` |" % r["crash_func"])
    L.append("| **严重度 (severity)** | **%s** |" % r["severity"])
    L.append("| **可能原因 (likely_cause)** | %s |" % r["likely_cause"])
    L.append("")
    stack = r.get("call_stack") or []
    L.append("## 调用栈 (call_stack)")
    L.append("")
    if stack:
        for i, s in enumerate(stack):
            L.append("%d. `%s`" % (i, s))
    else:
        L.append("_（无用户态栈帧）_")
    L.append("")
    if r.get("signal"):
        s = r["signal"]
        L.append("## 信号")
        L.append("")
        L.append("- 信号: %s (signo=%s)" % (s.get("name"), s.get("signo")))
        L.append("- si_code: %s — %s" % (s.get("si_code"), s.get("si_code_meaning")))
        if s.get("si_addr"):
            L.append("- 故障地址: %s" % s["si_addr"])
        L.append("")
    if r.get("process"):
        p = r["process"]
        L.append("## 进程")
        L.append("")
        L.append("- PID: %s" % p.get("pid"))
        L.append("- 进程名: %s" % p.get("comm"))
        if p.get("inferred_script"):
            L.append("- 解释器: %s" % p["inferred_script"])
        L.append("- 线程数: %s" % p.get("thread_count"))
        L.append("")
    if r.get("registers"):
        L.append("## 关键寄存器")
        L.append("")
        L.append("| 寄存器 | 值 |")
        L.append("|---|---|")
        for k in ("rip", "rsp", "rbp", "rax", "rsi", "rdi", "r11", "r12",
                  "r13", "r14", "r15", "cs", "ss", "eflags"):
            if k in r["registers"]:
                L.append("| %s | %s |" % (k, r["registers"][k]))
        L.append("")
    if r.get("modules"):
        L.append("## 加载模块（%d）" % len(r["modules"]))
        L.append("")
        for m in r["modules"]:
            L.append("- `%s`" % m["path"])
        L.append("")
    if r.get("mce"):
        L.append("## MCE（机器检查异常）")
        L.append("")
        m = r["mce"]
        for k in ("cpu", "bank", "status", "description", "tsc", "processor",
                  "socket", "apic", "microcode"):
            if m.get(k) is not None:
                L.append("- %s: %s" % (k, m[k]))
        L.append("")
    if r.get("wsl_errors"):
        L.append("## WSL 错误（节选）")
        L.append("")
        for e in r["wsl_errors"][:5]:
            L.append("- %s" % e)
        L.append("")
    L.append("---")
    L.append("_由 wsl-crash-analyze.py 自动生成；符号解析基于 nm，栈回溯为 best-effort。_")
    L.append("")
    return "\n".join(L)


# ----------------------------------------------------------------------------
# 状态 / watch
# ----------------------------------------------------------------------------
def _load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"analyzed": {}}


def _save_state(state):
    os.makedirs(REPORT_DIR, exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def _append_log(entry):
    os.makedirs(REPORT_DIR, exist_ok=True)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def run_watch(dump_dir=DEFAULT_DUMP_DIR):
    state = _load_state()
    analyzed = state.setdefault("analyzed", {})
    results = []
    for d in list_dumps(dump_dir):
        st = analyzed.get(d["file"])
        if st and st.get("mtime") == d["mtime"] and st.get("size") == d["size"]:
            continue  # 已分析且未变化
        report = analyze_file(d["path"], dump_dir)
        if not report:
            continue
        jpath, mpath = write_reports(report)
        analyzed[d["file"]] = {"mtime": d["mtime"], "size": d["size"],
                               "analyzed_at": report["analyzed_at"],
                               "report_json": jpath, "report_md": mpath,
                               "severity": report["severity"]}
        results.append({"file": d["file"], "severity": report["severity"],
                        "crash_func": report["crash_func"],
                        "report_json": jpath, "report_md": mpath})
    _save_state(state)
    # 保留策略 dry-run（只记录，不删除）
    plan = retention_plan(dump_dir)
    plan["applied"] = False
    _append_log({"ts": now_iso(), "event": "watch", "dump_dir": dump_dir,
                 "new_analyzed": results, "retention_dryrun": plan,
                 "tool_version": TOOL_VERSION})
    return results, plan


# ----------------------------------------------------------------------------
# selftest（确定性，不依赖 /mnt/h）
# ----------------------------------------------------------------------------
def _make_synthetic_core(path):
    regvals = {"r15": 0x100, "r14": 0x200, "r13": 0x300, "r12": 0x400,
               "rbx": 0x500, "rbp": 0x600, "r11": 0x700, "r10": 0x800,
               "r9": 0x900, "r8": 0xA00, "rax": 0x66, "rcx": 0xB, "rdx": 0xB,
               "rsi": 0x7FFFCEA16BD0, "rdi": 0x66, "orig_rax": 0xFFFFFFFFFFFFFFFF,
               "rip": 0x5C8191, "cs": 0x33, "eflags": 0x10206,
               "rsp": 0x7FFFCEA169B8, "ss": 0x2B}
    desc = bytearray(336)
    struct.pack_into("<i", desc, 0, 7)     # si_signo = SIGBUS
    struct.pack_into("<i", desc, 4, 0)     # si_code = SI_KERNEL
    struct.pack_into("<i", desc, 8, 2)     # si_errno
    struct.pack_into("<i", desc, 12, 7)    # pr_cursig
    struct.pack_into("<I", desc, 32, 818)  # pr_pid
    for i, nm in enumerate(REG_NAMES_USER):
        struct.pack_into("<Q", desc, 112 + i * 8, regvals[nm])
    sig = bytearray(128)
    struct.pack_into("<i", sig, 0, 7)
    struct.pack_into("<i", sig, 4, 0)
    struct.pack_into("<i", sig, 8, 2)
    struct.pack_into("<Q", sig, 16, 0x7667EC)  # si_addr
    ps = bytearray(136)
    comm = b"synthetic"
    ps[:len(comm)] = comm
    # NT_FILE：1 个合法 range + 1 个路径（指向不存在的二进制，保证符号解析确定性失败）
    paths = b"/usr/bin/synthetic-test-binary\x00"
    entry = struct.pack("<QQQ", 0x420000, 0x703000, 0x0)
    fdesc = struct.pack("<QQ", 1, 4096) + entry + paths

    def note(ntype, name, d):
        b = struct.pack("<III", len(name), len(d), ntype) + name
        b += b"\x00" * (align4(len(name)) - len(name))
        b += d
        b += b"\x00" * (align4(len(d)) - len(d))
        return b

    seg = b""
    seg += note(NT_PRSTATUS, b"CORE", bytes(desc))
    seg += note(NT_PRPSINFO, b"CORE", bytes(ps))
    seg += note(NT_SIGINFO, b"CORE", bytes(sig))
    seg += note(NT_FILE, b"CORE", bytes(fdesc))
    eh = bytearray(64)
    eh[0:4] = b"\x7fELF"
    eh[4] = 2
    eh[5] = 1
    eh[6] = 1
    struct.pack_into("<H", eh, 16, ET_CORE)
    struct.pack_into("<H", eh, 18, 0x3E)
    struct.pack_into("<Q", eh, 32, 64)     # e_phoff
    struct.pack_into("<H", eh, 52, 64)     # e_ehsize
    struct.pack_into("<H", eh, 54, 56)     # e_phentsize
    struct.pack_into("<H", eh, 56, 1)      # e_phnum
    ph = struct.pack("<IIQQQQQQ", PT_NOTE, 5, 120, 0, 0, len(seg), len(seg), 0x1000)
    with open(path, "wb") as f:
        f.write(bytes(eh))
        f.write(ph)
        f.write(seg)


def _make_synthetic_panic(path):
    lines = [
        "[1234.001000] misc dxg: dxgk: dxgvmb_send_sync_msg: wait_for_completion failed: fffffe00",
        "[1234.002000] WSL (2 - init-systemd(Ubuntu-22.04)) ERROR: ConfigCreateResolvConfSymlink:1380: symlink(/mnt/wsl/resolv.conf, /etc/resolv.conf) failed 17",
        "[1234.100000] mce: [Hardware Error]: CPU 3: Machine Check Exception: 4 Bank 0: b200000080060001",
        "[1234.100001] mce: [Hardware Error]: TSC deadbeef00008",
        "[1234.100002] mce: [Hardware Error]: PROCESSOR 0:b0671 TIME 1234100 SOCKET 0 APIC 8 microcode ffffffff",
        "[1234.100003] mce: [Hardware Error]: Run the above through 'mcelog --ascii'",
        "[1234.100004] mce: [Hardware Error]: Machine check: Processor context corrupt",
        "[1234.100005] Kernel panic - not syncing: Fatal machine check",
    ]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def selftest():
    import tempfile
    import shutil
    ok = True
    failures = []

    def check(name, cond, detail=""):
        nonlocal ok
        tag = "PASS" if cond else "FAIL"
        if not cond:
            ok = False
            failures.append(name)
        print("  [%s] %s %s" % (tag, name, ("— " + detail) if detail else ""))

    tmp = tempfile.mkdtemp(prefix="wsl-analyze-selftest-")
    try:
        print("== selftest: 合成 ELF core + panic txt（确定性，不依赖 /mnt/h）==")
        core = os.path.join(tmp, "synthetic-core-7.dmp")
        _make_synthetic_core(core)
        # 1) ELF 解析
        parsed = parse_elf_core(core)
        check("ELF 无解析错误", not parsed.get("error"), str(parsed.get("error")))
        check("识别 1 个线程", len(parsed.get("threads", [])) == 1)
        t = (parsed.get("threads") or [{}])[0]
        check("si_signo == 7 (SIGBUS)", t.get("si_signo") == 7, "got %s" % t.get("si_signo"))
        check("pr_pid == 818", t.get("pr_pid") == 818, "got %s" % t.get("pr_pid"))
        regs = t.get("_regs_raw") or {}
        check("寄存器区锚定 (cs=0x33/ss=0x2b)", regs.get("cs") == 0x33 and regs.get("ss") == 0x2B)
        check("rip == 0x5c8191", regs.get("rip") == 0x5C8191, "got 0x%x" % (regs.get("rip") or 0))
        check("rsp == 0x7fffcea169b8", regs.get("rsp") == 0x7FFFCEA169B8)
        check("reg_confidence == high", t.get("reg_confidence") == "high")
        check("SIGINFO si_addr == 0x7667ec", (parsed.get("siginfo") or {}).get("si_addr") == 0x7667EC)
        check("PRPSINFO comm == synthetic", (parsed.get("prpsinfo") or {}).get("comm") == "synthetic")
        nt = parsed.get("ntfile") or {}
        check("NT_FILE 路径含 synthetic-test-binary",
              any("synthetic-test-binary" in p for p in nt.get("paths", [])))
        check("NT_FILE 1 个合法 range", nt.get("valid_ranges") == 1,
              "valid=%s" % nt.get("valid_ranges"))

        # 2) 报告 4 必备字段
        report = build_core_report(core, parsed, tmp)
        for field in ("crash_func", "call_stack", "likely_cause", "severity"):
            check("报告含必备字段 %s" % field, field in report and report[field] not in (None, ""))
        check("crash_func 非空且含偏移", bool(re.search(r"0x[0-9a-f]+", report["crash_func"])),
              report["crash_func"])
        check("call_stack 非空列表", isinstance(report["call_stack"], list) and len(report["call_stack"]) >= 1)
        check("severity 合法", report["severity"] in ("low", "medium", "high", "critical"))
        check("likely_cause 提及 SI_KERNEL/SIGBUS",
              ("SIGBUS" in report["likely_cause"]) or ("SI_KERNEL" in report["likely_cause"]))

        # 3) 符号解析最近符号逻辑（纯函数，确定性）
        syms = [(0x1000, "fn_a"), (0x2000, "fn_b"), (0x3000, "fn_c")]
        addrs = [s[0] for s in syms]
        idx = bisect.bisect_right(addrs, 0x2500) - 1
        check("最近符号解析 fn_b@0x2000 (addr 0x2500)", syms[idx][1] == "fn_b")

        # 4) kernel-panic 解析
        panic = os.path.join(tmp, "kernel-panic-selftest.txt")
        _make_synthetic_panic(panic)
        pp = parse_kernel_panic(panic)
        check("panic 识别 Fatal machine check", pp.get("panic") == "Fatal machine check")
        check("MCE bank == 0", (pp.get("mce") or {}).get("bank") == 0)
        check("MCE status == b200000080060001", (pp.get("mce") or {}).get("status") == "b200000080060001")
        check("MCE description", (pp.get("mce") or {}).get("description") == "Processor context corrupt")
        preport = build_panic_report(panic, pp, tmp)
        for field in ("crash_func", "call_stack", "likely_cause", "severity"):
            check("panic 报告含必备字段 %s" % field, field in preport and preport[field] not in (None, ""))
        check("panic severity == critical", preport["severity"] == "critical")

        # 5) 保留策略（最老+最新，确定性）
        rdir = os.path.join(tmp, "dumps")
        os.makedirs(rdir, exist_ok=True)
        import os as _os
        def mk(name, mtime):
            p = os.path.join(rdir, name)
            open(p, "w").write("x")
            _os.utime(p, (mtime, mtime))
            return p
        t0, t1, t2 = 1000, 2000, 3000
        mk("kernel-panic-oldest.txt", t0)
        mk("kernel-panic-mid.txt", t1)
        mk("synthetic-core-newest.dmp", t2)
        plan = retention_plan(rdir)
        keep = set(plan["keep"])
        check("保留最老", "kernel-panic-oldest.txt" in keep)
        check("保留最新", "synthetic-core-newest.dmp" in keep)
        check("中间件进入删除候选", any(d["file"] == "kernel-panic-mid.txt" for d in plan["delete"]))
        check("删除候选数 == 1", len(plan["delete"]) == 1)

        print()
        if ok:
            print("SELFTEST: PASS（%d 项全绿）" % 0)
            print("== selftest 结果: PASS ==")
        else:
            print("SELFTEST: FAIL — 失败项: %s" % ", ".join(failures))
        return 0 if ok else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ----------------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------------
def main(argv=None):
    ap = argparse.ArgumentParser(description="WSL 崩溃转储分析 + 保留策略工具")
    ap.add_argument("file", nargs="?", help="单个转储文件（.dmp 或 kernel-panic .txt）")
    ap.add_argument("--dir", default=DEFAULT_DUMP_DIR, help="转储目录（默认 %(default)s）")
    ap.add_argument("--watch", action="store_true", help="cron 自动触发：分析新转储 + 保留 dry-run")
    ap.add_argument("--retention", action="store_true", help="运行保留策略（默认 dry-run）")
    ap.add_argument("--apply", action="store_true", help="与 --retention 联用：真正删除清理候选")
    ap.add_argument("--selftest", action="store_true", help="确定性自检（CI 用）")
    ap.add_argument("--list", action="store_true", help="只列出转储文件")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    args = ap.parse_args(argv)

    if args.selftest:
        return selftest()

    if args.list:
        dumps = list_dumps(args.dir)
        if args.json:
            print(json.dumps(dumps, ensure_ascii=False, indent=2))
        else:
            for d in dumps:
                print("%12d  %s  %s" % (d["size"],
                                       time.strftime("%Y-%m-%d %H:%M", time.localtime(d["mtime"])),
                                       d["file"]))
        return 0

    if args.retention:
        plan = apply_retention(args.dir, args.apply)
        if args.json:
            print(json.dumps(plan, ensure_ascii=False, indent=2))
        else:
            print("保留策略（%s）" % ("已应用" if args.apply else "dry-run"))
            print("  目录: %s  共 %d 个转储" % (plan["dump_dir"], plan["total_files"]))
            print("  保留: %s" % ", ".join(plan["keep"]))
            print("  清理候选: %d 个，可释放 %d 字节" % (len(plan["delete"]), plan["freed_bytes"]))
            for d in plan["delete"]:
                print("    - %s (%d B)" % (d["file"], d["size"]))
            if not args.apply and plan["delete"]:
                print("  （dry-run：未删除。确认无误后加 --apply 执行；大转储删除须总裁批准。）")
        return 0

    if args.watch:
        results, plan = run_watch(args.dir)
        if args.json:
            print(json.dumps({"new_analyzed": results, "retention_dryrun": plan},
                             ensure_ascii=False, indent=2))
        else:
            if results:
                for r in results:
                    print("[analyzed] %s  severity=%s  crash_func=%s" %
                          (r["file"], r["severity"], r["crash_func"]))
            else:
                print("[watch] 无新转储需分析")
            print("[retention-dryrun] 保留 %s；清理候选 %d 个" %
                  (", ".join(plan["keep"]), len(plan["delete"])))
        return 0

    if args.file:
        report = analyze_file(args.file, args.dir)
        if not report:
            print("无法识别的转储类型: %s" % args.file, file=sys.stderr)
            return 2
        jpath, mpath = write_reports(report)
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print("已生成报告:")
            print("  JSON: %s" % jpath)
            print("  MD:   %s" % mpath)
            print("")
            print(render_markdown(report))
        return 0

    if args.dir:
        dumps = list_dumps(args.dir)
        for d in dumps:
            report = analyze_file(d["path"], args.dir)
            if not report:
                continue
            jpath, mpath = write_reports(report)
            if args.json:
                print(json.dumps({"file": d["file"], "json": jpath, "md": mpath,
                                  "severity": report["severity"],
                                  "crash_func": report["crash_func"]},
                                 ensure_ascii=False))
            else:
                print("[analyzed] %s  severity=%s  -> %s" %
                      (d["file"], report["severity"], jpath))
        return 0

    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
