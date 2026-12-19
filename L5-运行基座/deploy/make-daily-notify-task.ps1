$ErrorActionPreference='Continue'
$tn='WSL-Stability-Daily-Notify'
$tr='powershell.exe -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File C:\Users\chenx\Downloads\wsl-daily-notify.ps1'
Write-Output '--- 清理测试任务 ---'
schtasks /Delete /TN 'WSL-Stability-Toast-Test' /F 2>&1 | Select-Object -Last 1
Write-Output '--- 删除同名旧任务 ---'
schtasks /Delete /TN $tn /F 2>&1 | Select-Object -Last 1
Write-Output '--- 创建每日 09:02 交互式通知任务 ---'
schtasks /Create /TN $tn /TR $tr /SC DAILY /ST 09:02 /IT /F 2>&1 | Select-Object -Last 2
Write-Output '--- 立即测试运行（应弹气泡）---'
schtasks /Run /TN $tn 2>&1 | Select-Object -Last 1
Start-Sleep -Seconds 6
Write-Output '--- 通知日志 ---'
if (Test-Path 'C:\Users\chenx\Downloads\wsl-daily-notify.log') { Get-Content 'C:\Users\chenx\Downloads\wsl-daily-notify.log' -Tail 3 -Encoding UTF8 }
