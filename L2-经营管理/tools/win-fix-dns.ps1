# win-fix-dns.ps1 — 修复并固化 Windows DNS（防隧道软件把 DNS 改空）
#
# 背景（2026-11-02）：
#   以太网卡的 IPv4 DNS 为空、只剩不可达的 IPv6 站点本地 DNS（fec0:0:0:ffff::1..3）；
#   WireGuard 虚拟网卡 ecs2-cursor 把 DNS 配到自己身上（1.1.1.1）；
#   隧道不通 → 系统解析全部超时 → DSH 桌面版报 "DeepSeek Messages transport failed"。
#
# 用法（需管理员）：
#   powershell -ExecutionPolicy Bypass -File C:\Users\chenx\bin\win-fix-dns.ps1
#   powershell -ExecutionPolicy Bypass -File ... -Quiet    # 供计划任务调用，不交互

param(
  [string[]]$Servers = @('223.5.5.5', '119.29.29.29'),
  [string]$TestHost = 'api.deepseek.com',
  [switch]$Quiet
)

$ErrorActionPreference = 'Continue'
function Say($m) { if (-not $Quiet) { Write-Host $m } }

# 1. 选物理在用网卡：Status=Up，且描述不是 WireGuard / TAP / Virtual
$cands = Get-NetAdapter | Where-Object {
  $_.Status -eq 'Up' -and
  $_.InterfaceDescription -notmatch 'WireGuard|TAP|Tap|Virtual|Loopback|Hyper-V' -and
  $_.Name -notmatch 'ecs2|vEthernet|WSL'
}
if (-not $cands) { Say "!! 没找到在用的物理网卡，退出"; exit 1 }

foreach ($a in $cands) {
  Say ("== 网卡: {0} (ifIndex {1}, {2})" -f $a.Name, $a.ifIndex, $a.InterfaceDescription)
  # 2. 设 IPv4 DNS
  Set-DnsClientServerAddress -InterfaceIndex $a.ifIndex -ServerAddresses $Servers -ErrorAction SilentlyContinue
  # 3. 清掉不可达的 IPv6 DNS（回到 DHCP/自动）
  $v6 = (Get-DnsClientServerAddress -InterfaceIndex $a.ifIndex -AddressFamily IPv6).ServerAddresses
  if ($v6 -and ($v6 -match 'fec0:')) {
    Set-DnsClientServerAddress -InterfaceIndex $a.ifIndex -ResetServerAddresses -ErrorAction SilentlyContinue
    Say "   已清空不可达的 IPv6 DNS: $($v6 -join ',')"
  }
  $now4 = (Get-DnsClientServerAddress -InterfaceIndex $a.ifIndex -AddressFamily IPv4).ServerAddresses
  Say ("   IPv4 DNS 现在: {0}" -f ($now4 -join ','))
}

# 4. 刷缓存
ipconfig /flushdns | Out-Null

# 5. 自检
try {
  $r = Resolve-DnsName $TestHost -Type A -ErrorAction Stop | Where-Object { $_.IPAddress } | Select-Object -First 1
  Say ("== 解析自检: {0} → {1}" -f $TestHost, $r.IPAddress)
  if (-not $Quiet) {
    $code = (curl.exe -s -o NUL -w "%{http_code}" --max-time 15 "https://$TestHost/v1/models" 2>$null)
    Say ("== HTTPS 自检: HTTP {0}（401 = 链路通）" -f $code)
  }
  exit 0
} catch {
  Say ("!! 解析仍失败: " + $_.Exception.Message)
  exit 2
}
