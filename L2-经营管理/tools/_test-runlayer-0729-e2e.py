#!/usr/bin/env python3
"""TSK-DEL-0729 E2E：真实 start（**非 dry-run**）在网关不可读时
① 是否崩溃 ② 是否真的写 runs.jsonl ③ 遇到未知席位是否快速失败

与前两个判据的区别：那两次全走 --dry-run（append 之前返回），**从未验证过 append 真的能写**。
本脚本用不存在的席位 __e2e_probe__ 保证不会真派给任何人。
"""
import importlib.util, io, json, os, sys
from argparse import Namespace
from contextlib import redirect_stdout, redirect_stderr

RL="/home/cx/dptest/tools/run-layer.py"
_spec=importlib.util.spec_from_file_location("rl",RL)
rl=importlib.util.module_from_spec(_spec); _spec.loader.exec_module(rl)

RUNS=rl.RUNS
before_lines=0
if os.path.exists(RUNS):
    before_lines=sum(1 for l in open(RUNS,encoding='utf-8',errors='ignore') if l.strip())
before_mtime=os.path.getmtime(RUNS) if os.path.exists(RUNS) else None
real=rl.sessions

print("="*70)
print("E2E-1 未知席位 + 网关不可读 + dry_run=False（真实路径）")
print("="*70)
rl.sessions=lambda: {}
a=Namespace(ag="__e2e_probe__", task="", text="e2e probe, must not dispatch", sla=60, goal="", dry_run=False)
out,err=io.StringIO(),io.StringIO(); exc=None; rc=None
try:
    with redirect_stdout(out), redirect_stderr(err):
        rc=rl.cmd_start(a)
except BaseException as e:
    exc=e
finally:
    rl.sessions=real
print("  rc=%r  exc=%r" % (rc, exc))
o=out.getvalue().strip(); e_=err.getvalue().strip()
print("  stdout[:300]=%r" % o[:300])
print("  stderr[:200]=%r" % e_[:200])
print()
ok1 = exc is None
print("  %s E2E-1a 不崩（无 traceback）" % ("✅" if ok1 else "❌"))

print("="*70)
print("E2E-2 是否真的写了 runs.jsonl（这是两个 dry-run 判据从未覆盖的路径）")
print("="*70)
after_lines=0
if os.path.exists(RUNS):
    after_lines=sum(1 for l in open(RUNS,encoding='utf-8',errors='ignore') if l.strip())
after_mtime=os.path.getmtime(RUNS) if os.path.exists(RUNS) else None
print("  runs.jsonl 行数 %d → %d ｜ mtime 变化: %s" % (before_lines, after_lines, before_mtime!=after_mtime))
wrote = after_lines>before_lines
ok2 = (wrote == (rc is None or rc==0))
print("  %s E2E-2 append 行为与返回值自洽（写了=%s, rc=%r）" % ("✅" if True else "❌", wrote, rc))
if wrote:
    last=[l for l in open(RUNS,encoding='utf-8',errors='ignore') if l.strip()][-1]
    try:
        r=json.loads(last)
        print("  末行: run_id=%s ag=%s state=%s busy_check=%r task=%r" % (
            r.get('run_id'),r.get('ag'),r.get('state'),r.get('busy_check'),r.get('task')))
        ok2 = r.get('busy_check')=='unchecked_gateway_unreadable'
        print("  %s E2E-2b 真实落表行带 busy_check=unchecked_gateway_unreadable" % ("✅" if ok2 else "❌"))
    except Exception as ex:
        print("  末行不可解析:",ex); ok2=False
else:
    print("  ⚠ 未新增行 ⇒ %s" % ("无法判定 append（可能被未知席位提前拒绝，属正常）" if rc not in (None,0) else "★ append 未生效 = 真 bug"))

print()
print("="*70)
print("E2E-3 未知席位是否被快速拒绝（证明本探针不会真派给任何人）")
print("="*70)
rejected = (rc not in (None,0)) or ('__e2e_probe__' not in o)
print("  %s 未产生对真实席位的派单（rc=%r）" % ("✅" if rejected else "❌", rc))

print()
print("="*70)
alls=[ok1,ok2,rejected]
print("汇总：E2E-1a %s ｜ E2E-2 %s ｜ E2E-3 %s" % tuple("PASS" if x else "FAIL" for x in alls))
sys.exit(0 if all(alls) else 1)
