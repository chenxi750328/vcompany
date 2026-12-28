"""COG MVP CLI：ingest / recall / render / selftest"""
from __future__ import annotations

import sys

from .pipeline import CogPipeline


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "help"
    p = CogPipeline(user_id="chenxiaojiu-dp")
    if cmd == "ingest" and len(argv) > 2:
        print(p.ingest(argv[2]))
    elif cmd == "recall" and len(argv) > 2:
        hits = p.recall(" ".join(argv[2:]))
        for h in hits:
            pv = h.provenance
            print(f"{h.score:.3f} | {h.text[:60]!r} | {pv.get('path')}:{pv.get('start_line')}-{pv.get('end_line')}")
    elif cmd == "render" and len(argv) > 2:
        hits = p.recall(" ".join(argv[2:]))
        out = p.render(hits)
        print(out["header"]); print(out["text"])
        print(f"\n[注入 {out['injected_tokens']} token, {out['hits']} 条, 截断={out['truncated']}]")
    else:
        print("用法: python -m tools.cog.cli ingest <file.md> | recall <query> | render <query>")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
