import re
#!/usr/bin/env python3
"""rules/registry.json → rules/RULES.md（人读版）+ rules/.fingerprint（看护用）

2026-11-21 增补（TSK-DEC-0381 的「批准 ≠ 注入」修法，路 B）：
  同一份 registry 还投影一段到 `config/rules/ag-rules.md`（**真正注入 AG 上下文的那份**），
  位置由标记 `<!-- REGISTRY-AUTO:BEGIN -->` / `<!-- REGISTRY-AUTO:END -->` 限定。
  这样「总裁批准 → registry approved → 下一次渲染 → 注入件里出现」是一条链，
  不再需要人工搬运（路 A 只是补这一次搬运，下次审批还会漏）。

  两个开关（都可回滚）：
    - 标记缺失 ⇒ 拒绝改注入件（exit 3），绝不整篇重写（保手写段）
    - `config/rules/.auto-inject-disabled` 存在 ⇒ 本次跳过注入投影（一键回滚）
  写完必须同步看护基线（.ag-rules.fingerprint + .approved 快照），否则 rules-guard
  会把这次合法投影判成「未审批修改」并回滚 —— 这一步不能省。
"""
import hashlib, json, os, datetime, sys

BASE = "/home/cx/dptest"
REG = f"{BASE}/rules/registry.json"
MD = f"{BASE}/rules/RULES.md"
FP = f"{BASE}/rules/.fingerprint"
LABEL = {"approved": "✅ 已生效", "proposed": "⏳ 待批", "rejected": "❌ 已驳回", "superseded": "↩️ 已取代"}


AG_MD = f"{BASE}/config/rules/ag-rules.md"
AG_FP = f"{BASE}/config/rules/.ag-rules.fingerprint"
AG_SNAP = f"{BASE}/config/rules/.approved/ag-rules.md"
AG_AUDIT = f"{BASE}/rules/ag-rules-audit.jsonl"
AG_DISABLE = f"{BASE}/config/rules/.auto-inject-disabled"
AG_BEGIN = "<!-- REGISTRY-AUTO:BEGIN -->"
AG_END = "<!-- REGISTRY-AUTO:END -->"
INJECT_SCOPES = {"全员", "all", "company"}
INJECT_INDEX_ONLY = True   # 注入段只放索引（分层·按需触发）



_TAIL_TOKEN = re.compile(r"[A-Za-z0-9_.\-]+\Z")
# 例外/许可/否定词：回退把它们切掉时要把它们补回来（见 _trig18 末段）
_EXC_NEAR = re.compile(r"^[^，。（）]{0,4}?(但|除非|仅当|例外|允许|不得|禁止)")


def _trig18(text, n=18, trace=None):
    """索引行触发语：截 18 字但**不切在词/引号中间**（总裁 2026-11-25 指出 "…的 in" 这种半词
    让人第一眼就懵）。规则：从 n 往前退到最近的「」/，/（/空格边界；退不到就用满 n。"""
    def _mark(p):
        # ★ 2026-11-30T02:5x（陈方弦 §9.459 判据 2：「一条修复分支若不可达，效果等于零，
        #   而它的存在会让作者停止寻找」）：这里把**走了哪条分支**记下来，
        #   判据件据此证明"补回例外词"那条分支真的被执行过 —— 死代码不再看起来像修好。
        if isinstance(trace, list):
            trace.append(p)
        return p

    s = str(text or "")
    if len(s) <= n:
        _mark("short")
        return s.rstrip()
    cut = s[:n]
    out = None
    for i in range(len(cut) - 1, max(n - 8, 4), -1):
        if cut[i] in "」，。（( 、":
            # ★ 2026-11-30T02:0x 修：这里原来直接 return，于是下面"补回例外词"的分支**永远走不到**
            #   （R-20261215 恰好在第 15 字撞到空格，例外词「例外」在第 16 字，被整段丢掉）。
            #   ⇒ 先记下 out，统一在末尾补例外词再返回。
            out = cut[:i + 1].rstrip()
            _mark("punct")
            break
    # ★★★ 2026-11-30T01:1x（总裁令逐条核对注入件时发现，比"半词"更坏一层）：
    #   没找到标点边界时，原实现直接 `return cut` ⇒ **切在标识符中间会造出一个假标识符**：
    #   R-20261221 原文「必须声明 rc_namespace（件内局部码…」被注入成「必须声明 **rc_names**」——
    #   `rc_names` 是 `rc_namespace` 的前缀，**看起来完全像一个真字段名**，照着做的人会声明错字段。
    #   ⇒ 切点落在 ASCII 标识符中间时，退到该标识符之前：**宁可少说，不许说错的**。
    if out is None:
        m = _TAIL_TOKEN.search(cut)
        out = cut[:m.start()].rstrip() if m else cut.rstrip()
        _mark("token" if m else "plain")
    # ★★★ 2026-11-30T02:0x（陈方弦让我核 A 类 5 条的例外位置，实测出这一格）：
    #   边界回退**本身就是一次截断**：R-20261215 正文「台账 append-only 的例外边界（…」，
    #   18 字预算里「例外」在第 16 字（在预算内！），但回退到空格处只剩 15 字 ⇒ **只差 2 个字就把它删了**。
    #   ⇒ 回退后若紧邻的 6 字内有"例外/许可/否定"词，且补上后不超预算 +4，则**补到该词结束**：
    #     宁可多占 2 字，不许把"有例外"说成"没例外"。
    _tail = str(s or "")[len(out):len(out) + 6]
    _hit = _EXC_NEAR.search(_tail)
    if _hit and len(out) + _hit.end() <= n + 4:
        _mark("exc_restore")
        return (out + _tail[:_hit.end()]).rstrip()
    return out

def render_inject_block(rules):
    """把 registry 里 approved 且 scope 面向全员的规则，渲染成注入件中的一个区块。"""
    # 2026-11-24 总裁「废TOKEN」口径 + TSK-DEC-0476 方案A：注入段只收 rule/ban（必须做/禁止做），
    # process 类属说明性长文，只进 rules/RULES.md 留档，不塞进每个请求。
    # 2026-11-24 总裁「规则这么多没生效，怎么不处理正确呢」——
    # 旧过滤按 scope∈{全员,all,company} 且 kind∈{rule,ban} 选，结果：
    #   scope=编排器 8 条 + scope=运维 1 条 + kind=process 5 条 = 11 条已批规则**对任何 AG 都不注入**，
    #   等于「批准了但没人看得见」。这不是省 token，是静默失效。
    # 现在：**所有已批规则全量进索引**，用〔必须/禁止/参数·scope〕标签区分载体，靠 22 字触发语控体积。
    picked = [r for r in rules if r.get("status") in ("approved", "effective")]
    # 注入是有硬上限的（plugins/l1l2-live.js：规则段 ≤2400 字、总 ≤3600 字），
    # 所以①新批的排前面（超出上限时保住最新的裁决）②每条压成一行短摘要（全文留在 rules/RULES.md）
    picked.sort(key=lambda r: str(r.get("approved_at") or r.get("effective_from") or ""), reverse=True)
    out = [AG_BEGIN,
           "## 注册表已批准规则（自动同步段 · 勿手改）",
           "",
           "> 本段由 `rules/registry.json` 经 `tools/rules-render.py` 生成，每次批准后自动刷新。",
           "> 上文手写条目与本节冲突时，**以本节为准**（本节只收录总裁已批的规则）。",
           ""]
    if not picked:
        out.append("_（当前无已批准的全员规则）_")
    for r in picked:
        text = " ".join(str(r.get("text") or "").split())
        # 分层（总裁 2026-11-24「和 SKILL 一样分层，按需触发，prompt 里放那么多干啥」）：
        # prompt 只放索引行（id + 触发语 ≤28 字），正文按需取（rules/RULES.md / tools/rules-get.py --id）
        if INJECT_INDEX_ONLY:
            # 索引行：id〔类别·scope〕触发语（22 字内）。全量进，靠标签分载体，不再静默丢弃。
            _k = str(r.get("kind") or "")
            _sc0 = str(r.get("scope") or "")
            tag = {'rule': '必须', 'must': '必须', 'ban': '禁止', 'forbid': '禁止',
                   'fact': '事实', 'process': '参数', 'config': '参数'}.get(_k, '未分类')
            sc = '' if _sc0 in ('全员', 'all', 'company') else f'·{_sc0}'
            # 18 字触发语 + 不补省略号：注入器总长上限 3600 ⇒ 19/30 席会被硬截（实测 rules 段 2467 + L1/L2 占 1144），
            # 压到 ~1600 才能保证每个 AG 都读得全。全文一律 rules/RULES.md。
            out.append(f"- {r.get('id')}〔{tag}{sc}〕{_trig18(text)}")
            continue
        # 一行一条，正文超 80 字截断 —— 注入段要装得下全部已批规则，全文点 id 看 rules/RULES.md
        short = text if len(text) <= 80 else text[:80] + '…'
        out.append(f"- **{r.get('id')}**：{short}")
    out.append("")
    out.append("> 正文不在 prompt 里：需要全文时读 `rules/RULES.md` 或 `python3 tools/rules-get.py --id <R-id>`（按需触发）。")
    out.append(AG_END)
    return "\n".join(out), [r.get("id") for r in picked]


def apply_inject(rules, dry_run=False):
    """把 REGISTRY-AUTO 区块写进 ag-rules.md，并同步看护基线。返回 (ok, msg)。"""
    if os.path.exists(AG_DISABLE):
        return True, "注入投影已禁用（.auto-inject-disabled 存在），跳过"
    if not os.path.exists(AG_MD):
        return False, f"注入件不存在: {AG_MD}"
    block, ids = render_inject_block(rules)
    cur = open(AG_MD, encoding="utf-8").read()
    if AG_BEGIN not in cur or AG_END not in cur:
        return False, (f"注入件缺标记 {AG_BEGIN} / {AG_END} —— 拒绝整篇重写（会冲掉手写段）。"
                       "请先在两处插入标记再跑")
    # ★★★ 2026-12-06（业界雷达 TSK-DEL-0942 第 1 期 A1 ｜ 总裁授权直接改）：
    #   原实现 `cur.split(AG_BEGIN)[0]` 取**第一次出现**、`split(AG_END,1)[1]` 取**第一个 END 之后**，
    #   于是"文件里出现第二个标记字面量"就会**静默写坏**。实测（诱饵 = 文档里教人怎么用标记，
    #   即写文档的正常行为）：head 切在诱饵处、tail 切在真 END 之后 ⇒ 示例句被从中间截断、
    #   新块插进句子中间、旧整块原样留着（两块并存），而 apply_inject 返回 ok=True，**零报错**。
    #   同型修复见上游 spec-kit 1.4.8「Ignore HTML comment blocks during Markdown section
    #   replacement」(#5683) —— 见 reports/research/业界工具雷达/2026-12-06.md。
    #   判据：标记必须**唯一**（0 = 缺标记，走上面那条；>1 = 拒绝猜「哪一对是真的」）。
    _nb, _ne = cur.count(AG_BEGIN), cur.count(AG_END)
    if _nb != 1 or _ne != 1:
        return False, (f"注入件里标记不唯一：BEGIN × {_nb}、END × {_ne}（必须各 1 次）。"
                       "拒绝猜「哪一对是真的」——多出来的通常是文档/代码块里贴的示例字面量。"
                       "修法：示例里别写完整标记（拆开写，或只写一半）；确需多处投影时先改判据再改文件。"
                       "★ 本条不加就会静默写坏（示例句被截断 + 新旧两块并存），"
                       "负控见 tools/_test-rules-render-marker-uniq.py")
    head = cur.split(AG_BEGIN)[0]
    tail = cur.split(AG_END, 1)[1]
    new = head + block + tail
    if new == cur and "--resync-baseline" not in sys.argv:
        return True, f"注入段已是最新（{len(ids)} 条：{','.join(ids)}）"
    if new == cur:
        # 显式重同步：内容没变但要让「指纹+快照+审计」回到可信状态（例如文件被手工复原过）
        _write_baseline(cur, ids, extra={"resync": True})
        return True, f"基线已重同步（{len(ids)} 条，指纹 {hashlib.sha256(cur.encode()).hexdigest()[:12]}）"
    if dry_run:
        return True, f"dry-run：将写入 {len(ids)} 条（{','.join(ids)}）"
    open(AG_MD, "w", encoding="utf-8").write(new)
    fp = _write_baseline(new, ids)
    return True, f"已投影 {len(ids)} 条到注入件（{','.join(ids)}），指纹 {fp[:12]}"


def _write_baseline(content, ids, extra=None):
    """同步看护基线：快照 + 指纹 + 审计。这是「合法写入」与「手改」的分界线。"""
    os.makedirs(os.path.dirname(AG_SNAP), exist_ok=True)
    open(AG_SNAP, "w", encoding="utf-8").write(content)
    sha = hashlib.sha256(content.encode("utf-8")).hexdigest()
    meta = {"sha256": sha, "at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
            "via": "rules-render(registry projection)", "ids": ids}
    if extra:
        meta.update(extra)
    json.dump(meta, open(AG_FP, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    rec = {"ts": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
           "action": "registry_projection", "ids": ids, "sha256": sha, "by": "rules-render.py"}
    if extra:
        rec.update(extra)
    with open(AG_AUDIT, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return sha


# ── 个人守则投影（2026-11-22 总裁：不用另搞流程，走守则看板 + scope=某个 AG）────────────
# 生效范围写 AG id（如 scope=chenxiaojiu）⇒ 批准后写进 data/<ag_id>/AGENTS.md 的受控区块。
# 那个文件本来就被 l1l2-live 当 L1 身份每请求注入，所以**不用改插件、不用重启**。
AG_SCOPE_BEGIN = "<!-- REGISTRY-AG:BEGIN -->"
AG_SCOPE_END = "<!-- REGISTRY-AG:END -->"
AG_LOCAL_AUDIT = f"{BASE}/rules/ag-local-audit.jsonl"


ROLE_SCOPES = {"编排器", "运维", "审计", "测试", "qa", "dev", "arch", "syseng", "probe", "ccb", "开发", "架构"}


def known_ags():
    """data/ 下带 AGENTS.md 的目录 = 可挂个人守则的 AG；再并上 clones.json 的 clone_id。"""
    out = set()
    data_dir = f"{BASE}/data"
    if os.path.isdir(data_dir):
        for name in os.listdir(data_dir):
            if os.path.exists(os.path.join(data_dir, name, "AGENTS.md")):
                out.add(name)
    try:
        cl = json.load(open(f"{BASE}/config/agnet/clones.json", encoding="utf-8"))
        for c in (cl.get("clones") or []):
            cid = c.get("clone_id") or c.get("id")
            if cid:
                out.add(cid)
            if c.get("ag_id"):
                out.add(c["ag_id"])
    except (FileNotFoundError, json.JSONDecodeError):
        pass
    return out


def apply_ag_local(rules, dry_run=False):
    """把 scope=<ag_id> 且已批准的守则，投影进 data/<ag_id>/AGENTS.md 受控区块。"""
    ags = known_ags()
    groups = {}
    unknown = []
    for r in rules:
        if r.get("status") not in ("approved", "effective"):
            continue
        sc = str(r.get("scope") or "")
        if sc in ("全员", "all", "company", ""):
            continue
        if sc in ROLE_SCOPES:
            continue  # 岗位范围（非个人），不进个人守则
        if sc not in ags:
            unknown.append((r.get("id"), sc))
            continue
        groups.setdefault(sc, []).append(r)
    for _id, sc in unknown:
        print(f"[ag-local] ⚠️ {_id} 的生效范围 '{sc}' 不是已知 AG（data/*/AGENTS.md 或 clones.json），跳过")

    changed = []
    for ag in sorted(ags):
        path = os.path.join(BASE, "data", ag, "AGENTS.md")
        if not os.path.exists(path):
            continue
        txt = open(path, encoding="utf-8").read()
        body = groups.get(ag) or []
        if body:
            body.sort(key=lambda r: str(r.get("id")))
            block = [AG_SCOPE_BEGIN,
                     "## 我的个人守则（守则看板批准 · 自动同步 · 勿手改）",
                     "",
                     "> 由 `rules/registry.json` 经 `tools/rules-render.py` 生成：生效范围=本 AG 的条目。",
                     "> 与全员守则冲突时**全员守则优先**。",
                     ""]
            for r in body:
                t = " ".join(str(r.get("text") or "").split())
                block.append(f"- **{r.get('id')}**（AG 个人，{(r.get('approved_at') or r.get('effective_from') or '—')[:10]}）：{t}")
            block.append(AG_SCOPE_END)
            new = block_text = "\n".join(block)
        else:
            block_text = ""
            new = ""

        if AG_SCOPE_BEGIN in txt:
            head, rest = txt.split(AG_SCOPE_BEGIN, 1)
            _old, tail = rest.split(AG_SCOPE_END, 1)
            rebuilt = (head + block_text + tail) if block_text else (head.rstrip() + "\n" + tail.lstrip("\n").lstrip("\n"))
            rebuilt = rebuilt.replace("\n\n\n", "\n\n")
        else:
            rebuilt = (txt.rstrip() + "\n" + (("\n" + block_text) if block_text else ""))

        if rebuilt != txt:
            changed.append((ag, len(body), "写" if block_text else "清"))
            if not dry_run:
                open(path, "w", encoding="utf-8").write(rebuilt)
    if changed:
        with open(AG_LOCAL_AUDIT, "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                                "changes": [{"ag": a, "count": n, "op": op} for a, n, op in changed]},
                               ensure_ascii=False) + "\n")
        print(f"[ag-local] ✅ 个人守则投影：{', '.join(f'{a}({n}条{op})' for a, n, op in changed)}")
    else:
        print("[ag-local] ✅ 个人守则投影：无变化")
    return True


def main():
    import _cli
    _cli.parse_args(prog="tools/rules-render.py",
                    description="规则 registry → config/rules/ag-rules.md 渲染（rules-approve/rules-guard 裸调，默认写盘；--dry-run 干跑）",
                    allowed=("--dry-run", "--resync-baseline"))
    d = json.load(open(REG, encoding="utf-8"))
    rules = d.get("rules", [])
    from collections import Counter
    c = Counter(r.get("status") for r in rules)
    lines = ["# RULES · 公司规则总表（唯一规则源）", "",
             "> 本文件由 `rules/registry.json` 生成，**不要手改**（手改会被看护回滚）。",
             "> 改规则唯一路径：`tools/rules-propose.py` 提议 → 总裁在工作台批准 → `tools/rules-approve.py` 生效。",
             f"> 生成时间：{datetime.datetime.now().astimezone().isoformat(timespec='seconds')}",
             f"> 统计：共 {len(rules)} 条 ｜ " + " ｜ ".join(f"{LABEL.get(k,k)} {v}" for k, v in c.items()), "",
             "| ID | 状态 | 生效范围 | 生效时间 | 规则 | 来源 |", "|---|---|---|---|---|---|"]
    for r in sorted(rules, key=lambda x: x.get("id", "")):
        text = str(r.get("text", "")).replace("|", "\\|")[:120]
        lines.append(f"| {r.get('id')} | {LABEL.get(r.get('status'), r.get('status'))} | {r.get('scope','')} | "
                     f"{r.get('effective_from','')} | {text} | `{r.get('source','')}` |")
    lines += ["", "## 审批记录", "", "| ID | 批准人 | 批准时间 | 证据 |", "|---|---|---|---|"]
    for r in sorted(rules, key=lambda x: x.get("id", "")):
        if r.get("status") == "approved":
            lines.append(f"| {r.get('id')} | {r.get('approved_by','')} | {r.get('approved_at','')} | {r.get('evidence','—')} |")
    open(MD, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    fp = hashlib.sha256(open(MD, "rb").read()).hexdigest()
    json.dump({"md_sha256": fp, "at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
               "count": len(rules), "by_status": dict(c)}, open(FP, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"已生成 {MD}（{len(rules)} 条）｜指纹 {fp[:12]}")
    # 注入件投影（路 B：批准即注入）
    try:
        ok, msg = apply_inject(rules, dry_run=("--dry-run" in sys.argv))
    except Exception as e:  # 投影失败不得影响人读版生成，但必须响亮报出
        ok, msg = False, f"注入投影异常：{e}"
    print(("[inject] ✅ " if ok else "[inject] ❌ ") + msg)
    if not ok:
        sys.exit(3)
    try:
        apply_ag_local(rules, dry_run=("--dry-run" in sys.argv))
    except Exception as e:  # 个人守则投影失败不影响全员投影
        print(f"[ag-local] ❌ 投影异常：{e}")
        sys.exit(4)


if __name__ == "__main__":
    main()
