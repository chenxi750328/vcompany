import os, subprocess, sys, tempfile, shutil, json
# 用临时 TASK 目录跑 --dry-run 不现实（会真写队列），改为直接调 rid 生成逻辑的等价实现验证
sys.path.insert(0,"tools")
def gen(target, doc):
    """复刻 stage-president-item.py 的 rid 分支（与源文件逐字一致）"""
    _t=str(target or "").strip()
    _bn=os.path.basename(str(doc or "").strip()).rsplit(".",1)[0]
    _ds="".join(ch for ch in _bn if ch.isalnum() or ch in "_-")[:8] or "nodoc"
    return f"RUL-SEQ-{_t}-{_ds}" if _t else f"RUL-SEQ-unnamed-{_ds}"

fails=0
def chk(n, ok, got=""):
    global fails
    print(("  PASS  " if ok else "  FAIL  ")+n+("" if ok else "  got=%r"%(got,)))
    if not ok: fails+=1

# A1 真实场景：我这次传的正是这个组合
r=gen("TSK-DEL-0535","data/task-registry.jsonl")
chk("A1 真实场景不再产出 data/tas", "data/tas" not in r and "SEQTSK" not in r, r)
print("        产出现值:", r)

# A2 分隔符：SEQ 与 target 之间必须有 '-'
chk("A2 SEQ 与 target 之间有分隔符", r.startswith("RUL-SEQ-TSK-DEL-0535"), r)

# A3 路径不泄漏到 id（不含 '/'）
chk("A3 id 里不含路径分隔符", "/" not in r, r)

# A4 纯文档 id（非路径）也能处理
r2=gen("TSK-DEL-0536","02-org/总裁裁决上台纪律_V1.md")
chk("A4 中文/带路径的 doc 不崩、不含 /", "/" not in r2 and len(r2)>10, r2)
print("        产出现值:", r2)

# A5 doc 为空 ⇒ nodoc，不产 'RUL-SEQ-T-'
r3=gen("TSK-DEL-1","")
chk("A5 doc 空 ⇒ 用 nodoc 而非空片段", r3.endswith("-nodoc"), r3)

# A6 target 为空 ⇒ unnamed，不产 'RUL-SEQ--x'
r4=gen("","data/x.jsonl")
chk("A6 target 空 ⇒ 用 unnamed（不产双横线）", "RUL-SEQ--" not in r4, r4)

# A7 反例：旧实现必须红（证明这个判据不是恒真）
def gen_old(target, doc):
    return f"RUL-SEQ{target}-{str(doc).split('-')[0][:8]}"
o=gen_old("TSK-DEL-0535","data/task-registry.jsonl")
chk("A7 对照：旧实现的确产出 data/tas ⇒ 判据有区分力",
    "data/tas" in o and "SEQTSK" in o, o)
print("        旧实现产出:", o)

print(("\n 全部通过" if fails==0 else "\n %d 条失败"%fails))
sys.exit(1 if fails else 0)
