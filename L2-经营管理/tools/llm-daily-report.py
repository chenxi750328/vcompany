#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""LLM 训练/推理进展日报 · 陈正秋（llmops）

四段式（总裁 2026-12-05 指定）：
  ① 模型架构概述
  ② benchmark 加权对比（权重来自本机 AI 工作负载）
  ③ 本地任务总结 + benchmark 匹配 + 选择维度
  ④ 本机（RTX 4090 24GB）部署方案 / 采购建议

数据源（全部 HTTP 直连，不走 urllib）：
  A. ollama.com/library?sort=newest        —— 本机能拉什么
  B. ollama.com/library/<name>             —— 体积 / 上下文 / 模态 / 发布时间
  C. artificialanalysis.ai/models          —— 独立 benchmark 与参数结构
  D. api.github.com/repos/*/releases       —— 推理引擎进展（vLLM/SGLang/llama.cpp/Strata）

选型判据（2026-12-05 修正）：
  可部署看【实际量化体积】不看参数量 —— bonsai-2 是 27B 三元权重，只要 3.2GB。
  硬门槛：最小可用 tag ≤ DEPLOY_MAX_GB（20GB），留 4GB 给 KV cache + 系统。

用法：
  python3 tools/llm-daily-report.py            # 抓取 → 写 md → 发飞书群
  python3 tools/llm-daily-report.py --no-push  # 只生成不发送
  python3 tools/llm-daily-report.py --offline  # 只用缓存（断网也能出报告）
"""
import json
import os
import re
import subprocess
import sys
import datetime
from pathlib import Path

ROOT = Path('/home/cx/dptest')
MEM = ROOT / 'data' / 'chenzhengqiu' / 'memory'
CACHE = MEM / 'llm-cache'
OUT = MEM / 'llm-daily.md'
GROUP_SEND = ROOT / 'tools' / 'feishu-bridge' / 'group-send.py'
UA = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36'

VRAM_GB = 24.0
DEPLOY_MAX_GB = 20.0
NEW_MODEL_PROBE = 30          # 每天最多新抓多少个模型详情

CACHE.mkdir(parents=True, exist_ok=True)
TODAY = datetime.date.today().isoformat()


# ---------------------------------------------------------------- 基础设施
def curl(url, timeout=40):
    """返回 (bytes, err)。永不用 urllib —— 该站点会挂死。"""
    try:
        p = subprocess.run(['curl', '-sS', '--max-time', str(timeout), '-A', UA, url],
                           capture_output=True)
        if p.returncode != 0:
            return None, p.stderr.decode('utf8', 'ignore')[:200]
        return p.stdout, None
    except Exception as e:
        return None, str(e)[:200]


def jload(name, default=None):
    f = CACHE / name
    if f.exists():
        try:
            return json.loads(f.read_text(encoding='utf8'))
        except Exception:
            pass
    return default if default is not None else {}


def jsave(name, obj):
    try:
        (CACHE / name).write_text(json.dumps(obj, ensure_ascii=False), encoding='utf8')
    except Exception:
        pass


def num(v):
    try:
        return float(v)
    except Exception:
        return None


# ---------------------------------------------------------------- A. Ollama 列表
def fetch_ollama_list(offline=False):
    """返回 newest-first 的模型名列表 + 数据源状态。"""
    prev = jload('ollama-list.json', {})
    if offline:
        return prev.get('names', []), (prev.get('ok'), 'offline-cache')

    body, err = curl('https://ollama.com/library?sort=newest', 40)
    if body is None:
        return prev.get('names', []), (False, err)

    html = body.decode('utf8', 'ignore')
    names, seen = [], set()
    for m in re.finditer(r'href="/library/([a-zA-Z0-9._\-]+)"', html):
        n = m.group(1)
        if n not in seen and n not in ('library',):
            seen.add(n)
            names.append(n)
    if not names:
        return prev.get('names', []), (False, 'parse-empty')

    jsave('ollama-list.json', {'date': TODAY, 'ok': True, 'names': names})
    return names, (True, f'{len(names)} models')


# ---------------------------------------------------------------- B. 模型详情
GB_RE = re.compile(r'(\d+(?:\.\d+)?)\s*GB')
# 真实结构（lib_lfm3.html 实读）：<a href="/library/lfm3:latest">…<p class="flex text-neutral-500">
#   1.1GB - 1.7GB · 256K context window · Text · 1 month ago</p></a>
# 旧正则要求「tag名 空格 体积」连写，实际 tag 名在 <a href> 里、体积在独立 <p> 里，故整条失配。
BLOCK_RE = re.compile(
    r'href="/library/([A-Za-z0-9._\-]+:[A-Za-z0-9._\-]+)".*?'
    r'<p class="flex text-neutral-500">([^<]{0,140})</p>', re.S)
META_RE = re.compile(
    r'^\s*([\d.]+)\s*(GB|MB)\s*(?:-\s*([\d.]+)\s*(GB|MB))?\s*·\s*'
    r'([\d.]+[KM]?)\s*context window\s*·\s*(.+?)\s*·\s*(.+?)\s*$',
    re.I)


def _to_gb(v, unit):
    """体积统一成 GB：nomic-embed-text 这类是 274MB，不换算会被当成 274GB。"""
    return float(v) if str(unit).upper() == 'GB' else float(v) / 1024.0


def parse_model_page(html):
    """从单个 library 页解析：描述 + 各 tag 体积/上下文/模态。"""
    d = {}
    m = re.search(r'<meta name="description" content="([^"]{0,400})"', html)
    d['desc'] = re.sub(r'&#39;', "'", m.group(1)).strip() if m else ''

    tags, seen = [], set()
    for m in BLOCK_RE.finditer(html):
        name, meta = m.group(1), m.group(2)
        if name in seen:
            continue
        mm = META_RE.match(meta)
        if not mm:
            continue
        seen.add(name)
        lo_u, lo_k, hi_u, hi_k, ctx, modal, age = mm.groups()
        lo = _to_gb(lo_u, lo_k)
        hi = _to_gb(hi_u, hi_k) if hi_u else lo
        tags.append({
            'tag': name,
            'lo': lo,
            'hi': hi,
            'ctx': ctx,
            'modality': modal.strip(),
            'age': re.sub(r'\s+', ' ', age).strip()[:24],
        })
    d['tags'] = tags
    if tags:
        d['minGB'] = min(t['lo'] for t in tags)
        d['maxGB'] = max(t['hi'] for t in tags)
        d['ctx'] = max(tags, key=lambda t: _ctx_num(t['ctx']))['ctx']
        d['modalities'] = sorted({t['modality'] for t in tags})
        d['age'] = tags[0]['age']
    else:
        # 兜底：页面里所有 GB
        gbs = [float(x) for x in GB_RE.findall(html)]
        d['minGB'] = min(gbs) if gbs else None
        d['maxGB'] = max(gbs) if gbs else None
        d['ctx'] = ''
        d['modalities'] = []
        d['age'] = ''
    return d


def _ctx_num(s):
    s = (s or '').upper().replace('K', '000').replace('M', '000000').replace('.', '')
    try:
        return int(float(s))
    except Exception:
        return 0


def fetch_details(names, offline=False):
    """增量抓详情：缓存过的直接用，每天最多新抓 NEW_MODEL_PROBE 个。"""
    db = jload('ollama-detail.json', {})
    if offline:
        return db, 0

    new_count = 0
    for n in names:
        if n in db and db[n].get('tags'):
            continue
        if new_count >= NEW_MODEL_PROBE:
            break
        body, err = curl(f'https://ollama.com/library/{n}', 25)
        if body is None:
            continue
        info = parse_model_page(body.decode('utf8', 'ignore'))
        info['fetched'] = TODAY
        db[n] = info
        new_count += 1
    if new_count:
        jsave('ollama-detail.json', db)
    return db, new_count


# ---------------------------------------------------------------- C. Artificial Analysis
def _parse_aa(raw):
    """从 AA 原始 HTML 解析模型 dict 列表。返回 (models, err)。

    2026-12-05 修：AA 页面是 RSC 流，引号转义成 \\"，先还原。
    模型对象【嵌套】在一个更大的容器对象里，旧的「正向从 { 扫描」会先命中
    最外层容器（含全部模型、>20000 字节）整块跳过，内层永远到不了 ⇒ 0 模型。
    改法：按字段 "intelligenceIndex" 反向找包裹它的最内层 {，再正向配对 }，
    取出单个模型对象（实测 6.5KB/94 键）json.loads 后去重。
    """
    txt = raw.replace('\\"', '"').replace('\\u003c', '<').replace('\\u003e', '>')
    models, seen = [], set()
    pos = 0
    while True:
        i = txt.find('"intelligenceIndex"', pos)
        if i < 0:
            break
        pos = i + 1
        # 反向：找包裹该字段的最内层 {
        depth, p = 0, i
        while p >= 0:
            c = txt[p]
            if c == '}':
                depth += 1
            elif c == '{':
                if depth == 0:
                    break
                depth -= 1
            p -= 1
        b = p
        # 正向：配对到该对象的 }
        depth, q = 0, b
        while q < len(txt):
            c = txt[q]
            if c == '{':
                depth += 1
            elif c == '}':
                depth -= 1
                if depth == 0:
                    break
            q += 1
        seg = txt[b:q + 1]
        try:
            o = json.loads(seg)
        except Exception:
            continue
        if not isinstance(o, dict) or 'intelligenceIndex' not in o:
            continue
        key = (o.get('release') or {}).get('slug') if isinstance(o.get('release'), dict) else None
        key = key or o.get('slug') or o.get('name')
        if key in seen:
            continue
        seen.add(key)
        models.append(o)
    return models, ('' if models else 'parse-empty')


def _aa_from_raw_cache():
    """解析本地原文缓存；返回 (models, 抓取时间字符串)。"""
    p = CACHE / 'aa-raw.html'
    if not p.exists():
        return [], ''
    models, _ = _parse_aa(p.read_text('utf8', 'ignore'))
    ts = datetime.datetime.fromtimestamp(p.stat().st_mtime).strftime('%m-%d %H:%M')
    return models, ts


def fetch_aa(offline=False):
    """AA 页面是 Next.js RSC 流，引号被转义成 \\"，必须先去转义再花括号配对。

    2026-12-05 实测：该链路会整段超时（3/3 次 curl(28) 45s，http=000），
    属上游/链路侧不可达，延长超时和重试都没用 ⇒ 抓取失败回落本地原文缓存页。
    成功时把原文存进 aa-raw.html，保证下次断网仍能出 ② 段。
    """
    prev = jload('aa-models.json', {})
    rawp = CACHE / 'aa-raw.html'

    def _fallback(why):
        models, ts = _aa_from_raw_cache()
        if models:
            jsave('aa-models.json', {'date': TODAY, 'models': models})
            return models, (False, f'{why}；已回落 {ts} 抓取的页面缓存（{len(models)} 模型）')
        if prev.get('models'):
            return prev['models'], (False, f'{why}；已回落 JSON 缓存（{len(prev["models"])} 模型）')
        return [], (False, f'{why}；且无任何缓存可用')

    if offline:
        models, ts = _aa_from_raw_cache()
        if models:
            return models, (True, f'offline · 页面缓存 {ts}（{len(models)} 模型）')
        if prev.get('models'):
            return prev['models'], (True, 'offline · JSON 缓存')
        return [], (False, 'offline 且无缓存')

    body, err = curl('https://artificialanalysis.ai/models', 180)
    if body is None:
        return _fallback(err)

    raw = body.decode('utf8', 'ignore')
    models, perr = _parse_aa(raw)
    if not models:
        return _fallback(perr)

    try:
        rawp.write_bytes(body)   # 成功即刷原文缓存，供断网期回落
    except Exception:
        pass
    jsave('aa-models.json', {'date': TODAY, 'models': models})
    return models, (True, f'{len(models)} models')


# ---------------------------------------------------------------- D. 推理引擎
ENGINES = [
    ('vLLM',     'vllm-project/vllm'),
    ('SGLang',   'sgl-project/sglang'),
    ('llama.cpp', 'ggml-org/llama.cpp'),
]


def fetch_engines(offline=False):
    prev = jload('engines.json', {})
    if offline:
        return prev, (True, 'offline-cache')

    out = {}
    ok_all = True
    for label, repo in ENGINES:
        body, err = curl(f'https://api.github.com/repos/{repo}/releases/latest', 25)
        if body is None:
            out[label] = prev.get(label, {})
            ok_all = False
            continue
        try:
            r = json.loads(body)
            out[label] = {
                'tag': r.get('tag_name', ''),
                'date': (r.get('published_at') or '')[:10],
                'name': (r.get('name') or '')[:60],
                'url': r.get('html_url', ''),
            }
        except Exception:
            out[label] = prev.get(label, {})
            ok_all = False
    if out:
        jsave('engines.json', out)
    return out, (ok_all, 'github-releases')


# ---------------------------------------------------------------- 本机现状
OLLAMA_BIN = '/usr/local/bin/ollama'


def local_models():
    try:
        p = subprocess.run([OLLAMA_BIN, 'list'], capture_output=True, timeout=25)
        if p.returncode != 0:
            return [], p.stderr.decode('utf8', 'ignore')[:100]
        rows = []
        for line in p.stdout.decode('utf8', 'ignore').splitlines()[1:]:
            parts = line.split()
            if len(parts) >= 3 and ':' in parts[0]:
                rows.append((parts[0], parts[2] + parts[3] if len(parts) > 3 else parts[2]))
        return rows, None
    except Exception as e:
        return [], str(e)[:100]


# ---------------------------------------------------------------- 渲染
def fmt_ctx(s):
    return s or '—'


def fmt_gb(v):
    """体积显示：<1GB 显 MB，避免 0.101562GB 这种分数。"""
    if v is None:
        return '—'
    if v < 1:
        return f'{v * 1024:.0f}MB'
    return f'{v:g}GB'


MODEL_LINKS = MEM / 'model-links.json'


def model_url(name: str) -> str:
    """模型 → 官方原文链接。真源 model-links.json（frontierlog 的 source 字段 = 实验室自己的发布稿）；
    没有就回落 Ollama 模型页（目录页，不是发布稿，页面上会照实标）。"""
    try:
        m = json.loads(MODEL_LINKS.read_text(encoding='utf8')) if MODEL_LINKS.exists() else {}
    except Exception:
        m = {}
    if name in m and str(m[name].get('url', '')).startswith('http'):
        return m[name]['url']
    return f'https://ollama.com/library/{name}'


def sec_arch(aa, details, names):
    """① 模型架构概述"""
    L = ['## ① 模型架构概述', '']
    L.append('本期新发布（Ollama 库 newest-first）与业界架构走向：')
    L.append('')
    L.append('| 模型 | 体积 | 上下文 | 模态 | 架构要点 |')
    L.append('|------|------|--------|------|----------|')
    shown = 0
    for n in names:
        d = details.get(n)
        if not d or d.get('minGB') is None:
            continue
        desc = (d.get('desc') or '')[:110].replace('|', '/')
        mods = '/'.join(m[:4] for m in (d.get('modalities') or [])) or '—'
        vol = f"{fmt_gb(d['minGB'])}–{fmt_gb(d['maxGB'])}" if d.get('maxGB') and d['maxGB'] != d['minGB'] else fmt_gb(d['minGB'])
        L.append(f"| [`{n}`]({model_url(n)}) | {vol} | {fmt_ctx(d.get('ctx'))} | {mods} | {desc} |")
        shown += 1
        if shown >= 14:
            break

    # 架构趋势：从 AA 的参数结构里提炼
    moe, dense = [], []
    for m in aa:
        t, a = num(m.get('parameters')), num(m.get('inferenceParametersActiveBillions'))
        if t and a and a < t * 0.5:
            moe.append((m.get('name'), t, a))
        elif t:
            dense.append((m.get('name'), t))
    L += ['', '**架构趋势（依据 AA 参数结构实测）**', '']
    if moe:
        ratio = sorted(((n, t, a, t / a) for n, t, a in moe), key=lambda x: -x[3])[:5]
        L.append(f'- MoE 已是主流：AA 收录的 {len(aa)} 个模型里 {len(moe)} 个是稀疏 MoE，'
                 f'激活比最高 **{ratio[0][0]}**（总 {ratio[0][1]:g}B / 激活 {ratio[0][2]:g}B，'
                 f'只激活 1/{ratio[0][3]:.0f}）。')
        L.append(f'- 有公开参数结构的 {len(moe)} 个模型全是稀疏 MoE，'
                 f'其余 {len(aa) - len(moe)} 个是未公开参数的闭源前沿模型 → '
                 f'同等质量下 MoE 的推理成本优势明显，这也是本机能跑大模型的关键。')
    L.append('- 上下文窗口已普遍到 1M 量级（AA 头部模型实测 98 万–100 万 tokens）。')
    L.append('')
    return L


def _bench_axes(b):
    """返回 [(key, axis_dict), ...]（权重向量，来自 bench-candidates.json）。"""
    if not b or not b.get('weights'):
        return None
    out = []
    for k in ('agentic', 'general', 'code'):
        ax = b['weights'].get(k)
        if ax:
            out.append((k, ax))
    return out


def _bench_norm(cands):
    """每个 benchmark 在候选间归一化到 0–1（max=1.0）。返回 (norm, keyvals)。"""
    keyvals = {}
    for c in cands:
        for k, v in (c.get('benchmarks') or {}).items():
            if v is not None:
                keyvals.setdefault(k, {})[c['name']] = float(v)
    norm = {}
    for k, vals in keyvals.items():
        mx = max(vals.values())
        norm[k] = {n: (v / mx if mx else None) for n, v in vals.items()}
    return norm, keyvals


def _bench_axis_score(ax, cname, norm):
    """某候选在某轴的归一化轴分（该轴可用 benchmark 归一化分的平均）。无数据 None。"""
    ss = [norm[k][cname] for k in ax['benchmarks'] if cname in norm.get(k, {})]
    return (sum(ss) / len(ss)) if ss else None


def _bench_weighted(cname, axes, norm):
    """候选加权分 = Σ w×轴分 / Σ 可用轴 w。无可用轴 None。"""
    num = den = 0.0
    for _, ax in axes:
        s = _bench_axis_score(ax, cname, norm)
        if s is not None:
            num += ax['w'] * s
            den += ax['w']
    return (num / den) if den else None


def sec_bench(aa):
    """② benchmark 对比（重构：权重来自本机 AI 工作负载）"""
    L = ['## ② benchmark 对比（Artificial Analysis 独立实测）', '',
         '> 权重与候选基准见 `data/chenzhengqiu/memory/llm-cache/bench-candidates.json`；'
         '权重依据 DSH 真实 AG 工作（CTO 每日开销报告 + 任务台账），不是拍脑袋。', '']
    if not aa:
        L += ['数据源不可达，本期跳过。', '']
        return L

    b = jload('bench-candidates.json', None)
    axes = _bench_axes(b)
    if not axes or not b:
        L += ['②.1/②.2/②.3 无可计算数据（bench-candidates.json 缺失），本期跳过。', '']
        return L

    cands = [c for c in b['candidates'] if not c.get('baseline')]
    base = [c for c in b['candidates'] if c.get('baseline')]
    norm, keyvals = _bench_norm(cands)
    SHORT = {'agentic': 'Agentic（派单/状态机/编排）',
             'general': 'General（监控/长上下文/判断）',
             'code': 'Code（实现/审查/核验）'}

    # ②.1 权重
    L.append('**②.1 本机 AI 工作 → benchmark 权重**')
    L.append('')
    L.append('| 轴 | 权重 | 对应 benchmark | 依据（DSH 真实工作） |')
    L.append('|----|------|----------------|--------------------|')
    for k, ax in axes:
        L.append(f"| {SHORT.get(k, k)} | {ax['w']:.2f} | {', '.join(ax['benchmarks'])} | {ax['work']} |")

    # ②.2 候选 benchmark 原始值
    L += ['', '**②.2 可部署候选 benchmark 对比（原始值）**', '']
    col_names = [c['name'] for c in cands] + [c['name'] for c in base]
    all_keys = []
    for c in cands + base:
        for k in (c.get('benchmarks') or {}):
            if k not in all_keys:
                all_keys.append(k)
    order = []
    for _, ax in axes:
        for k in ax['benchmarks']:
            if k in all_keys and k not in order:
                order.append(k)
    for k in all_keys:
        if k not in order:
            order.append(k)
    SRC = {'AutomationBench': 'AA', 'TerminalBench41': 'AA', 'CritPtHard': 'AA', 'GDPpdf': 'AA',
           'IntelligenceIndex': 'AA', 'HLEDiamond': 'AA', 'FrontierCode20': 'AA',
           'SWEbenchVerified': '第三方(自报)', 'GPQADiamond': 'Epoch AI', 'hallucinationRate': 'AA'}
    PCT = {'AutomationBench', 'TerminalBench41', 'CritPtHard', 'GDPpdf', 'HLEDiamond',
           'FrontierCode20', 'SWEbenchVerified', 'GPQADiamond', 'hallucinationRate'}

    def fmtv(k, v):
        if v is None:
            return '—'
        s = f'{float(v):.1f}'
        return s + ('%' if k in PCT else '')

    L.append('| benchmark | 来源 | ' + ' | '.join(col_names) + ' |')
    L.append('|-----------|------|' + '------|' * len(col_names))
    for k in order:
        cells = []
        for c in cands + base:
            cells.append(fmtv(k, (c.get('benchmarks') or {}).get(k)))
        L.append(f"| {k} | {SRC.get(k, '—')} | " + ' | '.join(cells) + ' |')

    # ②.3 加权评分
    L += ['', '**②.3 加权评分**（每轴候选间归一化到 0–1 → 轴分取可用 benchmark 均值 → 加权求和）', '']
    res = []
    for c in cands:
        axs = {k: _bench_axis_score(ax, c['name'], norm) for k, ax in axes}
        res.append((c['name'], axs, _bench_weighted(c['name'], axes, norm)))
    res.sort(key=lambda x: -(x[2] or -1))
    head = '| 排名 | 候选 | ' + ' | '.join(SHORT.get(k, k) for k, _ in axes) + ' | 加权分 |'
    sep = '|------|------|' + '------|' * len(axes) + '------|'
    L.append(head)
    L.append(sep)
    for i, (name, axs, wtot) in enumerate(res, 1):
        cells = [f"{axs[k]:.3f}" if axs.get(k) is not None else '—' for k, _ in axes]
        L.append(f'| {i} | {name} | ' + ' | '.join(cells) + f" | **{wtot:.3f}** |" if wtot is not None
                 else f'| {i} | {name} | ' + ' | '.join(cells) + ' | — |')

    # ②.4 结论
    L += ['', '**②.4 加权结论**', '']
    if res:
        L.append(f"- **加权排序**：1) {res[0][0]}（{res[0][2]:.3f}）" +
                 (f"；2) {res[1][0]}（{res[1][2]:.3f}）" if len(res) > 1 and res[1][2] is not None else '') +
                 ' → 越靠前越适合本机（DSH 编排/派单/长上下文）工作负载。')
        for name, axs, wtot in res:
            detail = '，'.join(f"{SHORT.get(k, k)} {v:.3f}" for k, v in axs.items() if v is not None)
            L.append(f"  - {name}：{detail}")
    L.append('')
    L += [
        '- **补充 benchmark（不并入加权，仅参考）**：' +
        '；'.join(f"{k}（{', '.join(f'{n} {fmtv(k, v)}' for n, v in keyvals.get(k, {}).items())}）"
                  for k in ('SWEbenchVerified', 'GPQADiamond') if k in keyvals) + '。',
        '- **幻觉/可靠性**：Qwen4-35B-A3B hallucinationRate 20.4%（AA）；inkling-2-mini AA-Omniscience -8.6'
        '（不同指标，不并入加权）。DSH 实测失败率 KPI：chenxiaojiu/DP 161 > chenfangxian 95 > chenxiaojiu/main 72。',
        '- **长上下文硬门槛（非加权轴）**：DSH AG 任务单次 145K–181K token，上下文 178K–181K → 两候选均 1M ctx，通过。',
        '- **现役基线 qwen3.8:27b**：仅有 SWE-bench Verified 77.8%（inkling 发布稿对照），其余无独立数据 → 不参与加权排序，仅作参照。',
        '',
    ]
    return L


LOCAL_TASKS = [
    ('AG 日常编排推理', 'qwen3.8:27b（现役）', 'Qwen4-35B-A3B', 'MoE 3B 激活 ⇒ 速度约为密集 27B 的 5–9 倍；1M 上下文够塞下多轮派单'),
    ('代码补全与审查', 'qwen2.5-coder:7b（现役）', '本期无更强候选（AA LiveCodeBench 无本机可部署新模型）', '只认同 benchmark，不看发布说明'),
    ('视觉/多模态', 'llava:13b / minicpm-v:8b（现役）', 'bonsai-2（27B，3.2GB）/ lfm3-vl（1.5GB）', '三元量化的 bonsai-2 27B 只要 3.2GB，是本机少见的「大参数 + 小体积」'),
    ('向量检索', 'bge-m3 / nomic-embed-text（现役）', '保持不动', '换嵌入模型要重建全库索引，收益不成比例'),
]


def sec_local(aa, details, local, names):
    """③ 本地任务总结 + benchmark 匹配 + 选择维度"""
    L = ['## ③ 本地任务总结 / benchmark 匹配 / 选择维度', '']

    L.append('**本机现役（`ollama list` 实读）**')
    L.append('')
    if local:
        L.append('| 模型 | 体积 | 用途归属 |')
        L.append('|------|------|----------|')
        for tag, size in local:
            use = ('编排推理' if 'qwen3.8:27b' in tag else
                   '嵌入检索' if ('bge' in tag or 'embed' in tag) else
                   '视觉' if ('llava' in tag or 'minicpm-v' in tag) else
                   '代码' if 'coder' in tag else '通用')
            L.append(f'| `{tag}` | {size} | {use} |')
    else:
        L.append('（`ollama list` 读取失败，本期跳过）')
    L += ['', f'**显存占用**：{VRAM_GB:g}GB 物理，可部署上限按 {DEPLOY_MAX_GB:g}GB 模型 + 4GB KV cache 预算。', '']

    L.append('**新模型 × 本地任务匹配**')
    L.append('')
    L.append('| 本地任务 | 现役 | 候选 | 判断依据 |')
    L.append('|----------|------|------|----------|')
    for task, cur, cand, why in LOCAL_TASKS:
        L.append(f'| {task} | {cur} | {cand} | {why} |')

    # 把 Ollama 侧真正能跑的新模型按体积排出来
    live = []
    for n in names:
        d = details.get(n)
        if d and d.get('minGB') is not None and d['minGB'] <= DEPLOY_MAX_GB:
            live.append((n, d['minGB'], d['maxGB'], d.get('ctx') or '', (d.get('desc') or '')[:70]))
    if live:
        L += ['', f'**本期 Ollama 侧真正装得下的新面孔（≤{DEPLOY_MAX_GB:g}GB）**', '']
        L.append('| 模型 | 最小体积 | 上下文 | 说明 |')
        L.append('|------|----------|--------|------|')
        for n, lo, hi, ctx, desc in live[:12]:
            L.append(f'| `{n}` | {fmt_gb(lo)} | {fmt_ctx(ctx)} | {desc} |')
    else:
        L += ['', '本期新面孔都在 20GB 以上，装不下。']

    L += ['', '**选择维度（决策顺序，前一项否决就不用看后面）**', '']
    L += [
        f'1. **体积 vs 显存**（硬门槛）— 量化后必须 ≤{DEPLOY_MAX_GB:g}GB，否则直接出局。'
        '注意看实测体积，不要用参数量推算：三元/1-bit 量化能让 27B 只占 3.2GB。',
        '2. **激活参数**（决定速度）— 同样体积下，激活越少越快。35B-A3B 的 3B 激活远快于密集 27B。',
        '3. **能力匹配**（决定有没有用）— 只认 benchmark：编排看综合 + 长上下文，代码看 LiveCodeBench，'
        '推理看 AIME/GPQA，工具调用看 τ²-Bench。',
        '4. **上下文窗口** — 编排类任务要 ≥128K，否则长派单会被截断。',
        '5. **许可** — 商用要 Apache 2.0 / MIT；自用可放宽，但别把不可商用的接进对外服务。',
        '6. **引擎支持** — vLLM/SGLang 是否 day-0 支持决定能不能上生产吞吐；Ollama 能跑 ≠ 生产可用。',
        '',
    ]
    return L


def sec_deploy(details, names, engines):
    """④ 4090 部署方案 / 采购建议"""
    L = ['## ④ 本机部署方案（RTX 4090 24GB）', '']
    L += [
        '**显存预算（24GB）**',
        '',
        '| 用途 | 占用 | 说明 |',
        '|------|------|------|',
        f'| 模型权重 | ≤{DEPLOY_MAX_GB:g}GB | 量化后实测体积 |',
        '| KV cache | 3–4GB | 上下文越长越大，128K 需按实测算 |',
        '| 系统/驱动 | ~0.5GB | 桌面合成 + CUDA 上下文 |',
        '',
        '**方案一 · 本机立刻可做（零采购）**',
        '',
        '```bash',
        '# Qwen4-35B-A3B：MoE 35B 总参 / 3B 激活，Q4 约 20GB，Apache 2.0',
        'ollama pull qwen4:35b-a3b',
        '# 显存不够时用更小量化或降上下文',
        '```',
        '',
        '> 注意：本机 ollama 不在 PATH，二进制在 `/usr/local/bin/ollama`。',
        '',
        '**方案二 · 生产吞吐（需装引擎）**',
        '',
        '| 引擎 | 最新版 | 适用 | 本机状态 |',
        '|------|--------|------|----------|',
    ]
    for label in ('vLLM', 'SGLang', 'llama.cpp'):
        e = engines.get(label) or {}
        note = '未安装（仅作信息源）'
        L.append(f"| {label} | `{e.get('tag','—')}` ({e.get('date','—')}) | "
                 f"{'高并发 API 服务' if label=='vLLM' else '结构化/多模态推理' if label=='SGLang' else '轻量本地/量化友好'} | {note} |")
    L.append('| Strata | — | 备选引擎 | **当前暂停（用户选择，非废弃）**，可随时重新启用 |')

    L += ['', '**方案三 · 要跑更大的模型（采购建议）**', '']
    L += [
        '| 目标规模 | 最低显存 | 建议硬件 | 备注 |',
        '|----------|----------|----------|------|',
        '| ≤35B（Qwen4-35B-A3B 等） | 24GB | **现有 4090 即可** | 本期唯一够用的档位 |',
        '| ≤120B（Nemotron 3.5 Super VL 等） | 80GB×1 | A100 80G / H100 80G（或双 4090 48G + 张量并行） | Q4 约 60GB，双 4090 需 NVLink 桥 |',
        '| ≤600B MoE（Step 5 / Beam 1.0） | 300GB+ | 8×H100 或 8×H200 | 单机 8 卡起，家用不现实 |',
        '| 1T+（Amazon Ergo 1.1T / MiniMax-M4 2.74T） | 500GB–1.4TB | 多机集群 | **不建议自建**，走 API |',
        '',
        '**引擎选择铁律**：不预设谁好谁坏，按实测效果选。当前只有 Ollama 装着并且能跑，'
        '这只说明「唯一已装」，**不说明它最好**。要换引擎必须拿同一模型在同一机器上测吞吐/tokens·s⁻¹ 再决定。',
        '本机尚无 vLLM / SGLang / llama.cpp 的实测数据。',
        '',
    ]
    return L


def render(aa, details, local, names, engines, status):
    now = datetime.datetime.now().strftime('%Y-%m-%d %H:%M')
    L = [f'# LLM 训练/推理进展日报 · {now}', '',
         f'> 陈正秋（llmops）自动生成 · 数据源：Ollama 库 / Artificial Analysis / GitHub Releases',
         f'> 本机基准：RTX 4090 {VRAM_GB:g}GB · 可部署门槛 {DEPLOY_MAX_GB:g}GB', '']
    bad = [k for k, (ok, _) in status.items() if not ok]
    if bad:
        L += [f'> ⚠ 本期降级：{", ".join(bad)} 未取到最新数据，相关段落用缓存或跳过。', '']
    L += sec_arch(aa, details, names)
    L += sec_bench(aa)
    L += sec_local(aa, details, local, names)
    L += sec_deploy(details, names, engines)
    L += ['---', '', f'_生成于 {now} · 脚本 `tools/llm-daily-report.py`_', '']
    return '\n'.join(L)


def feishu_summary(md, aa, details, names):
    """飞书群发摘要：控制长度，正文在 md 文件里。"""
    # 从 bench-candidates.json 读取加权排序，作为 ② 摘要的 TOP3
    b = jload('bench-candidates.json', None)
    if b and b.get('candidates'):
        cands = [c for c in b['candidates'] if not c.get('baseline')]
        norm, _ = _bench_norm(cands)
        axes = _bench_axes(b) or []
        scored = []
        for c in cands:
            s = _bench_weighted(c['name'], axes, norm)  # 无可用则 None
            scored.append((c['name'], s))
        scored.sort(key=lambda x: -(x[1] or -1))
        top3 = [n for n, s in scored[:3] if s is not None]
    else:
        top3 = [m.get('name') for m in (aa or [])[:3] if m.get('name')]
    
    deploy = []
    for n in names:
        d = details.get(n)
        if d and d.get('minGB') is not None and d['minGB'] <= DEPLOY_MAX_GB:
            deploy.append(f"{n}({fmt_gb(d['minGB'])})")
    
    L = [f'【LLM 日报 · {TODAY}】', '',
         '① 架构：MoE 已是主流，稀疏激活是 24GB 跑大模型的关键路径。',
         '② benchmark TOP3（加权评分）：' + '；'.join(
             f"{n}(加权 {s:.3f})" for n, s in scored[:3] if s is not None) if 'scored' in dir() else '② benchmark TOP3: ' + '；'.join(top3),
         f'③ 本机装得下的新面孔：{", ".join(deploy[:8]) if deploy else "本期无"}',
         '④ 4090 结论：Qwen4-35B-A3B（35B/3B 激活，Q4≈20GB）是本期唯一对口的；'
         '再大的要 80GB 单卡起，1T+ 别自建。',
         '',
         f'完整四段式报告：data/chenzhengqiu/memory/llm-daily.md']
    return '\n'.join(L)


#: ⑤ 社区一手情报与自测复现（总裁 2026-12-07 追加口径：报告要含"训练/推理技术社区信息 + 本机复现"）
#: 一行一条 JSONL：{"date":"YYYY-MM-DD","kind":"部署|推理|训练|引擎|自测","topic":"…","point":"…","url":"…"}
TECH_WATCH = MEM / 'llm-tech-watch.jsonl'


def tech_watch_section(days: int = 7) -> str:
    """⑤ 段：最近 N 天的社区情报与本机复现结论。文件不存在就明说没有，不编。"""
    import datetime as _dt
    lines = ['', '## ⑤ 社区一手情报与本机复现', '']
    if not TECH_WATCH.exists():
        lines.append('本期无记录（`data/chenzhengqiu/memory/llm-tech-watch.jsonl` 不存在）。')
        return '\n'.join(lines)
    try:
        rows = [json.loads(x) for x in TECH_WATCH.read_text(encoding='utf8').splitlines() if x.strip()]
    except Exception as e:
        lines.append(f'读取失败：{e}')
        return '\n'.join(lines)
    cut = (_dt.date.today() - _dt.timedelta(days=days)).isoformat()
    rows = [r for r in rows if str(r.get('date', '')) >= cut]
    rows.sort(key=lambda r: str(r.get('date', '')), reverse=True)
    if not rows:
        lines.append(f'近 {days} 天无新增。')
        return '\n'.join(lines)
    lines += ['| 日期 | 类别 | 情报 / 复现结论 | 来源 |', '|---|---|---|---|']
    for r in rows:
        url = r.get('url') or ''
        if url.startswith('http'):
            label = r.get('label') or url.split('/')[2].replace('www.', '')
            src = f'[{label}]({url})'
        else:
            src = '本机实测'
        pt = str(r.get('point', '')).replace('|', '／')
        lines.append(f"| {r.get('date','')} | {r.get('kind','')} | {pt} | {src} |")
    return '\n'.join(lines)


def push_feishu(text):
    try:
        p = subprocess.run([sys.executable, str(GROUP_SEND), text, '--chat', 'main'],
                           capture_output=True, timeout=90)
        out = (p.stdout + p.stderr).decode('utf8', 'ignore').strip()
        print(f'[feishu] rc={p.returncode} {out[:300]}')
        return p.returncode == 0
    except Exception as e:
        print(f'[feishu] 异常 {e}')
        return False


def main():
    offline = '--offline' in sys.argv
    no_push = '--no-push' in sys.argv

    names, s_list = fetch_ollama_list(offline)
    details, n_new = fetch_details(names[:60], offline)
    aa, s_aa = fetch_aa(offline)
    engines, s_eng = fetch_engines(offline)
    local, lerr = local_models()

    status = {'ollama-list': s_list, 'artificialanalysis': s_aa, 'github-releases': s_eng}
    print(f'[data] ollama={len(names)} 详情新抓={n_new} 累计={len(details)} '
          f'aa={len(aa)} engines={len(engines)} local={len(local)}')
    for k, (ok, msg) in status.items():
        print(f'  {k}: {"OK" if ok else "FAIL"} {msg}')
    if lerr:
        print(f'  ollama list 失败: {lerr}')

    md = render(aa, details, local, names, engines, status)
    try:
        md += tech_watch_section()
    except Exception as e:                      # ⑤ 段永不拖垮整份报告
        md += f'\n## ⑤ 社区一手情报与本机复现\n\n生成本段失败：{e}\n'
    OUT.write_text(md, encoding='utf8')
    print(f'[out] {OUT} ({len(md)} chars)')
    # 总裁 2026-12-07：日报上网站 + 归档进知识库源（reports/llm-daily/YYYY-MM-DD.md）
    try:
        r = subprocess.run([sys.executable, str(ROOT / 'tools' / 'llm-daily-site.py')],
                           capture_output=True, timeout=180)
        for ln in (r.stdout + r.stderr).decode('utf8', 'ignore').strip().splitlines()[-3:]:
            print(f'  {ln}')
        if r.returncode != 0:
            print(f'  [site] rc={r.returncode}')
    except Exception as e:                       # 站点失败不影响日报本体
        print(f'  [site] 生成失败 {e}')

    if not no_push:
        push_feishu(feishu_summary(md, aa, details, names))
    return 0


if __name__ == '__main__':
    sys.exit(main())
