# COG TR3 换型判定（nomic → bge-m3 · 陈小九 · 2026-10-03 定稿 20:0x）

> 范围：唯一变量 = 嵌入引擎（nomic-embed-text → bge-m3，本地 OLLAMA，总裁 16:5x 批）。
> **边界注（评审批注 #11 落实，2026-10-06）**：config-only 换模型适用于**新写入与新嵌入**；**存量向量**（旧模型写入的 vec）与新模型不可比 —— 换型后必须重嵌入，或由 store 行 `embedModel`/`embedDim` 标签检出并 `skip(reason=model_mismatch)`。本判定表只覆盖换型后重新写入的黄金集 store，不含换型前存量行。
> 黄金集 A/B（5+3）、Q1 网格 15 行（topK 3 档 × 阈值 5 档）、harness 与 TR2 完全同一套。
> **有效轮 = 三轮中「OLLAMA 空闲窗」一轮**（run1/run2 混入 27B 并发流量，200ms 硬顶 timeout 伪影，仅作对照留档）。

## 一、有效轮结果（RESULT-golden-tr3-final.json，全表零 timeout：A 0/75、B 0/45）
| topK | thr | A | B |
|---|---|---|---|
| 4 | 0.55 / 0.65 | **5/5** | 0/3（全 no_hit 已评估） |
| 4 | 0.7 | 4/5（A3 掉） | 0/3 |
| 4 | 0.8 | 1/5（A4） | 0/3 |
| 8/16 | 0.55–0.65 | 5/5（同 4 档） | 0/3 |
- **最优：topK=4 / thr=0.65 → A=5/5、B=0**（nomic 同期 0.65 档仅 A=2/5 → R-COG-02 的「嵌入模型天花板」根因消除）
- B 硬门：15 行 × 3 样本 = **45/45 no_hit（已评估真阴性）**，QA 席 #7 的前置条件满足
- QA 席 #7 另两项核查处已采纳：首轮 8/16 A「反降」= timeout 伪影（空闲轮 8/16@0.55–0.65 = A=5/5），「裁剪行为」结论撤销；「12 组合」= 15 行（勘误已落）

## 二、如实约束（并发延迟，非质量）
本机 OLLAMA 单队列同时服务 27B 会话 + bge-m3 嵌入，争用窗口下 200ms 检索硬顶（TR2 R-COG-15 冻结参数）被击穿 → A/B 行 timeout（B timeout 记 no-inject，方向=低报，QA 席 #7 已抓）。空闲窗实测 A 全中/零 timeout ⇒ **质量已证，延迟是运维约束**：建议 OLLAMA parallel/调度参数调优或硬顶复审 = 需总裁批的**新 TD**（不属本 TR 范围）。

## 三、判定
- **R-COG-02：⏳ → ✅**（A=5/5 @0.65，B 硬门 45/45 已评估验证）
- 16 条 R-COG 恢复 **16✅**，**待总裁在 8300 评审台逐条闭环 + 最终裁决**

## 四、配置（单次写入，已完成）
`config/cognition.json`：`embedModel: nomic-embed-text → bge-m3`。topK=4、scoreThreshold=0.65 经三轮网格重选**同为最优**，未动。

## 五、报件口径（需求席 #4/#5 采纳）
「未解约束清单（带到期日）」：本 TR 质量判据 A/B 双达标，**无质量域未解约束**；遗留 2 条，逐条带到期日：

| # | 未解约束 | 现状 / 证据 | 归属 | 到期日 |
|---|----------|-------------|------|--------|
| U1 | 并发延迟：OLLAMA 单队列同时服务 27B 与 bge-m3，争用窗击穿 200ms 检索硬顶（B 行 timeout 记低报） | §二；空闲窗 A=5/5 零 timeout，争用窗为伪影 | 运维 TD：OLLAMA parallel/调度调优或 200ms 硬顶复审（§二 已标「需总裁批的新 TD」） | 到期日=2026-12-04 |
| U2 | 召回未中降级契约落地缺口：① streak 口径 A（进程内，重启归零、跨进程不合并）vs B（持久化）未定；② 生产挂点未生效（`grep -rn "cognition" /home/cx/.dsh-02/profiles/` = 0）；③ 字面「未找到相关约束」未落（现 hint 文案为「认知层召回不足，建议决策层不依赖记忆注入」） | `docs/cog/DEGRADE-CONTRACT.md` §6.1/§6.2/§3 A5；需求侧 R-COG-19（2026-11-20 已入 `docs/ipd/TR1/02-需求分析.md` V1.2） | 口径 A/B = VP 裁决；挂点与文案 = 开发席；需求正文 = 架构席（已落） | 到期日=2026-12-04 |

> 2026-11-20 架构席按 TSK-DEL-0145 补记：原句「到期日=调度调优落地日，TD 批准后填」无日期，验收判据要求 `到期日=` 后为真实日期，故改为上表；到期日为架构席提案值，VP 确认后锁定，到期未落地则该约束在 TR3 结案前不得关闭。

## 六、证据指纹（QA 席 #8 采纳；RESULT/判定件入仓，log 按仓 gitignore 存盘纪律留工作树、sha256 落档于此）
```
973be74c969ec25f94810095f9d9b33fefa3e6647860a84c8d4e9f65082e1424  RESULT-golden-tr3-final.json
e4a7a312cc082654dfe34217b1f4f95f50bb838edf81c4dc99e11b04e91306d6  RESULT-golden-tr3-run1-contended.json
ffc3dc7e6e5da72d1dc99992601ce7bc3ea8d7ad5ce819791067ca2673666179  RESULT-golden-tr3-run2-halfcontended.json
71a5aeb23c42d26488a64d792a321ade81eae0e70d4a5c73bfe0019cc8d480ce  run-tr3.log
e1e387d9bf03c9e93dcb716908450e3dc4c9fb73f444c4579460569457ed9675  run-tr3-clean.log
a450499da41f00ad8fccc2a1069e6d9844da837976b21008a1f69a654bcfc428  ../cog-tr2/smoke/smoke-run-9-final.log（TR2 主证据，gitignore 存盘纪律，指纹落档于此+VERDICT-TR2 勘误）
```

## 七、纪律
¥0；黄金集内容零改动；TR2 冻结件仅追加勘误节（原文不动）；提交身份 陈小九 <chenxiaojiu@vcompany.local>。
