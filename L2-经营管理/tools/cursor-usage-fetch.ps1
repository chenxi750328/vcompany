<#
  cursor-usage-fetch.ps1 —— 自动从已登录的 Chrome 导出 Cursor 官方用量 CSV

  全程本地：只做 UI 自动化和文件搬运，不调模型、不消耗 token。

  流程：
    1. 扫所有 Chrome 窗口，找含 "Usage" 标签的那个
    2. 选中该标签；若地址栏不是用量页，导航到用量页
    3. 轮询等 Export CSV 按钮出现（最多 20 秒）
    4. 点它；然后同时等「另存为」对话框 和 新下载文件（谁先到用谁）
    5. 归档到 C:\home\cx\dptest\cursor-usage-inbox\

  失败退出码 1，只写日志，不影响其它任务。
#>
param(
  [int]$MaxAgeHours = 6,
  [string]$OutDir = "C:\home\cx\dptest\cursor-usage-inbox",
  [string]$LogFile = "C:\home\cx\dptest\cursor-usage-inbox\fetch.log",
  [string]$UsageUrl = "https://cursor.com/dashboard/usage"
)

$ErrorActionPreference = "Continue"
New-Item -ItemType Directory -Path $OutDir -Force | Out-Null
function Log($m) {
  $line = "{0}  {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $m
  [System.IO.File]::AppendAllText($LogFile, $line + "`r`n", [System.Text.Encoding]::UTF8)
  Write-Output $line
}

Log "=== start ==="

# 0) 已有较新的 CSV 就跳过
$recent = Get-ChildItem $OutDir -Filter "*.csv" -ErrorAction SilentlyContinue |
          Where-Object { $_.LastWriteTime -gt (Get-Date).AddHours(-$MaxAgeHours) }
if ($recent) { Log ("skip: got {0} within {1}h" -f $recent[0].Name, $MaxAgeHours); exit 0 }

Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type -AssemblyName System.Windows.Forms
Add-Type @"
using System;
using System.Runtime.InteropServices;
using System.Text;
public class CU2 {
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int c);
  [DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr h);
  [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
  [DllImport("user32.dll")] public static extern void mouse_event(uint f, uint dx, uint dy, uint d, IntPtr e);
  [DllImport("user32.dll")] public static extern bool EnumWindows(EnumProc cb, IntPtr p);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetWindowTextW(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] public static extern int GetClassNameW(IntPtr h, StringBuilder s, int n);
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  public delegate bool EnumProc(IntPtr h, IntPtr p);
  public static System.Collections.Generic.List<string> All() {
    var l = new System.Collections.Generic.List<string>();
    EnumWindows((h,p) => {
      var t = new StringBuilder(512); GetWindowTextW(h,t,512);
      var c = new StringBuilder(128); GetClassNameW(h,c,128);
      if (t.Length > 0) l.Add(h.ToInt64() + "|" + c.ToString() + "|" + t.ToString());
      return true;
    }, IntPtr.Zero);
    return l;
  }
  public static void Click(int x, int y) {
    SetCursorPos(x,y); System.Threading.Thread.Sleep(200);
    mouse_event(0x0002,0,0,0,IntPtr.Zero); System.Threading.Thread.Sleep(80);
    mouse_event(0x0004,0,0,0,IntPtr.Zero);
  }
}
"@

function Find-Tab($hwnd, $pattern) {
  $root = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
  if (-not $root) { return $null }
  $cond = New-Object System.Windows.Automation.PropertyCondition(
    [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
    [System.Windows.Automation.ControlType]::TabItem)
  foreach ($t in $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond)) {
    if ($t.Current.Name -match $pattern) { return $t }
  }
  return $null
}

function Find-Button($hwnd, $pattern) {
  $root = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
  if (-not $root) { return $null }
  $cond = New-Object System.Windows.Automation.PropertyCondition(
    [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
    [System.Windows.Automation.ControlType]::Button)
  foreach ($b in $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond)) {
    if ($b.Current.Name -match $pattern -and $b.Current.BoundingRectangle.Width -gt 10) { return $b }
  }
  return $null
}

# 1) 找含 Usage 标签的 Chrome 窗口
$target = $null
foreach ($w in [CU2]::All()) {
  $p = $w -split '\|', 3
  if ($p[1] -ne 'Chrome_WidgetWin_1') { continue }
  $h = [IntPtr][int64]$p[0]
  if (Find-Tab $h '^Usage') { $target = $h; Log ("win {0} has Usage tab" -f $p[2]); break }
}
if (-not $target) { Log "no window with Usage tab"; exit 1 }

# 2) 激活 + 选中标签
[CU2]::ShowWindow($target, 3) | Out-Null
[CU2]::BringWindowToTop($target) | Out-Null
[CU2]::SetForegroundWindow($target) | Out-Null
Start-Sleep -Milliseconds 1000
$tab = Find-Tab $target '^Usage'
if ($tab) { $tab.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern).Select(); Log "tab selected" }
Start-Sleep -Seconds 3

# 2b) 选一个确定的区间：优先 MTD（当月至今），保证导出的是当月数据
#     页面上有 1d/7d/30d/MTD/Last month 这些预设按钮，点 MTD 不会像改 URL 那样把页面卡死
$preset = $null
$root2 = [System.Windows.Automation.AutomationElement]::FromHandle($target)
if ($root2) {
  $btnCond2 = New-Object System.Windows.Automation.PropertyCondition(
    [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
    [System.Windows.Automation.AutomationElement]::ControlTypeProperty.DefaultValue)
}
$preset = Find-Button $target 'Month-to-date'
if ($preset) {
  [CU2]::SetForegroundWindow($target) | Out-Null
  Start-Sleep -Milliseconds 400
  $pr = $preset.Current.BoundingRectangle
  [CU2]::Click([int]($pr.X + $pr.Width / 2), [int]($pr.Y + $pr.Height / 2))
  Log "clicked Month-to-date preset"
  Start-Sleep -Seconds 4
} else {
  Log "no Month-to-date preset, keep current range"
}

# 3) 轮询等 Export 按钮（最多 20 秒）；按钮不在就导航到用量页
$export = $null
for ($i = 0; $i -lt 20; $i++) {
  $export = Find-Button $target 'Export'
  if ($export) { break }
  if ($i -eq 6) {
    Log "Export button not found, navigating to usage page"
    [CU2]::SetForegroundWindow($target) | Out-Null
    Start-Sleep -Milliseconds 500
    [System.Windows.Forms.SendKeys]::SendWait('^l')
    Start-Sleep -Milliseconds 500
    [System.Windows.Forms.SendKeys]::SendWait($UsageUrl)
    Start-Sleep -Milliseconds 300
    [System.Windows.Forms.SendKeys]::SendWait('{ENTER}')
  }
  Start-Sleep -Milliseconds 1000
}
if (-not $export) { Log "Export button never appeared"; exit 1 }
Log "Export button found"

# 4) 点 Export
[CU2]::SetForegroundWindow($target) | Out-Null
Start-Sleep -Milliseconds 600
$r = $export.Current.BoundingRectangle
$cx = [int]($r.X + $r.Width / 2); $cy = [int]($r.Y + $r.Height / 2)
Log ("click Export at {0},{1} (rect {2}x{3})" -f $cx, $cy, [int]$r.Width, [int]$r.Height)
[CU2]::Click($cx, $cy)

# 5) 同时等对话框 和 新文件
$done = $false
$seenNew = $null
for ($i = 0; $i -lt 40; $i++) {
  Start-Sleep -Milliseconds 800
  # 对话框
  foreach ($w in [CU2]::All()) {
    $p = $w -split '\|', 3
    if ($p[1] -ne '#32770') { continue }
    if ($p[2] -notmatch '另存为|Save As') { continue }
    Log ("save dialog: {0}" -f $p[2])
    [CU2]::SetForegroundWindow([IntPtr][int64]$p[0]) | Out-Null
    Start-Sleep -Milliseconds 500
    [System.Windows.Forms.SendKeys]::SendWait('{ENTER}')
    Log "pressed ENTER on dialog"
    $done = $true
    break
  }
  if ($done) { break }
  # 新文件（有的设置不弹框直接存）
  foreach ($d in @("D:\Downloads\AI助手", "D:\Downloads", "$env:USERPROFILE\Downloads")) {
    if (-not (Test-Path $d)) { continue }
    $f = Get-ChildItem $d -Filter "usage-*.csv" -ErrorAction SilentlyContinue |
         Where-Object { $_.LastWriteTime -gt (Get-Date).AddMinutes(-2) } |
         Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if ($f) { $seenNew = $f; $done = $true; break }
  }
  if ($done) { break }
}
if (-not $done) { Log "neither dialog nor new file appeared"; exit 1 }
Start-Sleep -Seconds 3

# 6) 等文件真正落地（.crdownload 还在就继续等），最多 90 秒
$mark = (Get-Date).AddSeconds(-150)
$new = $null
for ($i = 0; $i -lt 45; $i++) {
  $cands = @()
  foreach ($d in @("D:\Downloads\AI助手", "D:\Downloads", "$env:USERPROFILE\Downloads")) {
    if (-not (Test-Path $d)) { continue }
    $cands += Get-ChildItem $d -Filter "usage-*.csv" -ErrorAction SilentlyContinue |
              Where-Object { $_.LastWriteTime -gt $mark -and $_.Name -notlike "*.crdownload" }
  }
  $partial = @()
  foreach ($d in @("D:\Downloads\AI助手", "D:\Downloads", "$env:USERPROFILE\Downloads")) {
    if (-not (Test-Path $d)) { continue }
    $partial += Get-ChildItem $d -Filter "*.crdownload" -ErrorAction SilentlyContinue |
                Where-Object { $_.LastWriteTime -gt $mark }
  }
  if ($cands.Count -gt 0 -and $partial.Count -eq 0) {
    $new = $cands | Sort-Object LastWriteTime -Descending | Select-Object -First 1
    break
  }
  Start-Sleep -Seconds 2
}
if (-not $new) { Log "file never landed (waited 90s)"; exit 1 }

# 7) 归档
$dst = Join-Path $OutDir ("usage-{0}.csv" -f (Get-Date -Format "yyyyMMdd-HHmm"))
Move-Item $new.FullName $dst -Force
Log ("archived: {0} ({1:N0} bytes)" -f $dst, (Get-Item $dst).Length)
Log "=== done ==="
exit 0
