#!/usr/bin/env python3
"""workflow-api.py —— WORKFLOW 的创建 / 展示 / 挂接接口（总裁 2026-11-29 需求）

总裁原话（需求真源）：
  「提供 WORKFLOW 的创建，展示等接口，每个项目、FT 和 TASK 都要挂接，WORKFLOW 上，
    无法挂接的，VP 要解释；WORKFLOW 的模版就是已经定义的模版。」

⇒ 本件把这句话落成四条机械事实：

  ① **模版就是已定义的模版**：模版不在这里手抄，**从真源文档解析**
       docs/04-ops/任务闭环确定性机制_V4.md（9 条：IPD-FULL / IPD-LITE / WO-FIX / PB-FLOW /
       GOV-CHANGE / BUDGET-REQ / EMERGENCY / SIMPLE / DESIGN-CR）。
     解析失败 ⇒ rc=20（**不许静默用内置副本顶上**：那就成了第二份真源）。

  ② **每个项目 / FT / TASK 都要挂接**：挂接不是人工登记，是**可复算的规则**（每条都留 basis）：
       R1 plan.jsonl 点名            → 挂到该卡所属项目 WORKFLOW
       R2 标题含 FT 号 F-XXX-nn      → 挂到该 FT 的 WORKFLOW（FT 自己挂到项目）
       R3 parent 指向已挂接的卡      → 挂到父卡同一个 WORKFLOW（递归到不动点）
       R4 标题/文档路径含项目关键词  → 挂到该项目 WORKFLOW
       R5 卡上已有 template 字段     → 用该模版（模版名必须在 ① 里）
      未命中 = 挂不上，逐条进"待解释"清单。

  ③ **无法挂接的，VP 要解释**：`explain` 只接受 **VP 席位**（ledger_actor=chenxiaojiu 的
     非 DP 分身 / 或 role 含 vp 的会话）写的解释，逐条 append-only。CTG 席位写不进去
     （判据：解释的责任落在 VP 头上，不能由提出人自己勾掉）。

  ④ **展示**：`show` / `--json` / 页面（tools/workflow-view.py 读本件的 model）。

退出码：0 正常 / 3 有未挂接且未解释 / 20 模版解析失败或写盘失败
"""
import argparse
import datetime
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data/task-registry.jsonl")
TEMPLATE_SOURCE_DECL = os.path.join(ROOT, "config/flow/template-source.json")


def _declared_template_doc():
    """真源由**声明件**给出，不由代码硬编码。

    ★ VP 2026-11-30T12:53：「真源版本不应是代码里的一个字节，应该是数据里的一个字段。」
    返回 (path|None, err|None)。source != approved_source ⇒ 未获批 ⇒ 不许照读。
    """
    if not os.path.exists(TEMPLATE_SOURCE_DECL):
        return None, "真源声明件不存在：%s（不可判，不许回落到硬编码）" % os.path.relpath(
            TEMPLATE_SOURCE_DECL, ROOT)
    try:
        d = json.load(open(TEMPLATE_SOURCE_DECL, encoding="utf-8"))
    except Exception as e:                                    # noqa: BLE001
        return None, "真源声明件解析失败：%s" % e
    # ★ VP 2026-11-30T12:56 更正：声明**已经存在**——`config/flow/templates.json` 的 `meta.source`
    #   才是产业界意义上的"真源字段"（还带 doc_blob/doc_lines/built_by/ts 四个可校验字段）。
    #   本件优先读它；template-source.json 只保留"批准记录"（approved_source / pending_change）。
    _snap = os.path.join(ROOT, "config/flow/templates.json")
    if os.path.exists(_snap):
        try:
            _m = (json.load(open(_snap, encoding="utf-8")) or {}).get("meta") or {}
            if _m.get("source"):
                d = dict(d)
                d.setdefault("snapshot_source", _m.get("source"))
                if not d.get("source") or d.get("source") == d.get("approved_source"):
                    d["source"] = _m["source"]          # 数据字段优先
        except Exception:                                     # noqa: BLE001
            pass
    src, ok_src = d.get("source"), d.get("approved_source")
    if not src:
        return None, "声明件缺 source 字段（不可判，不许回落到硬编码）"
    if src != ok_src:
        return None, "真源变更未获批准：source=%s 而 approved_source=%s（裁定见 %s，工具不许照读）" % (
            src, ok_src, (d.get("pending_change") or {}).get("ref") or "?")
    global _TPL_DECL_APPROVED
    _TPL_DECL_APPROVED = str(d.get("approved_ref") or "")[:60]
    p = os.path.join(ROOT, src)
    if not os.path.exists(p):
        return None, "声明件指向的真源不存在：%s" % src
    return p, None


TPL_META = {"source": "", "templates": 0, "approved_ref": ""}
_TPL_DECL_APPROVED = ""
DOC_TEMPLATES, _TPL_DECL_ERR = _declared_template_doc()
if DOC_TEMPLATES is None:
    DOC_TEMPLATES = ""      # 不回落硬编码：宁可 rc=22，不静默读旧件
CLONES = os.path.join(ROOT, "config/agnet/clones.json")
WDIR = os.path.join(ROOT, "data/workflow")
INSTANCES = os.path.join(WDIR, "instances.jsonl")
ATTACH = os.path.join(WDIR, "attach.jsonl")
EXPLAIN = os.path.join(WDIR, "exceptions.jsonl")
PROJECTS = os.path.join(WDIR, "projects.jsonl")

# 项目清单：项目也是要挂接的实体。关键词用于 R4（标题/文档命中即归属）。
# ★ 这份清单可以被人改（append-only），但**每个项目必须有 owner 与关键词**，否则挂接无从机械判定。
SEED_PROJECTS = [
    {"project_id": "smartag-cog", "title": "SmartAG · COG（认知/记忆/评审台）",
     "owner_seat": "chenxiaojiu", "keywords": ["smartag", "cog", "评审台", "记忆层"]},
    {"project_id": "STEP0", "title": "STEP0 · 任务调度系统（F-INF-06）",
     "owner_seat": "chenxiaojiu", "keywords": ["step0", "f-inf-06", "任务调度", "派单", "workflow"]},
    {"project_id": "DSH-INFRA", "title": "DSH 基础设施（会话/注入/配置闸门）",
     "owner_seat": "chenxiaojiu", "keywords": ["dsh", "注入", "会话割接", "配置闸门", "3081", "8300"]},
]


def now():
    return datetime.datetime.now().astimezone()


def ts():
    return now().isoformat(timespec="seconds")


def read_jsonl(path):
    out = []
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return out


def last_wins(path, key="id"):
    m = {}
    for r in read_jsonl(path):
        if r.get(key):
            m[str(r[key])] = r
    return m


def append_jsonl(path, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


# ───────────────────────── ① 模版：从真源文档解析，不手抄 ─────────────────────────
IGNORED_SUFFIX = []      # DEC-RULE ③：被跳过的字符原文照录，供调用方打印/断言


def load_templates():
    """返回 {name: {stages:[...], when:str, gate:str, doc:path#Lnn}}，解析失败返回 (None, 原因)。"""
    if _TPL_DECL_ERR:
        return None, _TPL_DECL_ERR
    if not os.path.exists(DOC_TEMPLATES):
        return None, "真源文档不存在：%s" % DOC_TEMPLATES
    lines = open(DOC_TEMPLATES, encoding="utf-8").read().split("\n")
    out = {}
    # ★★ 2026-11-30T13:1x：两份真源件的**列序不同**，所以"放宽正则"也读不出来：
    #   V4 表头 = | 模板 id | 适用 | 阶段链（谁做） | 关键出门门禁 |
    #   V5 表头 = | 模板 | 阶段链（谁） | 阶段 → state |
    #   ⇒ 硬取 cells[2] 在 V4 是阶段链、在 V5 是**状态映射** ⇒ 切出 1 段 ⇒ 全表跳过。
    #   改法：**按表头定位列**（表头是件自己声明的列义，列序是数据）。找不到阶段链列表头 ⇒ 不可判。
    def _col_of(header, *keys):
        cs = [c.strip() for c in header.strip().strip("|").split("|")]
        for j, c in enumerate(cs):
            if any(k in c for k in keys):
                return j
        return -1

    tpl_col, stage_col, _hdr = -1, -1, -1
    for _k, ln in enumerate(lines):
        if tpl_col >= 0 and stage_col >= 0:
            break
        if "阶段链" in ln and ln.lstrip().startswith("|"):
            stage_col = _col_of(ln, "阶段链")
            tpl_col = _col_of(ln, "模板")
            _hdr = _k
    if stage_col < 0 or tpl_col < 0:
        return None, ("表头里找不到「模板」或「阶段链」列（所读文件=%s）⇒ 不可判，"
                      "不许按列序猜（两份件的列序不同，猜必错）" % os.path.relpath(DOC_TEMPLATES, ROOT))
    # ★★ DEC-RULE 三步取法（VP 2026-11-30 三次裁定；原正则 `^\|\s*`([A-Z0-9-]+)`\s*\|` 要求
    #   id **严格独占单元格**，于是 `| `DEC-RULE`（新增，DEC 唯一模板） |` 被**静默丢弃**
    #   —— 一份表里"多写了三个字的说明"就足以让整个模板消失，而且不报错。
    #   ① 有成对反引号 ⇒ 取引号内｜② 否则取到第一个不属于 [A-Za-z0-9._-] 的字符｜
    #   ③ **被跳过的字符必须原文照录进 ignored_suffix 并打印** —— 不批"放宽正则"，批"宽松解析 + 强制留痕"：
    #      `DEC-RULE（新增…）` 与"id 后跟脏字符"确实不可区分，所以**不许静默区分**。
    def _id_from_cell(cell):
        # ★ 先剥 markdown 强调标记（`**\`IPD-FULL\`**` 里的 `**` 不是"被跳过的字符"，
        #   它是排版；把它记进 ignored_suffix 会让留痕全是噪声，真留痕反而看不见）。
        cell = cell.replace("**", "").replace("__", "").strip()
        m = re.search(r"`([^`]+)`", cell)
        if m:
            ident, rest = m.group(1), (cell[:m.start()] + cell[m.end():])
        else:
            j = 0
            while j < len(cell) and (cell[j].isalnum() or cell[j] in "._-"):
                j += 1
            ident, rest = cell[:j], cell[j:]
        return ident.strip(), rest.strip()

    # ★★ 宽松解析必须**限定在这张模板表的块内**：改成三步取法后，"首列像 id 且该列有箭头"
    #   会把别处的表格行（B3/C4/D5/E1/E2、甚至一行以 "VP" 开头的说明）也算成模板 ——
    #   实测 8 个变 15 个。**放宽形状的代价必须用"范围"来付，不能用"更多形状"来付。**
    #   ⇒ 从表头行起，只吃连续的表格行；遇到非表格行即结束。
    _n = len(lines)
    _end = _n
    for _k in range(_hdr + 2, _n):
        if not lines[_k].lstrip().startswith("|"):
            _end = _k
            break
    for i, ln in enumerate(lines, 1):
        if i <= _hdr + 2 or i > _end:          # 表头与分隔行跳过；块外不算
            continue
        if not ln.lstrip().startswith("|"):
            continue
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if len(cells) < 3 or max(tpl_col, stage_col) >= len(cells):
            continue
        name, _suffix = _id_from_cell(cells[tpl_col])
        # 只认"像个 id"的首列（全大写/数字/._-），否则是表头、分隔行、说明行
        if not re.match(r"^[A-Z][A-Z0-9._-]*$", name or ""):
            continue
        if _suffix:
            IGNORED_SUFFIX.append({"line": i, "id": name, "ignored_suffix": _suffix})
            print("  ○ DEC-RULE 留痕｜行%d id=%s ⇒ **ignored_suffix=%r**（原文照录）"
                  % (i, name, _suffix))
        else:
            IGNORED_SUFFIX.append({"line": i, "id": name, "ignored_suffix": ""})
        stages = cells[stage_col]
        when = cells[1] if len(cells) > 1 else ""
        gate = cells[3] if len(cells) > 3 else ""
        # 阶段切分：★ 第一版直接按 → 切，结果 IPD-FULL 被切成
        #   "TR2" + "FT" + "SR 分解:syseng；SR/接口/架构:arch，REV 评审)" —— 因为真源里存在
        #   **嵌套括号**："TR2**(OR→FT→SR 分解…)**"。按裸箭头切 = 把括号里的子链当成阶段。
        #   改法：**优先取 ** 粗体段**（真源就是用粗体标阶段的），没有粗体才按括号外的箭头切。
        bold = [b.strip(" —") for b in re.findall(r"\*\*(.+?)\*\*", stages)]
        bold = [re.split(r"[（(]", b)[0].strip() or b for b in bold if b.strip()]
        sts = bold if len(bold) >= 2 else _split_top(stages)
        if len(sts) < 2:
            continue
        out[name] = {"name": name, "when": when, "stages": sts, "gate": gate,
                     "doc": "%s#L%d" % (os.path.relpath(DOC_TEMPLATES, ROOT), i)}
    global TPL_META
    TPL_META = {"source": os.path.relpath(DOC_TEMPLATES, ROOT) if DOC_TEMPLATES else "",
                "templates": len(out), "approved_ref": _TPL_DECL_APPROVED}
    if len(out) < 5:
        return None, ("只解析到 %d 个模版（预期 ≥5）⇒ 所读文件=%s ⇒ 要区分两种处置："
                  "①文件读错 ⇒ 改声明件的 source；②文件格式变了 ⇒ 改正则。"
                  "（两者在 rc=22 上同形，故必须印文件名）" % (
                      len(out), os.path.relpath(DOC_TEMPLATES, ROOT) if DOC_TEMPLATES else "(未解析到声明)"))
    return out, ""


def _split_top(cell):
    """按**括号外**的 → 切分（括号内的子链不算阶段）。"""
    out, buf, depth = [], "", 0
    i = 0
    while i < len(cell):
        ch = cell[i]
        if ch in "（(":
            depth += 1
        elif ch in "）)":
            depth = max(0, depth - 1)
        if depth == 0 and cell.startswith("→", i):
            out.append(buf)
            buf = ""
            i += 1
            continue
        buf += ch
        i += 1
    out.append(buf)
    res = []
    for x in out:
        x = x.replace("**", "").replace("`", "").strip(" —")
        x = re.sub(r"^[\d]+[\.、]\s*", "", x)
        if x:
            res.append(re.split(r"[（(]", x)[0].strip() or x)
    return res


FT_RE = re.compile(r"\bF-[A-Z]+-\d+\b")


def load_projects():
    got = last_wins(PROJECTS, "project_id")
    if not got:
        append_jsonl(PROJECTS, [dict(p, created_ts=ts(), created_by="workflow-api:seed")
                                for p in SEED_PROJECTS])
        got = last_wins(PROJECTS, "project_id")
    return got


class WF:
    """WORKFLOW 实例。id 规则：WF-<SCOPE>-<slug>，例 WF-PROJ-STEP0 / WF-FT-F-INF-06 / WF-TASK-<id>。"""

    def __init__(self, wf_id, template, scope_type, scope_id, title, created_ts=None, created_by="system"):
        self.id = wf_id
        self.template = template
        self.scope_type = scope_type
        self.scope_id = scope_id
        self.title = title
        self.created_ts = created_ts or ts()
        self.created_by = created_by

    def as_row(self, **kw):
        d = {"id": self.id, "template": self.template, "scope_type": self.scope_type,
             "scope_id": self.scope_id, "title": self.title,
             "created_ts": self.created_ts, "created_by": self.created_by}
        d.update(kw)
        return d


def slug(s):
    return re.sub(r"[^A-Za-z0-9._-]+", "-", str(s)).strip("-")[:60]


def wf_id_for(scope_type, scope_id):
    return "WF-%s-%s" % ({"project": "PROJ", "ft": "FT", "task": "TASK"}[scope_type], slug(scope_id))


def template_for_card(card, templates):
    """R5 优先；否则按卡片性质给默认模版（可被 VP 覆盖，覆盖必须留痕）。"""
    t = str(card.get("template") or "").strip()
    if t and t in templates:
        return t, "R5:card.template"
    cat = str(card.get("category") or "")
    title = str(card.get("title") or "")
    if cat in ("DEC", "GOV"):
        return "GOV-CHANGE", "R6:category=%s" % cat
    if cat in ("DEV", "EXE", "DEL", "DESIGN") and re.search(r"缺陷|修复|bug|崩溃", title, re.I):
        return "WO-FIX", "R6:keyword=缺陷修复"
    if cat in ("DEV", "EXE", "DEL", "DESIGN"):
        return "WO-FIX", "R6:category=%s" % cat
    if cat in ("GRV",):
        return "SIMPLE", "R6:category=GRV"
    return "WO-FIX", "R6:fallback"


def census(templates=None, projects=None):
    """挂接判定（纯函数，无副作用）：返回 (attached, unattached, wfs)。"""
    templates = templates or load_templates()[0] or {}
    projects = projects or load_projects()
    cards = last_wins(LEDGER)
    plan = set(last_wins(os.path.join(WDIR, "plan.jsonl")).keys())
    entity, basis = {}, {}

    def put(kind, eid, wf, why):
        if kind == "project":
            entity[("project", eid)] = wf_id_for("project", eid)
            basis[("project", eid)] = why
        else:
            entity[(kind, eid)] = wf
            basis[(kind, eid)] = why

    # 项目层：每个项目自身一个 WORKFLOW
    for pid, p in projects.items():
        put("project", pid, wf_id_for("project", pid), "R0:projects.jsonl")
    # FT 层：标题里的 F-XXX-nn
    for cid, c in cards.items():
        for ft in FT_RE.findall(str(c.get("title") or "")):
            if ("ft", ft) not in entity:
                proj = _project_of(c, projects)
                entity[("ft", ft)] = wf_id_for("ft", ft)
                basis[("ft", ft)] = "R2:title 含 %s（所属项目 %s）" % (ft, proj)
    # TASK 层
    for cid, c in cards.items():
        title = str(c.get("title") or "")
        proj = _project_of(c, projects)
        fts = FT_RE.findall(title)
        if fts:
            entity[("task", cid)] = wf_id_for("ft", fts[0])
            basis[("task", cid)] = "R2:标题含 %s" % fts[0]
        elif cid in plan:
            entity[("task", cid)] = wf_id_for("project", "STEP0")
            basis[("task", cid)] = "R1:plan.jsonl 点名（STEP0 主链）"
        elif str(cid) in {str(x) for x in ([c.get("parent")] if c.get("parent") else [])}:
            pass
        elif proj:
            entity[("task", cid)] = wf_id_for("project", proj)
            basis[("task", cid)] = "R4:关键词命中项目 %s" % proj
        elif str(c.get("category") or "") in ("DEC", "GOV", "AUDIT"):
            # R7：裁决/治理/审计类卡不属任何项目域 ⇒ 挂系统级治理 WORKFLOW。
            # 这不是"硬塞"：这类卡的模版确实是 GOV-CHANGE，阶段链是 提案→评审→批准→落地→验证，
            # 与项目无关。若将来总裁要求"每个 DEC 也必须归到项目"，改这里是**一处**。
            entity[("task", cid)] = "WF-SYS-GOV"
            basis[("task", cid)] = "R7:category=%s（系统级治理）" % c.get("category")
        elif str(c.get("category") or "") == "GRV":
            entity[("task", cid)] = "WF-SYS-OPS"
            basis[("task", cid)] = "R7:category=GRV（日常巡查）"
    # R3：parent 递归到不动点
    for _ in range(6):
        changed = False
        for cid, c in cards.items():
            if ("task", cid) in entity:
                continue
            pid = c.get("parent") or c.get("parent_id")
            if pid and ("task", str(pid)) in entity:
                entity[("task", cid)] = entity[("task", str(pid))]
                basis[("task", cid)] = "R3:parent=%s 已挂接" % pid
                changed = True
        if not changed:
            break
    unattached = [{"type": "task", "id": cid, "title": str(c.get("title") or "")[:60],
                   "status": c.get("status")}
                  for cid, c in cards.items() if ("task", cid) not in entity]
    unattached += [{"type": k, "id": e, "title": "", "status": ""}
                   for (k, e) in entity if False]  # 占位：项目/FT 已在上面全覆盖
    return entity, basis, unattached, cards, templates, projects


def _project_of(card, projects):
    hay = " ".join(str(card.get(k) or "") for k in ("title", "doc", "note", "subject", "ruling")).lower()
    best, score = None, 0
    for pid, p in projects.items():
        s = sum(1 for kw in (p.get("keywords") or []) if kw.lower() in hay)
        if s > score:
            best, score = pid, s
    return best


# ★ 周期巡查（GRV）不套任何流程模版：真源文档的阶段链表里没有 SIMPLE，硬挂会得到一个
#   **空阶段 WORKFLOW**（页面上看着有个工作流，点进去没有阶段）。判据：宁可为 NONE 并写明理由，
#   不许用空模版装作已挂接。
SYS_WFS = {("project", "SYS-GOV"): ("WF-SYS-GOV", "GOV-CHANGE", "系统级治理（裁决/规则/审计）"),
           ("project", "SYS-OPS"): ("WF-SYS-OPS", "NONE", "系统级周期巡查（GRV；无阶段链，非流程单）")}


def ensure_instances(entity, basis, cards, templates, projects, by="system"):
    """把 census 结果物化成 WORKFLOW 实例（幂等：已存在不重复写）。"""
    have = last_wins(INSTANCES)
    new = []
    for (kind, eid), wf in sorted(entity.items()):
        if wf in have:
            continue
        if wf in {v[0] for v in SYS_WFS.values()}:
            meta = next(v for v in SYS_WFS.values() if v[0] == wf)
            new.append(WF(meta[0], meta[1], "project", meta[0].split("-")[-1], meta[2],
                          created_by=by).as_row(basis="R7:系统级"))
            have[wf] = new[-1]
            continue
        if kind == "project":
            title = projects.get(eid, {}).get("title") or eid
            tpl = "IPD-FULL" if eid != "DSH-INFRA" else "GOV-CHANGE"
        elif kind == "ft":
            title = "FT %s" % eid
            tpl = "IPD-FULL"
        else:
            tpl = template_for_card(cards.get(eid) or {}, templates)[0]
            title = str((cards.get(eid) or {}).get("title") or eid)[:70]
        inst = WF(wf, tpl, kind, eid, title, created_by=by)
        new.append(inst.as_row(basis=basis.get((kind, eid), "?")))
        have[wf] = new[-1]
    if new:
        append_jsonl(INSTANCES, new)
    return have, len(new)


def load_all():
    templates, err = load_templates()
    if templates is None:
        print("❌ 模版解析失败：%s" % err, file=sys.stderr)
        return None
    projects = load_projects()
    entity, basis, unattached, cards, templates, projects = census(templates, projects)
    instances, _ = ensure_instances(entity, basis, cards, templates, projects)
    explains = last_wins(EXPLAIN, "id")
    return {"templates": templates, "projects": projects, "cards": cards,
            "entity": entity, "basis": basis, "unattached": unattached,
            "instances": instances, "explains": explains}


def model(M):
    """展示模型：每个 WORKFLOW 的模版阶段 + 挂接实体 + 进度（按模版阶段序推进到哪一格）。"""
    by_wf = {}
    for (kind, eid), wf in M["entity"].items():
        by_wf.setdefault(wf, []).append({"type": kind, "id": eid,
                                         "basis": M["basis"].get((kind, eid), "")})
    wfs = []
    for wid, inst in sorted(M["instances"].items()):
        tpl = M["templates"].get(inst.get("template")) or {"stages": [], "doc": ""}
        mem = by_wf.get(wid, [])
        tasks = [m for m in mem if m["type"] == "task"]
        done = 0
        for m in tasks:
            c = M["cards"].get(m["id"]) or {}
            if str(c.get("status")) in ("done", "closed", "verified", "executed", "accepted"):
                done += 1
        wfs.append({"id": wid, "template": inst.get("template"),
                    "template_doc": tpl.get("doc", ""),
                    "stages": tpl.get("stages", []),
                    "scope": {"type": inst.get("scope_type"), "id": inst.get("scope_id")},
                    "title": inst.get("title"),
                    "n_task": len(tasks), "n_done": done,
                    "n_entity": len(mem),
                    "members": mem[:40],
                    # ★ 流程图需要**每张卡落在哪一格** ⇒ 必须给全量 id（40 条截断只够表格用）
                    "member_ids": [m["id"] for m in tasks]})
    un = []
    for u in M["unattached"]:
        e = M["explains"].get(u["id"])
        un.append(dict(u, explained=bool(e), explain_by=(e or {}).get("by"),
                       explain_why=(e or {}).get("why")))
    explained = [x for x in un if x["explained"]]
    # 簇：把"挂不上"按 (category, 发生月) 聚合 —— VP 的解释对象是**簇**，不是 550 行。
    # ★ 若逼 VP 逐条解释 550 条，他只会写一句"都同意"，那这套机制就退化成走过场。
    clusters = {}
    for u in un:
        c = M["cards"].get(u["id"]) or {}
        cat = str(c.get("category") or "NA")
        month = str(c.get("created_ts") or c.get("updated_ts") or "")[:7] or "NA"
        key = "CL:%s:%s" % (cat, month)
        cl = clusters.setdefault(key, {"cluster": key, "n": 0, "ids": [], "explained": False})
        cl["n"] += 1
        cl["ids"].append(u["id"])
        e = M["explains"].get(key)
        if e:
            cl["explained"] = True
            cl["explain_by"] = e.get("by")
            cl["explain_why"] = e.get("why")
    cl_list = sorted(clusters.values(), key=lambda x: -x["n"])
    return {"generated_at": ts(), "templates": len(M["templates"]),
            "clusters": cl_list,
            "n_cluster_unexplained": len([c for c in cl_list if not c["explained"]]),
            "template_names": sorted(M["templates"].keys()),
            "workflows": wfs, "n_workflow": len(wfs),
            "unattached": un, "n_unattached": len(un),
            "n_unattached_unexplained": len([x for x in un if not x["explained"]]),
            "n_explained": len(explained)}


def is_vp():
    """写解释的人必须是 VP：clones.json 里 ledger_actor=chenxiaojiu 且 clone_id=main。"""
    sid = os.environ.get("DSH_SESSION_ID") or ""
    for c in json.load(open(CLONES, encoding="utf-8")).get("clones", []):
        if str(c.get("sid_current") or "") == sid:
            return (str(c.get("ledger_actor")) == "chenxiaojiu"
                    and str(c.get("clone_id")) in ("main", "VP")), str(c.get("clone_id"))
    return False, "未登记会话"


def template_gap(doc=None):
    """★ 口径 C：**已批准真源**取到几个、**候选**文档有哪几行、两者差在哪 —— 三者同屏。

    ★★ 我上一版的错（2026-11-30T21:2x 自捕）：我直接拿 V5 文档去比 `load_templates()` 的结果，
       得出「生产缺 SIMPLE / DESIGN-CR / DEC-RULE」—— **结论是错的**。
       真源声明 `config/flow/template-source.json` 写着
         source = approved_source = **V4**（现行已批准）｜pending_change 指向 **V5**（候选）
       ⇒ V4 有 8 行、取到 8 个 = **完全正确**；V5 的 11 行是**候选尚未批准**。
       「解析漏了」与「候选未批准」是两件处置相反的事：
         漏了 ⇒ 修解析器｜未批准 ⇒ 走审批（不许照读候选）。
       我上一封把这个差额报成"生产路径上 DEC-RULE 仍被丢"，是**把候选当现行**，现在纠正。

    域=两份文档各自的模板表块｜方法=行首 `| `ID``｜出处=返回值带两个 path 与行号区间。
    本函数**不改形状、不改范围**（那两件要 VP 裁 A/B），只把差额显式印出来。
    """
    import re as _re, json as _j
    def _rows(path):
        """★ 只读**模板表块**：从表头（首列含 模板 id）起，吃连续表格行，遇非表格行即止。
        ★★ 我上一版扫全文档，把 `DEL`/`GRV`/`DEC` 这些**任务号前缀**也当成了模板（14 行），
           而 V4 得 0 行（V4 表头不同 ⇒ 更说明必须先定位表头）。
           **这是今天同族的第三次范围错**（fts/ft_list、set(str)/set(tuple)、现在又 cette 一）。
           ⇒ 判据：先找表头，再吃连续块；**没有表头就返回 None（不可判），不许退化成全文档扫描**。
        """
        try:
            lines = open(path, encoding="utf-8").read().split("\n")
        except OSError:
            return None, None, None
        hdr = None
        for i, l in enumerate(lines, 1):
            if l.startswith("|") and "模板 id" in l:
                hdr = i
                break
        if hdr is None:
            return None, None, None
        out, lo, hi = [], None, None
        for i in range(hdr + 1, len(lines) + 1):
            l = lines[i - 1]
            if not l.startswith("|"):
                break
            m = _re.match(r"\|\s*`([A-Z][A-Z0-9-]+)`", l)
            if m:
                out.append(m.group(1)); lo = lo or i; hi = i
        return out, lo, hi
    try:
        decl = _j.load(open(TEMPLATE_SOURCE_DECL, encoding="utf-8"))
    except (OSError, ValueError):
        decl = {}
    src = os.path.join(ROOT, decl.get("source") or "docs/04-ops/任务闭环确定性机制_V4.md")
    approved = decl.get("approved_source")
    cand = (decl.get("pending_change") or {}).get("to") or (decl.get("pending_change") or {}).get("source")
    cand = os.path.join(ROOT, cand) if cand else None
    parsed = list((load_templates()[0] or {}).keys())
    d_src, lo_s, hi_s = _rows(src)
    d_cand, lo_c, hi_c = _rows(cand) if cand else (None, None, None)
    return {"source": os.path.relpath(src, ROOT), "approved": (approved == decl.get("source")),
            "source_rows": len(d_src) if d_src is not None else None,
            "source_range": [lo_s, hi_s],
            "parsed": len(parsed), "parsed_ids": parsed,
            "parsed_missing_from_source": [x for x in (d_src or []) if x not in parsed],
            "candidate": os.path.relpath(cand, ROOT) if cand else None,
            "candidate_rows": len(d_cand) if d_cand is not None else None,
            "candidate_range": [lo_c, hi_c],
            "candidate_extra": [x for x in (d_cand or []) if x not in (d_src or [])],
            "scope": "各文档模板表块（行首 | `ID`）"}


def main():
    # ★ 口径 C：模板差额先印（stderr，保证 --json 的 stdout 干净）。
    _g = template_gap()
    import sys as _s
    if _g.get("parsed_missing_from_source"):
        _s.stderr.write("[template-gap] ⚠ 真源 %s 有 %s 行，只取到 %s 个 ⇒ **解析漏了 %s**（修解析器）\n"
                        % (_g["source"], _g["source_rows"], _g["parsed"],
                           _g["parsed_missing_from_source"]))
    # ★★ 不可判必须印出来（今天已立：空 ≠ 0）
    if _g.get("source_rows") is None:
        _s.stderr.write("[template-gap] ⚠ 真源 %s 找不到『| 模板 id』表头 ⇒ **差额不可判**（不是 0）\n"
                        % _g["source"])
    if _g.get("candidate") and _g.get("candidate_rows") is None:
        _s.stderr.write("[template-gap] ⚠ 候选 %s 找不到『| 模板 id』表头（V5 用的是别的表头措辞）"
                        "⇒ **候选差额不可判**（不是 0，也不是『没差异』）\n" % _g["candidate"])
    if _g.get("candidate_extra"):
        _s.stderr.write("[template-gap] 真源 %s（已批准=%s，%s 行）｜候选 %s（%s 行）"
                        "⇒ 候选多出 **%s** —— 这是**候选未批准**，不是解析漏（走审批，不许照读）\n"
                        % (_g["source"], _g["approved"], _g["source_rows"],
                           _g["candidate"], _g["candidate_rows"], _g["candidate_extra"]))
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--check", action="store_true")
    sub = ap.add_subparsers(dest="cmd")
    p_c = sub.add_parser("create", help="建一个 WORKFLOW（项目/FT/TASK 任一）")
    p_c.add_argument("--scope-type", required=True, choices=["project", "ft", "task"])
    p_c.add_argument("--scope-id", required=True)
    p_c.add_argument("--template", required=True)
    p_c.add_argument("--title", default="")
    p_s = sub.add_parser("show", help="展示一个 WORKFLOW（阶段 + 挂接实体）")
    p_s.add_argument("--id", required=True)
    p_a = sub.add_parser("attach", help="手工挂接（会写 basis=manual:<by>）")
    p_a.add_argument("--entity-type", required=True, choices=["project", "ft", "task"])
    p_a.add_argument("--entity-id", required=True)
    p_a.add_argument("--wf", required=True)
    p_e = sub.add_parser("explain", help="VP 对『无法挂接』的说明（append-only）")
    p_e.add_argument("--entity-id", required=True)
    p_e.add_argument("--why", required=True)
    sub.add_parser("unattached", help="列无法挂接的实体（VP 必须逐条解释）")
    a = ap.parse_args()

    M = load_all()
    if M is None:
        return 20
    md = model(M)

    if a.cmd == "create":
        if a.template not in M["templates"]:
            print(json.dumps({"ok": False, "code": "E_UNKNOWN_TEMPLATE",
                              "known": sorted(M["templates"].keys())}, ensure_ascii=False))
            return 20
        wid = wf_id_for(a.scope_type, a.scope_id)
        if wid in M["instances"]:
            print(json.dumps({"ok": True, "code": "ALREADY_EXISTS", "id": wid}, ensure_ascii=False))
            return 0
        append_jsonl(INSTANCES, [WF(wid, a.template, a.scope_type, a.scope_id,
                                    a.title or a.scope_id, created_by="workflow-api:create").as_row(
            basis="manual:create")])
        print(json.dumps({"ok": True, "code": "CREATED", "id": wid, "template": a.template,
                          "stages": M["templates"][a.template]["stages"]}, ensure_ascii=False))
        return 0
    if a.cmd == "show":
        w = next((x for x in md["workflows"] if x["id"] == a.id), None)
        if not w:
            print(json.dumps({"ok": False, "code": "E_NO_SUCH_WORKFLOW", "id": a.id}, ensure_ascii=False))
            return 3
        print(json.dumps(w, ensure_ascii=False, indent=1))
        return 0
    if a.cmd == "attach":
        append_jsonl(ATTACH, [{"entity_type": a.entity_type, "entity_id": a.entity_id,
                               "wf": a.wf, "basis": "manual:%s" % (os.environ.get("DSH_CLONE") or "?"),
                               "ts": ts()}])
        print(json.dumps({"ok": True, "code": "ATTACHED", "entity": a.entity_id, "wf": a.wf},
                         ensure_ascii=False))
        return 0
    if a.cmd == "explain":
        ok, clone = is_vp()
        if not ok:
            print(json.dumps({"ok": False, "code": "E_REQUIRES_VP",
                              "error": "『无法挂接』的解释只能由 VP 写（本会话 clone=%s）。"
                                       "提出人自己把缺口勾掉＝自己给自己免检。" % clone},
                             ensure_ascii=False, indent=1))
            return 3
        append_jsonl(EXPLAIN, [{"id": a.entity_id, "why": a.why, "by": "VP(%s)" % clone, "ts": ts()}])
        print(json.dumps({"ok": True, "code": "EXPLAINED", "id": a.entity_id}, ensure_ascii=False))
        return 0
    if a.cmd == "unattached":
        rows = [x for x in md["unattached"] if not x["explained"]]
        print(json.dumps({"n": len(rows), "rows": rows[:200]}, ensure_ascii=False, indent=1))
        return 3 if rows else 0

    if a.json:
        print(json.dumps(md, ensure_ascii=False, indent=1))
        return 3 if md["n_unattached_unexplained"] else 0
    if a.check:
        bad = len([c for c in md["clusters"] if not c["explained"]])
        print("模版 %d｜WORKFLOW %d｜挂不上 %d（未解释 %d）"
              % (md["templates"], md["n_workflow"], md["n_unattached"], bad), file=sys.stderr)
        return 3 if bad else 0
    print("模版 %d：%s" % (md["templates"], " / ".join(md["template_names"])), file=sys.stderr)
    print("WORKFLOW %d 个（实例表 data/workflow/instances.jsonl）" % md["n_workflow"], file=sys.stderr)
    for w in md["workflows"][:20]:
        print("  %-34s %-12s 卡 %3d/%3d  %s" % (w["id"], w["template"], w["n_done"], w["n_task"],
                                                "→".join(w["stages"][:6])), file=sys.stderr)
    print("挂不上：%d 条（未解释 %d）" % (md["n_unattached"], md["n_unattached_unexplained"]),
          file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
