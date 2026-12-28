# WO-REV-文档可读性 · 拟答复草稿

> **状态：拟答复草稿，待总裁确认闭环**（§15：不自签、不代答、不闭环）  
> AG：DOC 席受托（本稿由 chenxiaojiu 代 DOC 复算落盘）｜日期：2026-10-09（Asia/Shanghai）  
> 对应评审批注：**#26**（TR2 评审包看不懂 / 是否给 AG 自用）· **#29**（OR 合并表表单土）· **#42**（smartag-TR1 看不懂）· **#43**（VERDICT 标题与读者动作）  
> 真源：`reviews-site/raw/`、`reviews-site/docs/`（任务书口径）；评审页 `reviews-site/*.html`；批注 `reviews-site/data/annotations.jsonl`

---

## 0. 结论摘要（供总裁批注用，非最终答复）

| 批注 | 复算结论 | 缺口类型 |
|------|----------|----------|
| **#26** | [`TR2-IPD-review-package.html`](../../reviews-site/TR2-IPD-review-package.html) 首段已写「报件人/评审流」，但**缺「读者=总裁/VP」与「需要你=签 GO/NO-GO 或批注闭环」**；正文是 ENG 向技术验收摘要（R-COG、cos、冒烟 log），**默认读者=交付 AG + QA**，总裁会感到「像 AG 内部周报」。 | **读者与动作未前置** + **对象/门径标题不足** |
| **#29** | [`01-OR-list-merged.html`](../../reviews-site/01-OR-list-merged.html) 为 Pandoc 默认 `<table>`（无 `review-ui.css`），§3「九项字段」宽表列多、无「总裁只需看」列，视觉与 [`summary.html`](../../reviews-site/summary.html) 不一致。 | **呈现层缺口**（样式/信息分层） |
| **#42** | [`smartag-TR1.html`](../../reviews-site/smartag-TR1.html) 是**门禁仪表盘**（8 表 / 5 panel / 0 正文 `<p>`），**无「读者动作」行**；术语（scope、FAIL 脚本名、WO 账本）偏 INF/QA。 | **页面类型未标注** + **缺总裁入口（待办链接/裁决队列摘要）** |
| **#43** | 全库 **11** 个 `VERDICT*/verdict*.md` **均无**规范首行「读者 / 需要你做什么 / 复算命令」；标题多写「T-0x / 主编 / 模型名」，**未写门径与总裁动作**。 | **命名与首行模板缺失**（系统性） |

**总裁动作（本稿仅列出，不代答）：** 对上述四类缺口是否采纳 §3 命名规范 + §4 页面改造范围给 **择一**：「仅文档/template 修订」「评审台 UI 一并改」「维持现状、靠 todo 页处置」——需总裁在 [`todo.html`](../../reviews-site/todo.html) 或批注答复中明示。

---

## 1. 复算：全部 VERDICT 类 md 标题与「读者 / 动作 / 复算」

### 1.1 复算命令

```bash
cd /home/cx/dptest
python3 << 'PY'
import re, pathlib
root = pathlib.Path(".")
files = sorted({str(f.resolve()): f for f in list(root.glob("**/VERDICT*.md")) + list(root.glob("**/verdict*.md"))}.values())
pat = {
    "读者": re.compile(r"读者"),
    "动作": re.compile(r"需要你|请你|待签|待裁决|签裁决"),
    "复算命令": re.compile(r"复算命令|复算：|curl |python3? |node "),
}
print("| 文件 | 首行标题 | 读者 | 动作 | 复算命令 |")
print("|---|---|:---:|:---:|:---:|")
for f in files:
    text = f.read_text(encoding="utf-8", errors="replace")
    title = text.splitlines()[0].replace("|", "\\|")[:100]
    fl = {k: bool(p.search(text)) for k, p in pat.items()}
    print(f"| `{f}` | {title} | {'Y' if fl['读者'] else 'N'} | {'Y' if fl['动作'] else 'N'} | {'Y' if fl['复算命令'] else 'N'} |")
print(f"\n共 {len(files)} 个文件")
PY
```

### 1.2 复算输出（2026-10-09T15:52+08:00）

| 文件 | 首行标题 | 读者 | 动作 | 复算命令 |
|---|---|:---:|:---:|:---:|
| `comparisons/T-01-01concept/verdict.md` | # T-01 · 01-concept 裁决（主编：QWEN qwen3.8:27b） | N | N | N |
| `comparisons/T-02-02requirement/verdict.md` | # T-02 · 02-需求分析 裁决（主编：QWEN qwen3.8:27b） | N | Y | N |
| `comparisons/T-03-03arch/verdict.md` | ### T-03「领域架构（机制级）」双跑裁决 | N | Y | N |
| `comparisons/T-04-04plan/verdict.md` | ### T-04「方案备选与成本表」双跑裁决 | N | N | N |
| `docs/ipd/TR1/verdict-T02.md` | # T-02 · 02-需求分析 裁决（主编：QWEN qwen3.8:27b） | N | Y | N |
| `docs/ipd/TR1/verdict-T03.md` | ### T-03「领域架构（机制级）」双跑裁决 | N | Y | N |
| `docs/ipd/TR1/verdict-T04.md` | ### T-04「方案备选与成本表」裁决（总裁已 GO） | N | N | Y |
| `docs/ipd/TR2/VERDICT-TR2.md` | # COG TR2 交付判定表（16 条 R-COG 逐条判定 · 陈小九 · 2026-10-03） | N | N | Y |
| `tools/cog-tr2/VERDICT-TR2.md` | （同上，与 docs 副本同首行） | N | N | Y |
| `tools/cog-tr2/spike/VERDICT-A1.md` | # K9 A1 spike 判定书（认知层 COG · TR2 首步） | N | N | N |
| `tools/cog-tr3/VERDICT-TR3.md` | # COG TR3 换型判定（nomic → bge-m3 · 陈小九 · 2026-10-03 定稿 20:0x） | N | N | N |

**复算判定：** 11/11 **未**写显式「读者」；仅 4/11 全文含「待签/Go」类动作词且**不在首行**；3/11 含可执行复算片段但**未以「复算命令」字段集中呈现**。  
**HTML 镜像：** `reviews-site/verdict-T02.html`、`verdict-T03.html`、`verdict-T04.html`、`verdict-TR2.html`（Pandoc 默认样式，`<title>` 与 md 首行不一致处存在，如 T-02 页 title 为「T-02 裁决书 v1+v2」）。

---

## 2. 复算：评审页 `todo.html` / `summary.html` 表头与列

### 2.1 复算命令

```bash
# 静态 HTML 表头
python3 << 'PY'
import re
from pathlib import Path
for name in ["todo.html", "summary.html"]:
    html = (Path("/home/cx/dptest/reviews-site") / name).read_text(encoding="utf-8")
    print("===", name, "===")
    for m in re.finditer(r"<thead>\\s*<tr>(.*?)</tr>\\s*</thead>", html, re.S):
        cells = [re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<th[^>]*>(.*?)</th>", m.group(1), re.S)]
        print(" thead:", cells)
    for m in re.finditer(r"<tr><th>(.*?)</th></tr>", html):
        print(" row-th:", re.findall(r"<th>(.*?)</th>", m.group(0)))
PY

# summary 动态 JSON 列（API）
curl -s --noproxy '*' http://127.0.0.1:8300/api/summary | python3 -c "
import sys,json
d=json.load(sys.stdin)
print('docs[] keys:', list(d['docs'][0].keys()) if d.get('docs') else [])
print('chapters[] keys:', list(d['chapters'][0].keys()) if d.get('chapters') else [])
"

# todo 待办项字段（API，非表格）
curl -s --noproxy '*' http://127.0.0.1:8300/api/president-todo | python3 -c "
import sys,json
d=json.load(sys.stdin)
print('president_count', d.get('president_count'), 'other_count', d.get('other_count'))
if d.get('president_items'):
    print('president_items[0] keys:', list(d['president_items'][0].keys()))
"
```

**注：** 若 shell 走 HTTP 代理，`/api/president-todo` 可能 500；复算时加 `curl --noproxy '*'`.

### 2.2 复算输出摘要

| 页面 | 结构 | 表头 / 字段 |
|------|------|-------------|
| **summary.html** | 表 1「评审总表」 | `篇目` · `批注` · `未闭环` · `严重度` · `状态` |
| **summary.html** | 表 2「IPD 章节索引」 | `章节` · `名称` · `交付件` · `批注` · `未闭环` · `状态` |
| **todo.html** | **无表格**；卡片来自 API | JSON 字段：`kind`, `id`, `title`, `status`, `severity`, `owner`, `doc_link`, `action`, `needs_president`, … |
| **API `/api/summary`** | `docs[]` 额外键（未上表） | `signed`, `version`（总裁关切的「是否已签」**未在表头露出**） |

### 2.3 对总裁「无直接决策意义」的列/字段（拟 DOC 口径，待总裁确认）

| 位置 | 列/字段 | 为何对总裁无意义（或弱意义） | 建议（草案，未实施） |
|------|---------|------------------------------|----------------------|
| summary 表 1 | **批注**（总数） | 总裁更关心 **未闭环** 与 **待签**；总数=已闭环+未闭环，易噪声 | 改为「未闭环 / 批注」或隐藏总数 |
| summary 表 2 | **章节**（C0/C1…） | IPD 内部章节编码，非决策语句 | 折叠为「阶段名」或链到 IPD 导读 |
| summary 表 2 | **交付件** | 文件名列表，/engineering 索引 | 改为「总裁动作摘要」列（链到 todo） |
| summary 表 1/2 | **严重度**（聚合串） | 多严重度拼接，**不指向单条批注** | 仅显示「最高严重度未闭环」 |
| summary API 未展示 | `signed`, `version` | 总裁需知是否可 release | 表头增「签批」列 |
| todo 卡片 | **owner**（对 `other_items`） | QA/VP 闭环项，总裁仅监督 | 分区已做，但卡片样式仍「表单感弱、工程字段裸奔」→ 呼应 #29 |

---

## 3. 命名规范草案（DOC 拟稿，待总裁确认）

### 3.1 文档标题格式

**格式：** `「对象 + 门径 + 决策 + 读者动作」`

| 段 | 含义 | 示例 |
|----|------|------|
| 对象 | 交付物/范围 | `COG 认知层`、`SmartAG TR1 准入包`、`02-需求分析` |
| 门径 | IPD 阶段 | `TR1`、`TR2`、`CDCP` |
| 决策 | 文档类型 | `双跑裁决`、`交付判定`、`换型判定`、`评审包` |
| 读者动作 | 动词短语 | `请总裁签 GO/NO-GO`、`请 VP 确认口径`、`请作者闭环批注` |

**反例（现网）：** `T-02 · 02-需求分析 裁决（主编：QWEN …）` → 对象/门径不清、动作缺失、主编/模型对总裁无决策信息。

**正例（拟）：**  
`02-需求分析 · TR1 · 双跑裁决 · 请总裁确认 canonical 主干（或批注 #n）`

### 3.2 VERDICT / 裁决 md **首行以下必须紧跟**三行块（模板）

```markdown
# <按 3.1 写的标题>

> **读者**：总裁 / VP / QA（择一或组合）  
> **需要你做什么**：<一句动词：签批 / 答复批注 / 仅备查 / 复跑门禁>  
> **复算命令**：`<一条可复制命令，exit 0 即 PASS 或输出路径>`
```

**纪律：** 双跑「主编」信息移到 §元数据，不占标题。§15：verdict 字段留空处**不得**由 AG 填「Go」。

### 3.3 评审 HTML 页眉（TR2 包、smartag-TR1 等）

在 `<h1>` 下增加与上同构的三行（或 panel），并链到 [`todo.html`](../../reviews-site/todo.html) 对应 `action`。

---

## 4. 复算：`smartag-TR1.html` 可读性

### 4.1 复算命令

```bash
python3 << 'PY'
import re
from pathlib import Path
html = Path("/home/cx/dptest/reviews-site/smartag-TR1.html").read_text(encoding="utf-8")
body = re.sub(r"<script[\\s\\S]*?</script>", "", html, flags=re.I)
body = re.sub(r"<style[\\s\\S]*?</style>", "", body, flags=re.I)
print("h2/h3 节标题数:", len(re.findall(r"<h[23][\\s>]", body)))
print("<p> 段落数:", len(re.findall(r"<p[\\s>]", body, re.I)))
print("panel 块数:", len(re.findall(r'class=\"panel\"', body)))
print("table 数:", len(re.findall(r"<table", body, re.I)))
print("含「读者动作」专用行:", bool(re.search(r"读者动作", body)))
for ln in body.splitlines():
    if re.search(r"读者|需要你|待裁决队列", ln):
        print(" -", re.sub(r"<[^>]+>", "", ln).strip()[:120])
PY
```

### 4.2 复算输出（2026-10-09）

| 指标 | 值 |
|------|-----|
| h2/h3 节标题 | **10** |
| `<p>` 段落 | **0** |
| panel | **5** |
| table | **8** |
| 「读者动作」专用行 | **无** |
| 近似「待裁决/总裁」行 | **4**（分散在表格 cell 与「待裁决队列」h3，**非标准三行块**） |

**对 #42 的拟答复要点：** 该页类型应明示为 **「QA/INF 门禁看板 + 总裁裁决队列入口」**；总裁首屏应只见：待裁决表、`TR1-总裁裁决请求.md` 链接、未闭环高严重度批注数，**不应**先看到 8 张全量脚本表。

---

## 5. 分批注拟答复草稿（待总裁确认后，由作者/ DOC 落真源）

### #26 · TR2-IPD-review-package

- **这是啥：** COG **TR2 认知层**向 IPD 报的**评审包**（五关目标 + 16 条 R-COG 摘要 + 黄金集/TR3 决策背景），**不是** AG 私有日志；但现稿**按 ENG 验收写**，缺总裁决策句。  
- **给谁看：** 主读者 **总裁 + VP**（签 TR2/release）；副读者 QA/ENG（复算证据）。  
- **要你干啥：** 在批注闭环后于 CCB/verdict 流 **GO / NO-GO / 条件 Go**（不在本文内自填）。  
- **拟改：** 标题改为 `COG 认知层 · TR2 · 评审包 · 请总裁批 TR2 发布门`；文首加 §3.2 三行块 + 链到 `VERDICT-TR2.md` / `todo.html`。

### #29 · 01-OR-list-merged 表单土

- **复算：** 页为 Pandoc 宽表，未挂 [`review-ui.css`](../../reviews-site/review-ui.css)（全站评审 UI 仅部分页引用，**本页未引用**）。  
- **拟改（草案）：** 总览表保留 5 列；「九项字段」表增 **「验收一句话（总裁可读）」** 列，或拆为「总裁摘要 / 工程明细」两 Tab（需 UI 工，未做）。  

### #42 · smartag-TR1

- 见 §4；拟在页顶加 **页面类型** + **读者动作** + 折叠「门禁/脚本明细」。

### #43 · VERDICT 系列

- 见 §1–§3；**以 `verdict-T02` 为样例**重命名首行（批注 anchor 为 `verdict-T02` / 页 `verdict-T02.html`）。  
- 总裁**无需**细读 H1–H7 对照表；historical 双跑结论已落 canonical 需求稿时，动作仅为 **备查或确认无新批注** —— 需在首行写清，避免误以为要重审 H 表。

---

## 6. 缺口类型汇总

| 类型 | 说明 |
|------|------|
| **A. 读者/动作未前置** | VERDICT 11/11、TR2 包、smartag-TR1 均缺标准三行块 |
| **B. 标题门径/动作缺失** | 「T-0x」「VERDICT-*」工程命名，未映射 IPD 对象 |
| **C. 呈现层不统一** | Pandoc 默认表 vs review-ui；#29 |
| **D. 页面类型未标注** | smartag-TR1 仪表盘被误读为「综述文档」 |
| **E. 总裁字段未上表** | summary 未展示 `signed` / 无「需要你做什么」列 |
| **F. 双份真源** | `docs/ipd/TR2/VERDICT-TR2.md` 与 `tools/cog-tr2/VERDICT-TR2.md` 同首行（易混淆读者） |

---

## 7. 未解风险（本 WO 不闭环）

1. **规范采纳范围未裁：** 仅 md 模板 vs 含 HTML/评审台改造 —— 未总裁签字前，#29/#42 UI 改动可能与其他 WO 冲突。  
2. **historical 裁决改标题** 是否触发「重新评审」感知 —— 需总裁口径（建议：标题改，**不 retro 改结论**，结论段加「历史双跑，现 canonical=…」）。  
3. **API 代理坑：** 复算 `president-todo` 必须 `--noproxy '*'`，否则 tinyproxy 500，总裁侧若走代理会误判「待办空」。  
4. **§15：** 本稿**不包含**对 #26/#43 的最终答复正文，也不写入 `verdicts.log` 或 CCB 签字。

---

## 8. 复算命令速查（单块复制）

```bash
# VERDICT 清单 + 读者/动作/复算标记 → 见 §1.1
# summary 表头 + API 键 → 见 §2.1
# smartag-TR1 段落/读者动作 → 见 §4.1
# 批注真源
rg '"seq": (26|29|42|43)' /home/cx/dptest/reviews-site/data/annotations.jsonl
```

---

*拟答复草稿结束 · 待总裁确认闭环后，由 DOC/作者修订真源并在此 WO 记录 closure 证据（closes.jsonl + 总裁答复文本）。*
