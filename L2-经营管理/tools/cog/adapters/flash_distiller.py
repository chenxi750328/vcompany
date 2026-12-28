"""Distiller 适配器：把一段文本抽成长期事实（离线/异步跑，不进热路径）。

默认走本机 llm-proxy（8310，27B）；可换成 DeepSeek flash 等快模型 —— 只改构造参数。
"""
from __future__ import annotations

import json
import re
import urllib.request

from ..ports import Fact

SYS = ("你是记忆抽取器。抽取可长期复用的事实/决定/规则/教训，输出 JSON 数组，"
       "每项 {\"subject\":\"主语\",\"predicate\":\"动词\",\"object\":\"值\",\"text\":\"完整独立的一句话\",\"confidence\":0-1}。"
       "只抽长期有效的，不抽临时进度或寒暄。没有则输出 []。不要输出解释。")


class LLMDistiller:
    def __init__(self, endpoint: str = "http://127.0.0.1:8310/v1/chat/completions",
                 model: str = "qwen3.8:27b-16k", api_key: str | None = None, timeout: int = 180):
        self.endpoint, self.model, self.key, self.timeout = endpoint, model, api_key, timeout

    def distill(self, text: str) -> list[Fact]:
        body = {"model": self.model, "temperature": 0, "max_tokens": 700,
                "messages": [{"role": "system", "content": SYS}, {"role": "user", "content": text[:6000]}]}
        headers = {"content-type": "application/json"}
        if self.key:
            headers["authorization"] = f"Bearer {self.key}"
        req = urllib.request.Request(self.endpoint, data=json.dumps(body).encode(), headers=headers)
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            d = json.loads(r.read().decode())
        content = (d.get("choices") or [{}])[0].get("message", {}).get("content", "")
        m = re.search(r"\[[\s\S]*\]", content)
        if not m:
            return []
        try:
            items = json.loads(m.group(0))
        except Exception:
            return []
        out = []
        for it in items if isinstance(items, list) else []:
            t = str((it or {}).get("text") or "").strip()
            if len(t) < 8:
                continue
            out.append(Fact(subject=str(it.get("subject") or ""), predicate=str(it.get("predicate") or ""),
                            object=str(it.get("object") or ""), text=t,
                            confidence=float(it.get("confidence") or 0.5)))
        return out
