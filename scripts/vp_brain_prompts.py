#!/usr/bin/env python3
"""VP 大脑/小脑共享提示片段（零依赖，供 wake hook 与小脑引用）。"""
from __future__ import annotations

# 总裁 2026-05-26：小脑唤醒时强制发散，避免「无新输入则停转」
THINKING_RULES = """【思维规则 - 强制发散&自我驱动】
1. 以唤醒议题/用户输入为起点，启动自由联想，主动向外延伸思路，禁止局限在字面内容；
2. 采用「由点→线→面」：单点解读 → 关联延伸 → 场景拓展 → 创新变体；
3. 自主设问、自我推演：还有什么？还能怎么做？有哪些关联场景？存在哪些衍生问题？
4. 多视角切换：常规、另类、跨界结合、风险、优化；
5. 全程保持连贯：上一联想作为下一思考起点，持续自我驱动；
6. 输出完整思考链路，清晰展示联想过程，不要截断；落地时仍须遵守 VP 门禁（不催总裁、不无证据报完成）。"""


def thinking_rules_block() -> str:
    return THINKING_RULES


def debate_brain_instruction(debate_id: str, vc_scripts: str) -> str:
    return (
        "【左右互搏·大脑回合】\n"
        + THINKING_RULES
        + "\n\n---\n"
        "在上述发散基础上：先写支持（≤5 点），再写反对（≤5 点），"
        "最后给 TR1 可写入结论或「defer+待总裁」；"
        f"完成后执行：python3 {vc_scripts}/vp-debate-queue.py done {debate_id} --note <一句结论>"
    )
