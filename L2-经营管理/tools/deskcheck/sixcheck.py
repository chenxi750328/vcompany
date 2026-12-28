#!/usr/bin/env python3
"""唯一判据：六段检查（同一函数，供 上台门/改写层/读侧分类/巡检 四处调用）
用法: sixcheck.py <文本文件或直接字符串>
输出: JSON {"ok":bool,"hit":n,"missing":[...],"sections":{...}}
"""
import json, re, sys

SEC = ["【问题】","【背景】","【描述】","【根因】","【措施】","【决策建议】"]

def check(text: str) -> dict:
    hit, secs = 0, {}
    for s in SEC:
        i = text.find(s)
        if i < 0:
            secs[s] = None
        else:
            hit += 1
            secs[s] = text[i:i+60].strip()
    return {"ok": hit == len(SEC), "hit": hit, "missing": [s for s, v in secs.items() if v is None], "sections": secs}

def main():
    arg = sys.argv[1]
    text = open(arg, encoding="utf-8", errors="ignore").read() if len(arg) > 80 or arg.endswith(".txt") or arg.endswith(".md") else arg
    print(json.dumps(check(text), ensure_ascii=False, indent=1))

if __name__ == "__main__":
    main()
