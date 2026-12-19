#!/usr/bin/env python3
"""Draw DSH Goal / Workflow / L4 / Prompt-inspect flow as one readable PNG."""
from PIL import Image, ImageDraw, ImageFont, ImageFilter
import os

W, H = 1680, 1680
REG = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
BLD = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
IDX = 2


def F(size, bold=False):
    return ImageFont.truetype(BLD if bold else REG, size, index=IDX)


def shadow_rr(size, box, r, dx=0, dy=3, blur=6, alpha=36):
    tmp = Image.new("RGBA", size, (0, 0, 0, 0))
    td = ImageDraw.Draw(tmp)
    x0, y0, x1, y1 = box
    td.rounded_rectangle((x0 + dx, y0 + dy, x1 + dx, y1 + dy), radius=r, fill=(42, 36, 24, alpha))
    return tmp.filter(ImageFilter.GaussianBlur(blur))


def main():
    base = Image.new("RGB", (W, H), "#f4efe6")
    img = base.convert("RGBA")

    def card(box, fill, outline=None, radius=14, width=1):
        nonlocal img
        img = Image.alpha_composite(img, shadow_rr((W, H), box, radius))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)

    def text(xy, s, size=14, bold=False, fill="#1f1a14"):
        ImageDraw.Draw(img).text(xy, s, font=F(size, bold), fill=fill)

    def box_text(x, y, w, title, lines, fill, title_c, body_c="#1f1a14", h=118):
        card((x, y, x + w, y + h), fill, "#d9cbb6", 10)
        text((x + 12, y + 10), title, 14, True, title_c)
        yy = y + 36
        for line in lines:
            text((x + 12, yy), line, 12, False, body_c)
            yy += 18

    d = ImageDraw.Draw(img)
    d.text((48, 28), "Goal / Workflow / L4 / 完整 Prompt 怎么走", font=F(28, True), fill="#1f1a14")
    d.text(
        (48, 68),
        "这张图画三件 Host 已有、Preset 只决定要不要挂的能力，以及 SmartAG L4 实际进模型的时机。不是再堆一层名词。",
        font=F(15),
        fill="#6a5c4a",
    )

    # ===== Goal =====
    card((48, 104, 1632, 520), "#1b4d6e", radius=16)
    text((72, 124), "G · Goal：同一本 Session 上的持久目标，不是调度器", 20, True, "#ffffff")
    text(
        (72, 156),
        "Host 拥有 ctx.goals、/goal 命令、goal-round-driver。Preset 只挂 tool-goal：这只 agent 能不能自己建/改目标。每会话最多一个当前 goal。",
        13,
        False,
        "#cfe4f2",
    )

    g = [
        (72, 188, 250, "G1 人类开口", ["自然语言长任务", "或 slash /goal", "子 agent 不能创建"], "#e8f2f8", "#1b4d6e"),
        (338, 188, 250, "G2 create_goal", ["须顶层人类 turn", "写 objective + 轮次上限", "Host 持久化 revision"], "#e8f2f8", "#1b4d6e"),
        (604, 188, 250, "G3 武装 armed", ["会话记当前 goal", "Web 顶栏可暂停/恢复", "不自动开始干活"], "#e8f2f8", "#1b4d6e"),
        (870, 188, 250, "G4 空闲才续跑", ["agent idle", "子孙 subagent 都停", "driver 才排队下一轮"], "#e8f2f8", "#1b4d6e"),
        (1136, 188, 250, "G5 <goal_round>", ["注入一条 user 消息", "含 objective 和 round/N", "当普通 prompt 进 Loop"], "#d5ebf6", "#1b4d6e"),
        (1402, 188, 206, "G6 模型干活", ["走请求流水线 B", "可 get/update_goal", "complete / blocked"], "#d5ebf6", "#1b4d6e"),
    ]
    for x, y, w, title, lines, fill, tc in g:
        box_text(x, y, w, title, lines, fill, tc, h=128)

    text((72, 336), "停止条件（任一即停续跑）", 14, True, "#ffffff")
    stops = [
        (72, "complete：目标已达成"),
        (338, "blocked：同一障碍连续 ≥3 轮"),
        (670, "pause / 人类取消"),
        (980, "轮次用尽 → round-limit"),
        (1280, "resume/fork 后必须人类再 resume"),
    ]
    for x, s in stops:
        card((x, 360, x + 250 if x < 1200 else 1608, 432), "#e8f2f8", radius=8)
        text((x + 12, 384), s, 13, False, "#1f1a14")

    text((72, 456), "和 OpenClaw agent / SmartAG L4 的差别：Goal 不拆任务、不路由渠道、不换 preset。它只是「这本会话还没做完的那件事」，自动续跑仍然走同一条 Loop。", 13, False, "#cfe4f2")
    text((72, 484), "vcompany-chenxiaojiu preset 已挂 tool-goal；Host web 组装里已有 dsh-goal + goal-round-driver。", 13, False, "#cfe4f2")

    # ===== Workflow =====
    card((48, 544, 1632, 980), "#0f5c4c", radius=16)
    text((72, 564), "W · Workflow：模型写一段 JS，Host 引擎扇出很多 subagent", 20, True, "#ffffff")
    text(
        (72, 596),
        "只在用户明确要求「workflow / 大规模编排」时用。一两个委派请用 subagent。引擎和 spawn/fork 后端在 Host；tool-workflow 挂在 preset 的 isolate realm。",
        13,
        False,
        "#c7ebe2",
    )

    wrows = [
        (72, 628, 300, "W1 用户点名 workflow", ["审计很多文件、迁移、多角度研究", "一两个子任务 → 不要走这条"], "#e6f4ef", "#0f5c4c"),
        (388, 628, 300, "W2 模型交 script", ["meta.name / description / phases", "JS：agent / pipeline / parallel", "可选 args、run_in_background"], "#e6f4ef", "#0f5c4c"),
        (704, 628, 300, "W3 PTC 引擎执行", ["ctx.workflowEngine.start", "与 run_code 同进程隔离", "子 agent join 父方 preset 代际"], "#e6f4ef", "#0f5c4c"),
        (1020, 628, 300, "W4 每个 child 走 A+B", ["各自 Session 日志", "父 turn 看不到中间消息", "只等最终 JSON"], "#d7f0e8", "#0f5c4c"),
        (1336, 628, 272, "W5 收口", ["foreground：父工具一次返回", "background：jobId，job_output 取", "取消/失败不算部分成功"], "#d7f0e8", "#0f5c4c"),
    ]
    for x, y, w, title, lines, fill, tc in wrows:
        box_text(x, y, w, title, lines, fill, tc, h=128)

    text((72, 776), "Session 日志只记顶层 run-start / member 起止 / run-end。子对话自己的工具圈不进父 transcript。Ralph 是另一条：固定目标、每轮全新子 agent，不要和 goal 混。", 13, False, "#c7ebe2")
    text((72, 808), "vcompany-chenxiaojiu 的 delegation 组里已挂 workflow-ptc + tool-workflow + tool-ralph；subagent_cursor 已打开，codex/claude-code 行仍 disabled。", 13, False, "#c7ebe2")

    card((72, 840, 788, 956), "#e6f4ef", radius=10)
    text((88, 854), "Goal vs Workflow 一句话", 14, True, "#0f5c4c")
    text((88, 882), "Goal = 同一会话接着干一件事（时间轴）", 13, False, "#1f1a14")
    text((88, 906), "Workflow = 这一步里同时派很多子 agent（空间轴）", 13, False, "#1f1a14")
    text((88, 930), "两者都可叠加：goal 轮里再调 workflow。", 13, False, "#1f1a14")

    card((812, 840, 1608, 956), "#e6f4ef", radius=10)
    text((828, 854), "和 OpenClaw bindings 仍不是一层", 14, True, "#0f5c4c")
    text((828, 882), "这里没有「谁接 Telegram」。子 agent 是这次 turn 的工人。", 13, False, "#1f1a14")
    text((828, 906), "要常驻多身份，还是外套 OpenClaw，或多 preset + 多会话。", 13, False, "#1f1a14")
    text((828, 930), "dsh-agent-teams 是社区队长插件，不是 Host 一等概念。", 13, False, "#1f1a14")

    # ===== L4 =====
    card((48, 1004, 820, 1428), "#8a5a12", radius=16)
    text((72, 1024), "L · SmartAG L4 何时进模型", 18, True, "#ffffff")
    text((72, 1054), "L4 是任务表，不是 preset 字段。设计是 push 少、pull 全。", 13, False, "#f3e2c4")

    l4 = [
        (72, 1084, "真源", "clones.json 每个分身的 l4_tasks；yaml 的 L4_tasks 只是父级聚合"),
        (72, 1148, "session.create 时", "persona 只有 L2 席位 / L3 主责 / L1 后端摘要。渲染脚本不读 L4"),
        (72, 1212, "每轮 Loop 组 system 时", "人设来自 preset prefix；agent-instructions 读 AGENTS.md。L4 不在这里"),
        (72, 1276, "COG pre-step 注入", "按当前用户话召回 claims，不是把 L4 任务表塞进去"),
        (72, 1340, "L4 真正进模型的时机", "① 建分身时写进第一条 prompt  ② 模型自己 whoami/读 clones.json  ③ timer 跑周期任务，根本不经 prompt"),
    ]
    for x, y, title, body in l4:
        card((x, y, 796, y + 56), "#f8eedc", radius=8)
        text((x + 12, y + 8), title, 13, True, "#8a5a12")
        text((x + 12, y + 30), body, 12, False, "#3a3228")

    # ===== Prompt inspect =====
    card((844, 1004, 1632, 1428), "#3d2a18", radius=16)
    text((868, 1024), "P · DSH 界面怎么看每次 Prompt", 18, True, "#f8eedc")
    text((868, 1054), "Chat 故意不显示 system。完整请求在 Trajectory 和会话日志里。", 13, False, "#e8d4b8")

    p = [
        (868, 1084, "1. 开 Coding Tools，会话顶栏切到 Trajectory", "Chat 会藏 system / 普通 context 注入行"),
        (868, 1148, "2. 点 SYSTEM 行 → 右侧 inspector", "promptDetail = 当时的 system + 工具目录"),
        (868, 1212, "3. 点 USER / ASSISTANT / TOOL 行", "Input / Output / Timing / token；这才是逐步请求"),
        (868, 1276, "4. 输入框下的圆环只是构成比", "system / tools / messages 的 token 估算，不是全文"),
        (868, 1340, "5. 要字节级原文", "session.v4.jsonl.zstd 的 system/message + request/context；tools/session-inspect.py dump"),
    ]
    for x, y, title, body in p:
        card((x, y, 1608, y + 56), "#f8eedc", radius=8)
        text((x + 12, y + 8), title, 13, True, "#3d2a18")
        text((x + 12, y + 30), body, 12, False, "#3a3228")

    text((48, 1460), "读图口诀", 16, True, "#1f1a14")
    text((48, 1492), "Goal 把「还没做完」钉在同一本 Session 上，空闲后续一轮；Workflow 在某一步把活扇出去。L4 任务表不进 preset，进模型要靠建会话时的第一条消息，或模型自己去读真源。", 14, False, "#3a3228")
    text((48, 1524), "看完整 Prompt：不要在 Chat 里找。切 Trajectory → 点 SYSTEM / 该步 USER。Chat 隐藏 system 是产品设计，不是你没发出去。", 14, False, "#3a3228")
    text((48, 1564), "依据：DSH packages/goal、packages/workflow/tool-workflow、ui-trajectory、ui-chat；SmartAG clones.json injection_principle、agnet-render-persona.py、plugins/cognition pre-step。", 12, False, "#8b7355")
    text((48, 1590), "不是产品宣传图。", 12, False, "#8b7355")

    out = img.convert("RGB")
    path = os.environ.get("OUT", "/home/cx/dptest/reports/dsh-goal-workflow-l4-prompt.png")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    out.save(path, "PNG", optimize=True)
    print("saved", path, os.path.getsize(path), out.size)


if __name__ == "__main__":
    main()
