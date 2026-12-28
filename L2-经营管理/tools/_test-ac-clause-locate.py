#!/usr/bin/env python3
"""判据件：AC 可指认性的四问（陈方瑟 2026-11-29T01:49 §四）。

一阶 正例：ac_clauses 里 cid+text 同 dict ⇒ 指认得原文
二阶 A：无 ac_clauses 且无 acceptance_criteria ⇒ no_field（**缺键**，不是 None）
二阶 B：acceptance_criteria 是 str，且文本里**真的出现 "AC3b" 字样** ⇒ 仍 unstructured（负控：提到 ≠ 指认得）
二阶 C：ac_clauses 有条目但无该 cid ⇒ no_such_cid
二阶 D：cid 有、text 空 ⇒ empty_text
二阶 E：条目只有序号没有 cid ⇒ E_CID_NOT_STORED
三阶 变异：让 str 分支也"按字样命中"⇒ 二阶 B 翻绿（证明 unstructured 这一档保住的正是它）
"""
import json, os, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "ac-clause-locate.py")
OK, NG = [], []


def ck(n, c, d=""):
    (OK if c else NG).append(n)
    print(("  ✅ " if c else "  ❌ ") + n + (("  ← " + repr(d)) if d != "" else ""))


def run(rows, *args, tool=TOOL):
    d = tempfile.mkdtemp()
    p = os.path.join(d, "reg.jsonl")
    with open(p, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    env = dict(os.environ, TASK_REGISTRY=p)
    r = subprocess.run([sys.executable, tool] + list(args), capture_output=True, text=True, env=env)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"_raw": (r.stdout + r.stderr)[-300:]}


def main():
    print("一阶 正例：ac_clauses cid+text 同 dict")
    c = {"id": "C1", "ac_clauses": [{"cid": "AC3a", "text": "t1"}, {"cid": "AC3b", "text": "写入条数==1"}]}
    rc, j = run([c], "--card", "C1", "--cid", "AC3b", "--json")
    ck("rc=0 且 text 命中", rc == 0 and j.get("text") == "写入条数==1", j.get("text"))

    print("\n二阶 A：两个字段都没有 ⇒ no_field（缺键）")
    rc, j = run([{"id": "C1"}], "--card", "C1", "--cid", "AC3b", "--json")
    ck("rc=20 且 absent_reason=no_field", rc == 20 and j.get("absent_reason") == "no_field", j.get("absent_reason"))

    print("\n二阶 B：str 里**真的出现** AC3b 字样 ⇒ 仍 unstructured（提到 ≠ 指认得）")
    rc, j = run([{"id": "C1", "acceptance_criteria": "①… ②… ③AC3b 写入条数==1 ④…"}],
                "--card", "C1", "--cid", "AC3b", "--json")
    ck("rc=20 且 absent_reason=unstructured 且 mentioned_in_text=true",
       rc == 20 and j.get("absent_reason") == "unstructured" and j.get("mentioned_in_text") is True, j)

    print("\n二阶 C：ac_clauses 有别条、没这条 ⇒ no_such_cid")
    rc, j = run([{"id": "C1", "ac_clauses": [{"cid": "AC1", "text": "x"}]}], "--card", "C1", "--cid", "AC3b", "--json")
    ck("rc=20 且 absent_reason=no_such_cid", rc == 20 and j.get("absent_reason") == "no_such_cid", j.get("absent_reason"))

    print("\n二阶 D：cid 有但 text 空 ⇒ empty_text（≠ 指认成功）")
    rc, j = run([{"id": "C1", "ac_clauses": [{"cid": "AC3b", "text": "  "}]}], "--card", "C1", "--cid", "AC3b", "--json")
    ck("rc=20 且 absent_reason=empty_text", rc == 20 and j.get("absent_reason") == "empty_text", j.get("absent_reason"))

    print("\n二阶 E：只有序号、没有 stored cid ⇒ E_CID_NOT_STORED")
    rc, j = run([{"id": "C1", "ac_clauses": [{"text": "写入条数==1"}]}], "--card", "C1", "--cid", "AC3b", "--json")
    ck("rc=20（不能靠序数指认）", rc == 20, j.get("absent_reason"))

    print("\n二阶 F：census 全库分档（缺口必须与可指认分开报）")
    rc, j = run([{"id": "A", "ac_clauses": [{"cid": "AC1", "text": "x"}]},
                 {"id": "B", "acceptance_criteria": "AC1 …"},
                 {"id": "C"}], "--census", "--json")
    d = j.get("dist") or {}
    ck("ok=1 且 unstructured=1 且 no_field=1", d.get("ok") == 1 and d.get("unstructured") == 1 and d.get("no_field") == 1, d)

    print("\n二阶 G：三格必须分开（陈方瑟 03:12 §二：unstructured 是三格合一）")
    _cjk = "AC3a（其一）：t1\nAC3b（其二）：t2\nAC3c（其三）：t3"
    rc, j = run([{"id": "M", "acceptance_criteria": _cjk},
                 {"id": "H", "acceptance_criteria": "AC1 说明：这是头但没有连注\n正文…"},
                 {"id": "N", "acceptance_criteria": "全文没有任何标记"}],
                "--census", "--json")
    k = j.get("str_kinds") or {}
    ck("①locatable_by_marker=1｜②headed_not_delimited=1｜③no_ac_marker=1（三格各 1，不是 unstructured=3）",
       k.get("locatable_by_marker") == 1 and k.get("headed_not_delimited") == 1
       and k.get("no_ac_marker") == 1, k)
    ck("三格之和 == str 卡数（分母自洽）", j.get("str_kinds_sum_eq_str_cards") is True, j.get("str_cards"))

    print("\n一阶 D 档：--marker-rule 按文本约定指认，且必须带 marker_span")
    rc, j = run([{"id": "M", "acceptance_criteria": _cjk}], "--card", "M", "--cid", "AC3b",
                "--marker-rule", "--json")
    sp = j.get("marker_span") or {}
    ck("rc=0 且 source=text_marker 且 text 只含其二", rc == 0 and j.get("source") == "text_marker"
       and "t2" in (j.get("text") or "") and "t3" not in (j.get("text") or ""), (rc, j.get("source")))
    ck("marker_span 三件齐（start/end/len）+ sha8 可复算", all(x in sp for x in ("start", "end", "len"))
       and len(str(sp.get("sha8") or "")) == 8, sp)
    ck("带 guarantee/warn：读者必须知道这是约定担保不是 schema 担保",
       "约定" in str(j.get("guarantee") or "") and "报警" in str(j.get("warn") or ""), j.get("guarantee"))

    print("\n二阶 H：--marker-rule 下 ②③ 各自成档（不许都叫 unstructured）")
    rc2, j2 = run([{"id": "H", "acceptance_criteria": "AC1 说明：这是头但没有连注\n正文…"}],
                  "--card", "H", "--cid", "AC1", "--marker-rule", "--json")
    rc3, j3 = run([{"id": "N", "acceptance_criteria": "全文没有任何标记"}],
                  "--card", "N", "--cid", "AC1", "--marker-rule", "--json")
    ck("②⇒headed_not_delimited（要补连注，不是改卡）", j2.get("absent_reason") == "headed_not_delimited", j2.get("absent_reason"))
    ck("③⇒no_ac_marker（这一格才是真缺口：必须改卡）", j3.get("absent_reason") == "no_ac_marker", j3.get("absent_reason"))

    print("\n六档 E_SPAN_MISMATCH：指住了但内容不对（不是『指不住』）")
    rc4, j4 = run([{"id": "M", "acceptance_criteria": _cjk}], "--card", "M", "--cid", "AC3b",
                  "--marker-rule", "--expect-sha8", "deadbeef", "--json")
    ck("rc=20 且 absent_reason=E_SPAN_MISMATCH 且带 expected/computed 双摘要",
       rc4 == 20 and j4.get("absent_reason") == "E_SPAN_MISMATCH"
       and j4.get("expected_sha8") and j4.get("computed_sha8"), (rc4, j4.get("absent_reason")))

    print("\n三阶 变异：str 分支也按字样命中 ⇒ 二阶 B 翻绿")
    src = open(TOOL, encoding="utf-8").read()
    mut = os.path.join(ROOT, "tools", "_mut-acl-%d.py" % os.getpid())
    open(mut, "w", encoding="utf-8").write(src.replace(
        '''        mentioned = bool(re.search(re.escape(w), ac))''',
        '''        mentioned = bool(re.search(re.escape(w), ac))
        if mentioned:
            return True, {"cid": w, "text": ac, "source": "acceptance_criteria_str"}''', 1))
    try:
        rc, _ = run([{"id": "C1", "acceptance_criteria": "③AC3b 写入条数==1"}],
                    "--card", "C1", "--cid", "AC3b", "--json", tool=mut)
        ck("变异体 rc=0 ⇒ 二阶 B 会失败（证明 unstructured 这一档保住的正是它）", rc == 0, rc)
    finally:
        os.remove(mut)

    print("\n判定：PASS=%d FAIL=%d" % (len(OK), len(NG)))
    return 0 if not NG else 1


if __name__ == "__main__":
    sys.exit(main())
