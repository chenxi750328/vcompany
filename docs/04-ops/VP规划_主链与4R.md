# VP 规划 · 4R 自问与主链（固化版）

> **用途**：任何 VP 任务规划前先过本文；不绑单一问题（访谈只是示例）。  
> **机读**：`python3 scripts/vp-plan-review.py --topic "…"` 输出 4R 骨架。

---

## 4R 自问（抽象，两层即可）

| 层 | 问 |
|----|-----|
| 目的 | 为谁？成/败？多目的时谁优先？ |
| 前提 | 默认什么已成立？谁负责？怎样算 PASS？ |
| 真源 | 几份说法？运行听谁的？判决在哪合并？ |
| 边界 | 端到端画到哪？是否只做了「通道」没做「验收」？ |

**默认目的优先级**：验收过关 > 不浪费总裁/TOKEN > 派发速度。

---

## 示例主链 · 总裁访谈 AG（状态机）

```mermaid
stateDiagram-v2
  [*] --> S0_可排期
  S0_可排期 --> S1_配置验收: roster_config_preflight PASS
  S1_配置验收 --> S2_允许开台: readiness PASS且非 forged
  S2_允许开台 --> S3_已对话: 总裁台派发成功
  S3_已对话 --> S4_已产出: interview JSON 落盘
  S4_已产出 --> S5_机判过关: validate_interview_file PASS
  S5_机判过关 --> S6_已登记: registry role+skill OK
  S6_已登记 --> [*]

  S1_配置验收 --> S0_可排期: FAIL 修配置
  S2_允许开台 --> S0_可排期: 挡 ISSUE/代答
  S4_已产出 --> S3_已对话: JSON 不合格重访
  S5_机判过关 --> S3_已对话: 缺题/ref 重访
```

| 站 | 门禁/脚本 | 责任人 | PASS 信号 |
|----|-----------|--------|-----------|
| S1 配置验收 | `roster_config_preflight` | PO/思柱 | team-channel-health gate |
| S2 允许开台 | `ag_readiness`（M0 手动不受 ISSUE-004 挡） | VP | 总裁台可派发且无 forged 示警 |
| S3 已对话 | president dispatch 入队 | 总裁 | dispatch ok |
| S4 已产出 | outbox `interview-*.json` 存在 | AG | 文件存在 |
| S5 机判 | `interview_gate_lib.validate_interview_file` | 机读 | 11 题+ref+memberId |
| S6 登记 | `interview_registry_sync` + `skill_registry_record` | VP | registry 双 OK |

**禁止**：S6 仅凭总裁口述跳过 S4/S5；总裁台 `skip_preflight` 跳过 S1。

---

## 其它任务如何复用

规划任意 WO 时，把「访谈六站」换成你的主链，例如：

- **spawn 派发**：配置验收 → readyForFlow → 单 WO 纪律 → dispatch → outbox 验收  
- **TR1 评审**：双侧三绿 → 材料齐 → 评审指派 → verdict → GO 队列  

步骤名可以不同，**结构不变**：每站有门禁、责任人、PASS 信号、禁止跳站。

---

## 能否替代强模型？

| 靠 4R+主链 | 不能单靠 4R |
|------------|-------------|
| 减少「没想到要先验配置」类遗漏 | 替代领域深度判断 |
| 强制暴露目的冲突、真源分裂 | 保证一次就对所有技术细节 |
| 输出可审查、可机读、可复用 | 无门禁时仍会滑回旧习惯 |

**结论**：用 **流程补推理缺口**，把强模型常做的「先质疑规格够不够」变成 **必填输出**；配合脚本门禁，可接近「强模型 + 自律」的规划质量，且对您可抽查 `gates/gaps/chain` 三段，不必逐条陪聊。
