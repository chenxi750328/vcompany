import os
import re
import shutil
#!/usr/bin/env python3
"""md2html.py — 最小 markdown(标题/表/粗体/代码/列表/引用) → 评审台 HTML 外壳。
用法: python3 tools/md2html.py 输入.md [标题] 输出.html
只依赖标准库；输出沿用 reviews-site 既有外壳风格（本地、无出网）。"""
import html
import sys

IMG_RE = re.compile(r"^!\[(?P<alt>[^\]]*)\]\((?P<path>[^)\s]+)\)\s*$")
ASSETS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "reviews-site", "assets")


def _stage_image(path: str) -> str:
    """把图片复制进 reviews-site/assets/ 并返回页面可用相对 src（评审台 8300 以 reviews-site 为根）。"""
    base = os.path.basename(path)
    dst = os.path.join(ASSETS, base)
    os.makedirs(ASSETS, exist_ok=True)
    if not os.path.exists(dst) or os.path.getmtime(path) > os.path.getmtime(dst):
        shutil.copyfile(path, dst)
    return "assets/" + base


def inline(t: str) -> str:
    t = html.escape(t, quote=False)
    t = t.replace("`", "\x00")  # protect code
    t = t.replace("**", "\x01")
    # **bold**
    parts, out, i = t.split("\x01"), [], 0
    for p in parts:
        if i % 2 == 1:
            out.append(f"<b>{p}</b>")
        else:
            out.append(p)
        i += 1
    t = "".join(out).replace("\x00", "§")
    cparts = t.split("§")
    t = "".join(f"<code>{p}</code>" if j % 2 else p for j, p in enumerate(cparts))
    return t

def render_table(rows: list) -> str:
    def cells(r):
        return [c.strip() for c in r.strip().strip("|").split("|")]
    head = cells(rows[0])
    body = [cells(r) for r in rows[2:]] if len(rows) > 2 and set(rows[1].replace("|", "").strip()) <= set("-: ") else [cells(r) for r in rows[1:]]
    h = '<table border="1" cellpadding="4" cellspacing="0"><tr>' + "".join(f"<th>{inline(c)}</th>" for c in head) + "</tr>"
    for r in body:
        h += "<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>"
    return h + "</table>"

def convert(md: str) -> str:
    out, i, n = [], 0, len(md.splitlines())
    lines = md.splitlines()
    while i < n:
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        m_img = IMG_RE.match(line.strip())
        if m_img:
            src = m_img.group("path")
            try:
                src = _stage_image(src)
            except OSError:
                pass
            alt = m_img.group("alt")
            out.append(f'<figure class="docimg"><img src="{src}" alt="{inline(alt)}">'
                       f'<figcaption>{inline(alt)}</figcaption></figure>')
            i += 1
            continue
        if line.startswith("|") and i + 1 < n and lines[i + 1].strip().startswith("|"):
            tbl = [line]
            j = i + 1
            while j < n and lines[j].strip().startswith("|"):
                tbl.append(lines[j]); j += 1
            out.append(render_table(tbl)); i = j; continue
        if line.startswith("### "):
            out.append(f"<h4>{inline(line[4:])}</h4>"); i += 1
        elif line.startswith("## "):
            out.append(f"<h2>{inline(line[3:])}</h2>"); i += 1
        elif line.startswith("# "):
            i += 1; continue  # title handled by shell
        elif line.strip() in ("---", "***"):
            out.append("<hr>"); i += 1
        elif line.startswith("> "):
            block = []
            while i < n and lines[i].startswith(">"):
                block.append(lines[i].lstrip("> ").strip()); i += 1
            out.append(f'<p class="note">{inline(" ".join(block))}</p>')
            continue
        elif line.lstrip().startswith(("- ", "* ")):
            items = []
            while i < n and lines[i].lstrip().startswith(("- ", "* ")):
                items.append(lines[i].lstrip()[2:]); i += 1
            out.append("<ul>" + "".join(f"<li>{inline(it)}</li>" for it in items) + "</ul>")
            continue
        elif line.lstrip()[:2].rstrip().rstrip(".") .isdigit() and line.lstrip().startswith(("1. ", "2. ", "3. ", "4. ", "5. ", "6. ", "7. ")):
            items = []
            while i < n and (lines[i].lstrip().rstrip().split(".")[0].rstrip(" .").isdigit() and ". " in lines[i].lstrip()):
                items.append(lines[i].lstrip().split(". ", 1)[1]); i += 1
            out.append("<ol>" + "".join(f"<li>{inline(it)}</li>" for it in items) + "</ol>")
            continue
        else:
            para = [line.strip()]
            i += 1
            while i < n and lines[i].strip() and not lines[i].startswith(("#", "|", ">", "- ", "* ")) and ". " not in lines[i].lstrip()[:4]:
                para.append(lines[i].strip()); i += 1
            out.append(f"<p>{inline(' '.join(para))}</p>")
    return "\n".join(out)

SHELL = """<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<title>{title}</title></head>
<body><style>body{{max-width:980px;margin:40px auto;padding:0 24px;font-family:"Noto Sans CJK SC","Microsoft YaHei",sans-serif;line-height:1.9;word-break:break-word}}
h1{{border-left:4px solid #2c5f8a;padding-left:12px}}h2{{margin-top:1.6em}}h4{{margin:1em 0 .4em;color:#2c5f8a}}
table{{border-collapse:collapse;margin:12px 0;font-size:.95em}}td,th{{border:1px solid #c9d4df;padding:5px 9px;vertical-align:top}}
th{{background:#eef3f8}}code{{background:#f2f4f6;padding:1px 5px;border-radius:3px;font-size:.92em}}
.note{{background:#f7f9fb;border-left:3px solid #2c5f8a;padding:8px 14px;margin:12px 0}}
a.top{{color:#2c5f8a}}figure.docimg{{margin:18px 0;text-align:center}}
figure.docimg img{{max-width:100%;height:auto;border:1px solid #d8dee9;border-radius:6px;background:#fff}}
figure.docimg figcaption{{font-size:12px;color:#667;margin-top:6px}}
</style>
<h1>{title}</h1><p><a class="top" href="index.html">← 返回目录</a></p>
{body}
<p><small>源 Markdown：raw/{src} · 本服务仅读本地文件，无任何出网 · 渲染 tools/md2html.py</small></p>
</body></html>"""

if __name__ == "__main__":
    import _cli
    _cli.parse_args(prog="tools/md2html.py",
                    description="md2html.py — 最小 markdown(标题/表/粗体/代码/列表/引用) → 评审台 HTML 外壳。")
    src = sys.argv[1]
    title = sys.argv[2] if len(sys.argv) > 2 else src.rsplit("/", 1)[-1].rsplit("-", 1)[0]
    dst = sys.argv[3] if len(sys.argv) > 3 else None
    body = convert(open(src, encoding="utf-8").read())
    page = SHELL.format(title=title, body=body, src=src.rsplit("/", 1)[-1])
    if dst:
        open(dst, "w", encoding="utf-8").write(page)
        print(f"OK {dst} ({len(page)}B)")
    else:
        print(page)
