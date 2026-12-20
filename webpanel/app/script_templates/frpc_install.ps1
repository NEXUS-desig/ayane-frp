# 绫音FRP Windows 一条命令安装
$ErrorActionPreference = "Stop"
$Dir = Join-Path $env:ProgramData "CloudFRP"
New-Item -ItemType Directory -Force -Path $Dir | Out-Null
$Conf = @'
@@TOML@@
'@
Set-Content -Path (Join-Path $Dir "frpc.toml") -Value $Conf -Encoding UTF8

$Exe = Join-Path $Dir "frpc.exe"
if (-not (Test-Path $Exe)) {
  $Ver = "0.61.0"
  $Zip = "https://github.com/fatedier/frp/releases/download/v$Ver/frp_${Ver}_windows_amd64.zip"
  $Mirrors = @("https://ghfast.top/$Zip", "https://ghproxy.net/$Zip", "https://gh-proxy.com/$Zip", $Zip)
  $TmpZip = Join-Path $env:TEMP "frp-windows.zip"
  $Ok = $false
  foreach ($M in $Mirrors) {
    try {
      Invoke-WebRequest -Uri $M -OutFile $TmpZip -UseBasicParsing -TimeoutSec 180
      Expand-Archive -Path $TmpZip -DestinationPath $Dir -Force
      $Found = Get-ChildItem -Path $Dir -Recurse -Filter frpc.exe | Select-Object -First 1
      if ($Found) { Move-Item -Force $Found.FullName $Exe; $Ok = $true; break }
    } catch { }
  }
  if (-not $Ok) { throw "frpc.exe 下载失败，请手动下载 frp_${Ver}_windows_amd64.zip，把 frpc.exe 放到 $Dir" }
}

$Args = '-c "' + (Join-Path $Dir "frpc.toml") + '"'
Get-Process frpc -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
try {
  $Action = New-ScheduledTaskAction -Execute $Exe -Argument $Args
  $Trigger = New-ScheduledTaskTrigger -AtLogOn
  Register-ScheduledTask -TaskName "CloudFRP-Tunnel" -Action $Action -Trigger $Trigger -RunLevel Highest -Force | Out-Null
  $Note = "已注册登录自启任务 CloudFRP-Tunnel"
} catch {
  $Note = "未能注册计划任务（请以管理员身份运行）"
}
Start-Process -FilePath $Exe -ArgumentList $Args -WindowStyle Hidden
Write-Host "完成：frpc 已启动。$Note" -ForegroundColor Green
Write-Host "配置文件：$(Join-Path $Dir 'frpc.toml')"
