#!/usr/bin/env python3
"""把外部评审补充章节插入 Strata 原理与优化报告 HTML（保留原内容与排版风格）。"""
import datetime
import pathlib
import _cli
_cli.parse_args(prog="tools/append-review-to-strata-report.py",
                description="把外部评审补充章节插入 Strata 原理与优化报告 HTML（保留原内容与排版风格）。")

REPORT = pathlib.Path("/mnt/d/work/AI PROGRAME/CURSORT1/Strata_原理与优化报告.html")
TS = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")

TOC_ENTRY = '  <a class="p" href="#review">外部评审补充 · 陈小九</a>\r\n'

SECTION = """
  <!-- ===== 外部评审补充（陈小九）· 追加于 {ts} ===== -->
  <section id="review">
    <h2><span class="num">R</span>外部评审补充（陈小九 · {ts}）</h2>

    <div class="box">
      <p><b>评审方式</b>：§1–§19 逐条与独立实测核对，全部为<b>只读</b>取证 —— 引擎日志
      <code>strata-q2_0.log</code>、<code>/proc/meminfo</code>、<code>/proc/PID/environ</code>、
      <code>nvidia-smi</code>、<code>systemctl</code>、Windows 性能计数器与系统事件日志。</p>
      <p><b>总体判断</b>：主体可信。关键结论我这边都独立复现吻合（见 R1）。以下补充
      <b>1 个正在发生的运行态问题</b>、<b>1 个盲区（宿主侧内存）</b>、<b>4 条小修正</b>。</p>
    </div>

    <h3>R1 独立复核：这些数字我这边对上了</h3>
    <table>
      <tr><th>报告中的数据/结论</th><th>独立实测</th><th>判定</th></tr>
      <tr><td>显存 21300 / 24564 MiB，空闲 2900</td><td>21194 / 24564 MiB，空闲 2945</td><td>✅ 吻合</td></tr>
      <tr><td>KV 流式 3.09 GiB（pinned），32768 of 262144 cells</td><td>引擎日志逐字一致</td><td>✅ 吻合</td></tr>
      <tr><td>专家缓存 9890 槽 = 12.73 GiB</td><td>12.73 GiB（0.75&nbsp;GiB/1000 槽）</td><td>✅ 吻合</td></tr>
      <tr><td>单序列 FIFO，无并发吞吐（聚合锁 ~115–120 tok/s）</td><td>同 prompt 并发 2 路各自 100% 复用但墙钟串行；聚合吞吐同上量级</td><td>✅ 吻合</td></tr>
      <tr><td>swap = <code>/dev/sdc</code> 48 GiB（pri −2），<code>/swapfile</code> 已退休</td><td><code>/proc/swaps</code>：50331648 KB，Used 3.6 MB，pri −2；<code>/swapfile</code> 不存在；<code>swapfile-activate.service</code> disabled</td><td>✅ 完全吻合</td></tr>
      <tr><td>Strata 由 <code>strata.service</code> 管理（§14.3）</td><td><code>/etc/systemd/system/strata.service</code> + <code>10-oom-protect.conf</code> + <code>20-headroom.conf</code> 均在</td><td>✅ 吻合（我先前只查了 user 级，误判为手工启动，已更正）</td></tr>
      <tr><td>判据端点 <code>/v1/status</code>（cache_n / concurrency）</td><td>实测 <b>HTTP 200</b> 存在；但 <code>server.py --help</code> 未列出该端点</td><td>✅ 存在，建议注明「未文档化」</td></tr>
      <tr><td>Shmem 26.90 GiB「就是那块 pinned 专家」</td><td>本机 <code>Shmem</code> 25.7 GiB、<code>Mapped</code> 26.2 GiB、<code>Mlocked</code> 0 —— 说明它是 memfd/mmap 支撑的共享区，<b>不是 mlock 锁页</b></td><td>⚠️ 结论对，机理建议补一句</td></tr>
    </table>

    <h3>R2 立即要修：当前实例正在<b>降级</b>（非满驻留）</h3>
    <div class="box bad">
      <p>此刻 <code>systemctl is-active strata</code> = <b>inactive</b>，而 8080 上跑着的是<b>手工启动</b>
      （<code>sh run-q2_0.sh</code>）的实例 —— 它<b>没有继承 drop-in 的
      <code>STRATA_RESIDENT_HEADROOM_GIB=2.5</code></b>，因此引擎退回默认 headroom=4，驻留预算被压缩。</p>
    </div>
    <pre><code># 进程环境（/proc/PID/environ）
pid 7795 / 7805: STRATA_RESIDENT_HEADROOM_GIB —— 未设置（→ 引擎默认 4）

# 引擎日志（同一次启动）
FileExpertSource: RAM room for the complement: 17.24 GiB (21.49 GiB available minus 4 GiB headroom and a 0.25 GiB margin)
strata generate: WARNING: the whole resident RAM mode does not fit (... exceeds available RAM (21.49 GiB) minus the 4 GiB safety headroom)
strata serve: resident RAM: 17.24 GiB of experts in RAM, 2599 exchanged with the VRAM tier, 1441 blob reads from the file
FileExpertSource: 2055 of the prompt path's 2983 lendable slots keep their experts in RAM too
                  (the others are read from the file when lent: not enough RAM for them)</code></pre>
    <p>对照 §18.4 的三态表，这属于「<b>部分/降级</b>」档（预计冷 prefill 743–946 tok/s，而非满驻留的 2459 tok/s）。</p>
    <div class="box warn">
      <p><b>修法</b>：把实例交回 systemd —— <code>systemctl start strata</code>（会中断 8080 约 1 分钟），
      重启即拿到 drop-in 的 headroom=2.5 与 2983/2983；若必须手工启动，需显式带上
      <code>STRATA_RESIDENT_HEADROOM_GIB=2.5</code>。</p>
      <p><b>建议</b>：把这一条并入 §15 踩坑清单 —— 「<b>不经 systemd 启动 ⇒ 丢 drop-in ⇒ headroom 回默认 4 ⇒ 静默降级</b>」，
      并配一条开机自检（§19.3 的第 ③ 条建议正好可以承载它）。</p>
    </div>

    <h3>R3 盲区：宿主侧内存预算（本次报告完全未覆盖的一面）</h3>
    <p class="note">本报告全程是 guest 视角。但本机是 WSL2：guest 的「物理内存」由 Windows 供给，
    guest 侧的余量、驻留与 swap 决策，最终都要在宿主侧结账。</p>

    <h3>R3.1 宿主侧实测（2026-10-06 17:00 前后，Strata 运行中）</h3>
    <table>
      <tr><th>项目</th><th class="num">实测</th><th>说明</th></tr>
      <tr><td><code>vmmemWSL</code> 常驻（Working Set）</td><td class="num">34.3 GB</td><td>与 guest 的 <code>MemTotal</code> 35.2 GiB 基本 1:1</td></tr>
      <tr><td><code>vmmemWSL</code> 提交（Page File Bytes）</td><td class="num">54.6 GB</td><td>峰值 56.2 GB；超出 guest RAM 的部分是 VHDX 映射 / 设备结构 / 已标记可换出的页</td></tr>
      <tr><td>宿主物理内存</td><td class="num">63.7 GB（空闲 4.3）</td><td>另一时刻空闲 5.0 GB</td></tr>
      <tr><td>宿主提交（虚拟内存口径）</td><td class="num">88.0 / 90.6 GB = <b>97.1%</b></td><td>上限 = 63.7 GB RAM + 27.5 GB 页面文件</td></tr>
      <tr><td>宿主页面文件</td><td class="num">上限 <b>32 GB</b>（固定）</td><td>分配 27.5 GB，<b>峰值已用 25.4 GB</b>；C: 尚余 112 GB 但最大值被钉死</td></tr>
      <tr><td>Resource-Exhaustion 2004 事件</td><td class="num">11:58–12:06 密集</td><td>报 <code>vmmemWSL</code> 54.8 / 56.5 / 56.9 / 65.0 / 66.5 GB</td></tr>
    </table>

    <h3>R3.2 宿主侧的失败形态（与 guest 完全不同，报告未提）</h3>
    <table>
      <tr><th>现象</th><th>机制</th><th>证据</th></tr>
      <tr><td>VM 消失且<b>无 panic dump</b>（10-06 01:45、02:03 等）</td><td>宿主内存压力 → VM 被终止，guest 来不及 panic</td><td>无 <code>kernel-panic-*.txt</code>；2004 事件；6008 / 41</td></tr>
      <tr><td>Kernel-Power 41 且 <code>BugcheckCode=0</code>（近 120 天 13 次）</td><td>换页风暴 → 系统无响应 → 强制复位</td><td>41 台账（含 2026-08-24 一晚 7 次）</td></tr>
      <tr><td><code>0x9F</code> ×2、<code>0x133</code> ×1 蓝屏</td><td>卡死导致驱动电源状态 / DPC 超时</td><td>BugCheck 1001</td></tr>
    </table>
    <div class="box">
      <p>注意第 1 行：<b>并非所有「WSL 突然消失」都是 MCE</b>。本机另有 11 次真实的 CPU MCE panic
      （Bank 0 / UC+PCC，另有独立报告），两者是<b>两条独立根因</b>，排查时不要互相代入。</p>
    </div>

    <h3>R3.3 对 §13.2 与 §16 两条建议的限定（重要）</h3>
    <div class="box warn">
      <p><b>§13.2</b> 建议把 <code>--conversation-cache-mib</code> 抬到 24–32 GiB 换 4–5 路；
      <b>§16</b> 建议把 headroom 压到 2.5 GiB（报告自认「只剩 0.02 GiB 余量」）。
      这两条在 guest 侧成立，但在<b>宿主侧都是加压</b>：现状已是提交 97.1%、页面文件峰值 25.4/32 GB、空闲物理 4.3 GB。</p>
      <p><b>建议写法</b>：把「宿主侧余量」作为与 MemAvailable <b>并列的第二约束</b>写进 §16，
      例如：<code>宿主要求：vmmemWSL 提交 + 宿主已提交 &lt; 提交上限 × 0.9，且页面文件余量 &gt; 8 GB</code>；
      并在 §13.2 的抬升建议后加一句「每次抬升需同步核对宿主提交率」。</p>
    </div>

    <h3>R3.4 §17「swap 对专家驻留正相关」需要加跨层限定</h3>
    <div class="box warn">
      <p>该结论<b>只在 guest 内部成立</b>：冷匿名页留在 swap → 不占 RAM → <code>MemAvailable</code> 上升 →
      引擎拿到更大的驻留预算。但对宿主，方向是<b>相反</b>的：guest 预算越大，
      <code>vmmemWSL</code> 常驻越高（实测已达 34.3 GB）；而 guest 的 swap 本身就是宿主 H 盘上的
      <code>swap.vhdx</code>，换页 I/O 记在宿主账上。</p>
      <p><b>建议措辞</b>：「swap 对 <b>guest 驻留</b>为正相关，对 <b>宿主内存无缓解作用</b>，
      且会推高宿主常驻与 I/O。本机 48 GiB swap 实测用量 &lt; 4 MB，对宿主属<b>负资产</b>，
      不要据此建议加大 swap。」</p>
    </div>

    <h3>R4 四条小修正</h3>
    <table>
      <tr><th>#</th><th>位置</th><th>问题</th><th>建议</th></tr>
      <tr><td>1</td><td>§8 局限</td><td>写「pinned 常驻专家 <b>18.91 GiB</b> 不可回收」，而 §16/§18 写 <b>22.75 GiB</b></td><td>加注：18.91 GiB 是「非显存专家的补集」，22.75 GiB = 18.91 + 3.84（2983 可借出槽 × 1.3183 MiB）</td></tr>
      <tr><td>2</td><td>§16 判据表</td><td>只给了 headroom=4 / 2.5 两档</td><td>加第三行：「不经 systemd 手工启动 → 丢 drop-in → 默认 4 → 静默降级」（R2 的实测案例）</td></tr>
      <tr><td>3</td><td>§17.1</td><td>把「WARNING 里 2 GiB vs drop-in 2.5」列为未解矛盾</td><td>可直接结案：以 <code>RAM room for the complement</code> 行为准，WARNING 文案里的常量不参与预算</td></tr>
      <tr><td>4</td><td>§19.3 自检建议 ③</td><td>开机自检只覆盖 guest 侧（驻留 / blob 读）</td><td>补宿主侧项：<code>vmmemWSL</code> 提交、宿主提交率（&gt;90% 告警）、页面文件余量</td></tr>
    </table>

    <h3>R5 我这边可直接配套的工具与证据</h3>
    <ul>
      <li><b>30 秒粒度崩溃取证采样器</b>（systemd 定时器，已在运行）：
      每 30 秒记录 CPU/GPU 温度·频率·功耗·显存、WSL 可用/页缓存/换出、宿主空闲/提交、
      <b>以及 <code>PROCTHROTTLEMAX</code> 档位是否被改动</b>；日志
      <code>H:\\runbook\\mce-forensics\\forensics.log</code>。用途：MCE 平均 1 次 / 44 小时运行，
      15 分钟粒度的台账抓不到「死前曲线」。</li>
      <li><b>宿主内存与 MCE 台账</b>：<code>H:\\evidence-cpu-mce\\</code>（11 次 MCE 报修材料）、
      <code>H:\\runbook\\CPU-MCE-定位报告-2026-10-06.md</code>（签名解码 / 触发画像 / 排除清单）。</li>
      <li><b>性能与内存对照脚本</b>：<code>tools/strata-ctx-compare.sh</code>
      （实测 256K → 192K 仅省 0.77 GiB KV：3.09 → 2.32 GiB）、
      <code>tools/strata-smoke-test.py</code>（延迟/吞吐/前缀复用基线）。</li>
    </ul>

    <h3>R6 建议的下一步（按性价比）</h3>
    <ol>
      <li><b>把 Strata 交回 systemd</b>，恢复 2983/2983 满驻留（修 R2 的降级）。</li>
      <li><b>把宿主侧内存纳入同一套判据</b>：页面文件上限 32 GB → 48–64 GB（C: 余 112 GB），
      或 <code>.wslconfig</code> 降 <code>memory=36GB</code> → 28–32 GB 并加
      <code>autoMemoryReclaim=gradual</code>。</li>
      <li>在报告里为 §13.2 / §16 / §17 补上跨层限定（R3.3 / R3.4）。</li>
      <li>把 R4 的四条修正并入正文。</li>
    </ol>

    <p class="note">本节由外部 Agent（陈小九）追加，未改动原文任何内容；如需删除，移除
    <code>&lt;section id="review"&gt;</code> 整节与 TOC 中对应链接即可。原始版本备份为
    <code>Strata_原理与优化报告.html.bak-YYYYmmdd-HHMM</code>。</p>
  </section>
""".format(ts=TS)

with open(REPORT, encoding="utf-8", newline="") as fh:
    html = fh.read()
if 'id="review"' in html:
    raise SystemExit("已存在 review 章节，未重复插入")

assert "</nav>" in html and "<footer>" in html, "结构不符合预期"
html = html.replace("</nav>", TOC_ENTRY + "</nav>", 1)
html = html.replace("<footer>", SECTION.replace("\n", "\r\n") + "\r\n<footer>", 1)
with open(REPORT, "w", encoding="utf-8", newline="") as fh:
    fh.write(html)
with open(REPORT, encoding="utf-8", newline="") as fh:
    chk = fh.read()
assert 'id="review"' in chk and 'href="#review"' in chk, "插入后自检失败"
print(f"✅ 已插入（章节 {len(SECTION)} 字符）；文件 → {len(chk.encode('utf-8'))} bytes；"
      f"CRLF={chk.count(chr(13)+chr(10))}；TOC 链接={chk.count('href=\"#review\"')}，section={chk.count('id=\"review\"')}")
