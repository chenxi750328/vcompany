#!/usr/bin/env python3
# ROLE: report/oneoff（无 rc 契约、非库）
# -*- coding: utf-8 -*-
"""LLM 日报站点生成器 · 陈正秋（llmops）

把 `data/chenzhengqiu/memory/llm-daily.md`（及其历史）渲染成一个静态站点：

    data/llm-daily-site/index.html          最近一期的正文 + 历史目录
    data/llm-daily-site/YYYY-MM-DD.html     每一期的独立页面
    data/llm-daily-site/style.css           样式（内联也支持，站点文件独立可看）

同时做两件配套的事：
  1. 归档：当日 md 复制到 data/llm-daily/archive/YYYY-MM-DD.md（只增不改）
  2. 入库：同一份复制到 reports/llm-daily/YYYY-MM-DD.md，
     供 `tools/kb-ingest-docs.py --only reports --sync` 切片进知识库

用法：
  python3 tools/llm-daily-site.py                 # 生成（幂等）
  python3 tools/llm-daily-site.py --no-archive    # 只出站点，不归档/不入库
  python3 tools/llm-daily-site.py --open          # 生成后打印入口 URL
"""
import html
import re
import shutil
import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / 'data' / 'chenzhengqiu' / 'memory' / 'llm-daily.md'
ARCHIVE = ROOT / 'data' / 'llm-daily' / 'archive'
KB_DIR = ROOT / 'reports' / 'llm-daily'
SITE = ROOT / 'data' / 'llm-daily-site'
PORT = 8792
URL = f'http://127.0.0.1:{PORT}/'

CSS = """
:root{--fg:#1f2328;--dim:#59636e;--line:#d8dee4;--bg:#fff;--soft:#f6f8fa;--acc:#0969da}
@media (prefers-color-scheme:dark){:root{--fg:#e6edf3;--dim:#9198a1;--line:#30363d;--bg:#0d1117;--soft:#161b22;--acc:#4493f8}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.7 -apple-system,"PingFang SC","Noto Sans CJK SC","Microsoft YaHei",sans-serif}
header{position:sticky;top:0;background:var(--bg);border-bottom:1px solid var(--line);padding:12px 20px;z-index:9}
header .wrap{max-width:960px;margin:0 auto;display:flex;gap:16px;align-items:baseline;flex-wrap:wrap}
header b{font-size:16px}
header a{color:var(--dim);text-decoration:none;font-size:14px}
header a:hover{color:var(--acc)}
main{max-width:960px;margin:0 auto;padding:24px 20px 80px}
h1{font-size:26px;margin:.2em 0 .6em;line-height:1.35}
h2{font-size:20px;margin:1.8em 0 .5em;padding-bottom:.25em;border-bottom:1px solid var(--line)}
h3{font-size:17px;margin:1.4em 0 .4em}
p,li{color:var(--fg)}
a{color:var(--acc)}
code{background:var(--soft);padding:.12em .38em;border-radius:5px;font-size:.9em;font-family:ui-monospace,SFMono-Regular,Menlo,monospace}
pre{background:var(--soft);padding:14px 16px;border-radius:8px;overflow:auto;border:1px solid var(--line)}
pre code{background:none;padding:0}
blockquote{margin:1em 0;padding:.2em 1em;border-left:3px solid var(--line);color:var(--dim)}
table{border-collapse:collapse;width:100%;margin:1.1em 0;font-size:14.5px;display:block;overflow-x:auto}
th,td{border:1px solid var(--line);padding:8px 11px;text-align:left;vertical-align:top}
th{background:var(--soft);font-weight:600;white-space:nowrap}
tbody tr:nth-child(2n){background:color-mix(in srgb,var(--soft) 55%,transparent)}
hr{border:none;border-top:1px solid var(--line);margin:2em 0}
.meta{color:var(--dim);font-size:13.5px;margin-bottom:1.5em}
.nav{display:flex;flex-wrap:wrap;gap:8px;margin:1em 0 2em}
.nav a{border:1px solid var(--line);border-radius:999px;padding:3px 12px;font-size:13.5px;text-decoration:none;color:var(--dim)}
.nav a:hover{border-color:var(--acc);color:var(--acc)}
.nav a.on{background:var(--acc);border-color:var(--acc);color:#fff}
.empty{color:var(--dim);padding:40px 0}
""".strip()


# ── 极简 markdown 渲染（只覆盖日报用到的语法：标题/表格/代码块/列表/引用/粗体/行内码/链接）──
def _inline(t: str) -> str:
    t = html.escape(t, quote=False)
    t = re.sub(r'`([^`]+)`', lambda m: f'<code>{m.group(1)}</code>', t)
    t = re.sub(r'\*\*([^*]+)\*\*', r'<strong>\1</strong>', t)
    t = re.sub(r'(?<!\*)\*([^*\n]+)\*(?!\*)', r'<em>\1</em>', t)
    t = re.sub(r'\[([^\]]+)\]\((https?://[^)\s]+)\)', r'<a href="\2">\1</a>', t)
    return t


def md2html(md: str) -> str:
    out, lines, i = [], md.split('\n'), 0
    while i < len(lines):
        ln = lines[i]
        if ln.startswith('```'):
            j, buf = i + 1, []
            while j < len(lines) and not lines[j].startswith('```'):
                buf.append(lines[j]); j += 1
            out.append(f'<pre><code>{html.escape(chr(10).join(buf))}</code></pre>')
            i = j + 1
            continue
        if re.match(r'^\s*\|.*\|\s*$', ln) and i + 1 < len(lines) and re.match(r'^\s*\|[\s:|-]+\|\s*$', lines[i + 1]):
            head = [c.strip() for c in ln.strip().strip('|').split('|')]
            j = i + 2; rows = []
            while j < len(lines) and re.match(r'^\s*\|.*\|\s*$', lines[j]):
                rows.append([c.strip() for c in lines[j].strip().strip('|').split('|')]); j += 1
            th = ''.join(f'<th>{_inline(c)}</th>' for c in head)
            body = ''.join('<tr>' + ''.join(f'<td>{_inline(c)}</td>' for c in r) + '</tr>' for r in rows)
            out.append(f'<table><thead><tr>{th}</tr></thead><tbody>{body}</tbody></table>')
            i = j
            continue
        m = re.match(r'^(#{1,4})\s+(.*)$', ln)
        if m:
            n = len(m.group(1)); out.append(f'<h{n}>{_inline(m.group(2))}</h{n}>'); i += 1; continue
        if re.match(r'^>\s?', ln):
            buf = []
            while i < len(lines) and re.match(r'^>\s?', lines[i]):
                buf.append(re.sub(r'^>\s?', '', lines[i])); i += 1
            out.append('<blockquote>' + '<br>'.join(_inline(x) for x in buf) + '</blockquote>')
            continue
        if re.match(r'^\s*[-*]\s+', ln):
            buf = []
            while i < len(lines) and re.match(r'^\s*[-*]\s+', lines[i]):
                buf.append(re.sub(r'^\s*[-*]\s+', '', lines[i])); i += 1
            out.append('<ul>' + ''.join(f'<li>{_inline(x)}</li>' for x in buf) + '</ul>')
            continue
        if re.match(r'^\s*\d+\.\s+', ln):
            buf = []
            while i < len(lines) and re.match(r'^\s*\d+\.\s+', lines[i]):
                buf.append(re.sub(r'^\s*\d+\.\s+', '', lines[i])); i += 1
            out.append('<ol>' + ''.join(f'<li>{_inline(x)}</li>' for x in buf) + '</ol>')
            continue
        if re.match(r'^\s*---+\s*$', ln):
            out.append('<hr>'); i += 1; continue
        if not ln.strip():
            i += 1; continue
        buf = []
        while i < len(lines) and lines[i].strip() and not re.match(r'^(#{1,4}\s|\s*\||>\s?|\s*[-*]\s|\s*\d+\.\s|```|---)', lines[i]):
            buf.append(lines[i]); i += 1
        out.append('<p>' + '<br>'.join(_inline(x) for x in buf) + '</p>')
    return '\n'.join(out)


def page(title: str, body: str, nav: str = '') -> str:
    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{html.escape(title)}</title><link rel="stylesheet" href="style.css"></head>
<body><header><div class="wrap"><b>LLM 训练/推理日报</b>
<a href="index.html">最新</a><a href="archive.html">全部历史</a>
<span style="margin-left:auto;color:var(--dim);font-size:13px">陈正秋（llmops）</span></div></header>
<main>{nav}{body}</main></body></html>"""


def build(no_archive: bool = False) -> dict:
    if not SRC.exists():
        raise SystemExit(f'FATAL: 源不存在 {SRC}')
    md = SRC.read_text(encoding='utf8')
    m = re.search(r'^#\s+.*?(\d{4}-\d{2}-\d{2})', md, re.M)
    day = m.group(1) if m else date.today().isoformat()
    for d in (SITE, ARCHIVE, KB_DIR):
        d.mkdir(parents=True, exist_ok=True)

    if not no_archive:
        a = ARCHIVE / f'{day}.md'; k = KB_DIR / f'{day}.md'
        if not a.exists():
            a.write_text(md, encoding='utf8')
        k.write_text(md, encoding='utf8')          # 入库源，总是覆盖为当日最新
        # 立刻进知识库（不等 kb-ingest-docs 的整批扫描）；失败不拖垮站点生成
        try:
            import subprocess
            r = subprocess.run([sys.executable, str(ROOT / 'tools' / 'kb-ingest-one.py'),
                                str(k.relative_to(ROOT)), '--scope', 'company'],
                               capture_output=True, timeout=300)
            for ln in (r.stdout + r.stderr).decode('utf8', 'ignore').strip().splitlines()[-2:]:
                print(f'  {ln}')
        except Exception as e:
            print(f'  [kb] 入库失败 {e}')

    (SITE / 'style.css').write_text(CSS, encoding='utf8')
    body = md2html(md)
    (SITE / f'{day}.html').write_text(page(f'LLM 日报 {day}', f'<div class="meta">生成时间 {datetime.now():%Y-%m-%d %H:%M}</div>{body}'), encoding='utf8')

    days = sorted({p.stem for p in ARCHIVE.glob('*.md')} | {day}, reverse=True)
    nav = '<div class="nav">' + ''.join(
        f'<a class="{"on" if d == day else ""}" href="{d}.html">{d}</a>' for d in days[:30]) + '</div>'
    (SITE / 'index.html').write_text(page(f'LLM 日报 {day}', f'<div class="meta">最新一期 {day}</div>{nav}{body}'), encoding='utf8')

    items = []
    for d in days:
        f = ARCHIVE / f'{d}.md'
        head2 = ''
        if f.exists():
            for ln in f.read_text(encoding='utf8').split('\n'):
                if ln.startswith('## '):
                    head2 = ln[3:].strip(); break
        items.append(f'<li><a href="{d}.html">{d}</a> <span class="meta">{html.escape(head2)}</span></li>')
    (SITE / 'archive.html').write_text(
        page('LLM 日报 · 全部历史', '<h1>全部历史</h1><ul>' + ''.join(items) + '</ul>', nav), encoding='utf8')

    return {'day': day, 'days': len(days), 'site': str(SITE)}



def check_links(md_path: Path, limit_workers: int = 8) -> dict:
    """链接体检：并发 HEAD/GET 每条外链，落 data/llm-daily/linkcheck.json。
    口径：200/301/302 视为可达；000 = 本机网络到不了（不等于链接坏）；其余码 = 需要换源。"""
    import json as _json
    import subprocess
    from concurrent.futures import ThreadPoolExecutor
    md = md_path.read_text(encoding='utf8')
    urls = sorted(set(re.findall(r'\((https?://[^)\s]+)\)', md)))

    def one(u: str):
        # 000 有一次重试机会：并发 + 限流会让可达链接偶发 000，不能当坏链
        for attempt in (0, 1):
            if attempt:
                import time as _t
                _t.sleep(1.5)
            r = subprocess.run(['curl', '-sL', '-m', '15', '-o', '/dev/null', '-w', '%{http_code}',
                                '-A', 'Mozilla/5.0', u], capture_output=True, text=True)
            code = r.stdout.strip() or '000'
            if code != '000':
                return u, code
        return u, '000'

    with ThreadPoolExecutor(max_workers=min(limit_workers, 4)) as ex:
        res = list(ex.map(one, urls))
    ok = [u for u, c in res if c in ('200', '301', '302')]
    unreachable = [u for u, c in res if c == '000']
    broken = [(u, c) for u, c in res if c not in ('200', '301', '302', '000')]
    rep = {'total': len(urls), 'ok': len(ok), 'unreachable': unreachable,
           'broken': [{'url': u, 'code': c} for u, c in broken]}
    (ROOT / 'data' / 'llm-daily').mkdir(parents=True, exist_ok=True)
    (ROOT / 'data' / 'llm-daily' / 'linkcheck.json').write_text(
        _json.dumps(rep, ensure_ascii=False, indent=1), encoding='utf8')
    print(f"[links] 共 {rep['total']} 条 · 可达 {rep['ok']} · 本机到不了 {len(unreachable)} · 需换源 {len(broken)}")
    for u, c in broken:
        print(f"  [{c}] {u}")
    return rep

def main() -> int:
    r = build(no_archive='--no-archive' in sys.argv)
    if '--check-links' in sys.argv:
        check_links(SRC)
    print(f"[site] {r['day']} 已生成 · 历史 {r['days']} 期 · {r['site']}")
    print(f'[site] 入口 {URL}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
