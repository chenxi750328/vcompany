# dsh-compaction-sharded（R1 / TSK-DEL-0427 骨架）

不改上游只读包：`extends` 主机自己的 `BasicCompactionEngine`，只覆盖 `summarize()`。

## 为什么必须动态解析主机副本
```
从 ~/.dsh-02/profiles/web/plugins/ 直接 `import '@deepseek-ai/dsh-compaction-basic'`
  ⇒ 实测解析到 /home/cx/.local/lib/node_modules/@deepseek-ai/dsh/node_modules/…（**0.1 副本**）
  ⇒ 与 0.2 主机不是同一个类，会让子类带着另一套内部依赖运行
做法：createRequire('/home/cx/.local/dsh-02/package.json') 解析 → 动态 import
  ⇒ 实测解析到 /home/cx/.local/dsh-02/node_modules/@deepseek-ai/dsh-compaction-basic/lib/index.js ✔
```

## 文件
| 文件 | 作用 | 依赖 |
|---|---|---|
| `plan.mjs` | 纯逻辑：切点配对平衡 / 结构契约 / 合并 / 不变量 / 层数上限 / 首尾锚定 | 无 |
| `index.mjs` | 插件本体（`extends` 主机 Basic，覆盖 `summarize`） | 主机包 |
| `test-plan.mjs` | 自测 22 条（零依赖零模型） | 无 |

## 自测
```bash
cd /home/cx/dptest/plugins/dsh-compaction-sharded && node test-plan.mjs   # 22/22
```

## 进度（2026-11-22 10:5x 起，VP 定顺序：契约+成本 → M3 标定 → 闸门）
| # | 事项 | 状态 | 证据 |
|---|------|------|------|
| ① | 返回值契约 | **已清** | 返回 `{summary,rawOutput,llmStreamCall,provider,model,maxTokens,usage}`；`summary` 为纯文本块数组（基类 :603 会 frameSummary）；证据：test-contract.mjs A 段 6 条 |
| ④ | 成本两笔账 R-c | **已清** | `usage.calls` = 分片数；token 按片累加（未知字段递归求和）；降级时 `wastedCalls` 记下已花的钱；证据：B 段 5 条 + D 段 |
| ② | M3 锚定截取 | **未做** | 只留 `anchorsPresent()` 可验接口，截取策略待真实重放标定 |
| ③ | 多层合并 >2 层 | **未做** | 现在单层；`layerCap` 只做上限判定（VP 定：闸门后再做） |
| ⑤ | 配置键进 schema | **未做** | `shardMaxItems`/`shardMaxShards` 靠 `this.config` 宽松读 |

## 分片按 **token 预算**（不按条数）——VP 2026-11-22 提醒的槽位账
```
按 12 条/片：397 条消息 → 34 片 → 34 次串行 × 中位 176.9s ≈ **100 分钟**单槽占用
按 token 预算：293,845 tokens → 3 片 → 串行上界 **530.7s**（≈8.8 分钟）
额外 prompt 开销：2×(tools 10,097 + system 2,169) = 24,532 tok（占输入 8.3%）
⇒ 结论：分片**不必然更快**，必须用「片数 × 中位时长」这账来约束片数；片数由窗口算，不由条数拍
```

## 输入指纹（R1 第一步，VP 2026-11-22 批）
```
问题：compaction/start 只有 {compactionId, turn}，**输入没落盘** ⇒ 事后无法回答"那次压缩发了什么"
      ⇒ 只能给 -27% 这种粗结论（reports/r1-replay-basis-20261122.md）
做法：不给上游事件加字段（上游 908 文件 chattr +i，且加在 compaction/start 没人读）
      另发一条 compaction/sharded 事件 kind="input"：{count, estTokens, hash(sha256 前16), roles}
判据：失败时能凭 hash 验证"重放输入是否同一次" —— 注意边界：hash 只能**验证一致**，不能**重建内容**
```

## 测试
```bash
node test-plan.mjs        # 22/22  （切点平衡/结构契约/合并不变量/层数/锚定）
node test-contract.mjs    # 23/23  （返回契约/成本两笔账/单片等价/降级留痕/超限报错）
node test-cost.mjs        # 20/20  （槽位占用账/按 token vs 按条数/边界）
node test-fingerprint.mjs # 11/11  （输入指纹：自洽/同输入同 hash/改一字节变/边界）
```

## 落地（不在本目录执行）
```
① 复制到 ~/.dsh-02/profiles/web/plugins/dsh-compaction-sharded.js（含 plan.mjs 同目录）
② cordis.patch.yml：id 保持 compaction-basic，只改 name → ./plugins/dsh-compaction-sharded.js
③ python3 tools/dsh-plugin-gate.py <目录> ④ bash tools/dsh-config-apply.sh <cfg>
⑤ 真实重放（陈正与 251,416 tokens 那份）跑 A1~A6
```
