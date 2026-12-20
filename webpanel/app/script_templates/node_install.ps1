# 绫音FRP 捐赠节点一键安装（Windows / PowerShell）
# 用法（管理员 PowerShell）：powershell -ExecutionPolicy Bypass -File cloudfrp-node-install.ps1
# 完成：安装 frps、写入配置、注册服务、心跳上报

param(
    [switch]$Uninstall
)

$ErrorActionPreference = "Stop"
try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch { }
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)

$PANEL      = '@@PANEL@@'
$HOSTIP     = '@@HOST@@'
$NODE_NAME  = '@@NAME@@'
$FRPS_PORT  = '@@PORT@@'
$FRPS_TOKEN = '@@TOKEN@@'
$SYS_SPEED  = '@@SPEED@@'
$IPV6_MODE  = '@@IPV6@@'
$FRPS_VHOST_HTTP  = '@@VHOST_HTTP_PORT@@'
$FRPS_VHOST_HTTPS = '@@VHOST_HTTPS_PORT@@'
$NODE_REGION      = '@@REGION@@'
$BANDWIDTH_MBPS_RAW = '@@BANDWIDTH_MBPS@@'
$ADMIN_PORT_RAW   = '@@ADMIN_PORT@@'
$ALLOWED_PORTS    = '@@ALLOWED_PORTS@@'
$EXPIRES_AT       = '@@EXPIRES_AT@@'
$IS_OVERSEAS_RAW  = '@@IS_OVERSEAS@@'
$FRP_VER    = "0.61.0"

$BaseDir    = Join-Path $env:ProgramData "CloudFRP"
$FrpsExe    = Join-Path $BaseDir "frps.exe"
$FrpsToml   = Join-Path $BaseDir "frps.toml"
$EnvFile    = Join-Path $BaseDir "node.env"
$StateDir   = Join-Path $BaseDir "state"
$ClientPy   = Join-Path $BaseDir "node_client.py"
$SvcName    = "CloudFRP-Frps"
$TaskName   = "CloudFRP-Node"
$QosPrefix  = "CloudFRP-"

function Log($m)  { Write-Host "[*] $m" -ForegroundColor Cyan }
function Ok($m)   { Write-Host "[+] $m" -ForegroundColor Green }
function Warn($m) { Write-Host "[!] $m" -ForegroundColor Yellow }

function Assert-Admin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    $pr = New-Object Security.Principal.WindowsPrincipal($id)
    if (-not $pr.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw "请以管理员身份运行 PowerShell 后再执行本脚本"
    }
}

function Get-EnvMap($path) {
    $map = @{}
    if (Test-Path -LiteralPath $path) {
        foreach ($line in (Get-Content -LiteralPath $path -Encoding UTF8 -ErrorAction SilentlyContinue)) {
            if (-not $line -or $line.StartsWith("#")) { continue }
            $idx = $line.IndexOf("=")
            if ($idx -lt 1) { continue }
            $k = $line.Substring(0, $idx).Trim()
            $v = $line.Substring($idx + 1).Trim()
            if ($v.Length -ge 2 -and (($v[0] -eq '"' -and $v[-1] -eq '"') -or ($v[0] -eq "'" -and $v[-1] -eq "'"))) {
                $v = $v.Substring(1, $v.Length - 2)
            }
            $map[$k] = $v
        }
    }
    return $map
}

function Protect-SecretFile($path) {
    # 仅允许 SYSTEM 与 Administrators 读写（使用 SID，避免系统语言差异）
    try {
        & icacls $path /inheritance:r /grant:r '*S-1-5-18:(F)' '*S-1-5-32-544:(F)' | Out-Null
        if ($LASTEXITCODE -ne 0) { Warn "无法收紧 $path 权限，请手动检查 ACL" }
    } catch {
        Warn "无法收紧 $path 权限，请手动检查 ACL"
    }
}

function Test-PortBusy($port) {
    if ($port -le 0) { return $false }
    try {
        return [bool](Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue)
    } catch {
        return $false
    }
}

function Get-PublicIPv4 {
    foreach ($probe in @("https://api.ipify.org", "https://ifconfig.me/ip")) {
        try {
            $v = (Invoke-RestMethod -Uri $probe -TimeoutSec 8).ToString().Trim()
            if ($v) { return $v }
        } catch { }
    }
    return $null
}

function Remove-Cfrp {
    Log "停止并移除绫音FRP 服务..."
    Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue |
        Stop-ScheduledTask -ErrorAction SilentlyContinue
    sc.exe stop $SvcName | Out-Null
    sc.exe delete $SvcName | Out-Null
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
    foreach ($store in @("ActiveStore", "PersistentStore")) {
        Get-NetQosPolicy -PolicyStore $store -ErrorAction SilentlyContinue |
            Where-Object { $_.Name -like "$QosPrefix*" } |
            Remove-NetQosPolicy -PolicyStore $store -Confirm:$false -ErrorAction SilentlyContinue
    }
    # 删除含 Token / 管理凭据的配置文件与节点身份
    Remove-Item -LiteralPath $EnvFile -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $FrpsToml -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $StateDir -Recurse -Force -ErrorAction SilentlyContinue
    Ok "已移除服务、计划任务与本地凭据文件（frps.exe / node_client.py 保留，可手动删除 $BaseDir）"
}

function Parse-VHostPort($label, $value) {
    $text = ([string]$value).Trim()
    if (-not $text -or $text -eq '0') { return 0 }
    $n = 0
    if (-not [int]::TryParse($text, [ref]$n) -or $n -lt 0 -or $n -gt 65535) {
        throw "$label 端口无效：$text（应为 0-65535）"
    }
    return $n
}

function Clean-NodeText($value, $maxLen) {
    $t = ([string]$value).Trim()
    $t = $t -replace "[\r\n\t]", " "
    $t = $t.Replace('"', '').Replace("'", '').Replace('\', '').Replace('$', '').Replace('`', '')
    $t = $t.Trim()
    if ($t.Length -gt $maxLen) { $t = $t.Substring(0, $maxLen) }
    return $t
}

function Parse-NonNegInt($value, $default, $max) {
    $n = 0
    $text = ([string]$value).Trim()
    if (-not $text -or -not [int]::TryParse($text, [ref]$n) -or $n -lt 0) { return $default }
    if ($max -gt 0 -and $n -gt $max) { return $max }
    return $n
}

Assert-Admin

if ($Uninstall) { Remove-Cfrp; exit 0 }

$VhostHttp  = Parse-VHostPort "VHOST HTTP" $FRPS_VHOST_HTTP
$VhostHttps = Parse-VHostPort "VHOST HTTPS" $FRPS_VHOST_HTTPS
$RegionName = Clean-NodeText $NODE_REGION 64
$BandwidthMbpsValue = Parse-NonNegInt $BANDWIDTH_MBPS_RAW 0 1000000
$AdminPortValue = Parse-NonNegInt $ADMIN_PORT_RAW 0 65535
$AllowedPortsValue = Clean-NodeText ($ALLOWED_PORTS -replace '[^0-9,\-]', '') 256
$ExpiresAtValue = Clean-NodeText ($EXPIRES_AT -replace '[^0-9:\+TZ\-\. ]', '') 32
$IsOverseasValue = if (([string]$IS_OVERSEAS_RAW).Trim() -match '^(1|true|yes|on)$') { 1 } else { 0 }
if ($AllowedPortsValue) {
    Log "面板端口策略：允许端口 $AllowedPortsValue（由面板分配与校验，本脚本继续安装）"
}

New-Item -ItemType Directory -Force -Path $BaseDir | Out-Null
# 旧版本「自动开户」遗留：禁用 cfrp_* 本地用户，删除包含密码的账号文件
Get-LocalUser -Name 'cfrp_*' -ErrorAction SilentlyContinue |
    Disable-LocalUser -ErrorAction SilentlyContinue
Remove-Item (Join-Path $BaseDir "panel-account.txt") -Force -ErrorAction SilentlyContinue

# ── 解析节点地址（留空则自动探测） ─────────────────────────────────────────
$useV6 = $false
if ($IPV6_MODE -eq "on") { $useV6 = $true }
elseif ($IPV6_MODE -eq "auto") {
    $v6 = Get-NetIPAddress -AddressFamily IPv6 -ErrorAction SilentlyContinue |
        Where-Object { $_.PrefixOrigin -ne "WellKnown" -and $_.IPAddress -notlike "fe80*" -and $_.IPAddress -ne "::1" }
    if ($v6) { $useV6 = $true }
}

if (-not $HOSTIP) {
    Log "未填写节点地址，自动探测公网 IP（IPv6 优先）..."
    if ($IPV6_MODE -ne "off") {
        foreach ($probe in @("https://api6.ipify.org", "https://v6.ident.me")) {
            try {
                $HOSTIP = (Invoke-RestMethod -Uri $probe -TimeoutSec 8).ToString().Trim()
                if ($HOSTIP) { Log "探测到 IPv6 地址"; break }
            } catch { }
        }
    }
    if (-not $HOSTIP) {
        $HOSTIP = Get-PublicIPv4
    }
}
if (-not $HOSTIP) { Warn "无法探测公网 IP，面板将看不到节点地址；可重跑并手动填写 --host" }

$bindAddr = if ($useV6) { "::" } else { "0.0.0.0" }
Ok "节点地址：$HOSTIP    面板：$PANEL    端口：$FRPS_PORT    bindAddr：$bindAddr"

# ── 下载 frps.exe ──────────────────────────────────────────────────────────
if (-not (Test-Path $FrpsExe)) {
    Log "下载 frps.exe ..."
    $zipUrl = "https://github.com/fatedier/frp/releases/download/v$FRP_VER/frp_${FRP_VER}_windows_amd64.zip"
    $mirrors = @("https://ghfast.top/$zipUrl", "https://ghproxy.net/$zipUrl", "https://gh-proxy.com/$zipUrl", $zipUrl)
    $tmpZip = Join-Path $env:TEMP "frp-windows.zip"
    $ok = $false
    foreach ($m in $mirrors) {
        try {
            Invoke-WebRequest -Uri $m -OutFile $tmpZip -UseBasicParsing -TimeoutSec 180
            $out = Join-Path $env:TEMP ("frpunzip_" + [guid]::NewGuid().ToString("N"))
            Expand-Archive -Path $tmpZip -DestinationPath $out -Force
            $found = Get-ChildItem -Path $out -Recurse -Filter frps.exe | Select-Object -First 1
            if ($found) {
                Copy-Item $found.FullName $FrpsExe -Force
                Remove-Item $out -Recurse -Force -ErrorAction SilentlyContinue
                $ok = $true; break
            }
        } catch { }
    }
    Remove-Item $tmpZip -Force -ErrorAction SilentlyContinue
    if (-not $ok) { throw "frps.exe 下载失败，请手动下载 frp_${FRP_VER}_windows_amd64.zip，把 frps.exe 放到 $BaseDir" }
    Ok "frps.exe 已就绪"
}

# ── 停止旧服务/旧任务（释放端口并避免旧客户端并发心跳） ─────────────────────
$existingTask = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($existingTask) {
    try { $existingTask | Stop-ScheduledTask -ErrorAction SilentlyContinue } catch { }
}
$existingSvc = Get-Service -Name $SvcName -ErrorAction SilentlyContinue
if ($existingSvc) {
    try { sc.exe stop $SvcName 2>$null | Out-Null } catch { }
    for ($i = 0; $i -lt 10; $i++) {
        $svcNow = Get-Service -Name $SvcName -ErrorAction SilentlyContinue
        if (-not $svcNow -or $svcNow.Status -eq "Stopped") { break }
        Start-Sleep -Milliseconds 500
    }
}

# ── 托管 frps：被占用的 vhost 端口不写入配置，避免 frps 绑定失败整体退出 ────
if (Test-PortBusy $FRPS_PORT) {
    Warn "FRPS 端口 $FRPS_PORT 已被其他进程占用，frps 可能无法启动"
}
if ($VhostHttp -gt 0) {
    if ($VhostHttp -eq $FRPS_PORT) {
        Warn "警告：$VhostHttp 与 FRP 端口冲突，已跳过 vhostHTTPPort，HTTP 回源不可用；请更换端口后重跑脚本"
        $VhostHttp = 0
    } elseif (Test-PortBusy $VhostHttp) {
        Warn "警告：$VhostHttp 被占用，已跳过 vhostHTTPPort，HTTP 回源不可用；请释放端口后重跑脚本"
        $VhostHttp = 0
    }
}
if ($VhostHttps -gt 0) {
    if ($VhostHttps -eq $FRPS_PORT) {
        Warn "警告：$VhostHttps 与 FRP 端口冲突，已跳过 vhostHTTPSPort，HTTPS 回源不可用；请更换端口后重跑脚本"
        $VhostHttps = 0
    } elseif ($VhostHttp -gt 0 -and $VhostHttps -eq $VhostHttp) {
        Warn "警告：$VhostHttps 与 vhostHTTPPort 冲突，已跳过 vhostHTTPSPort，HTTPS 回源不可用；请更换端口后重跑脚本"
        $VhostHttps = 0
    } elseif (Test-PortBusy $VhostHttps) {
        Warn "警告：$VhostHttps 被占用，已跳过 vhostHTTPSPort，HTTPS 回源不可用；请释放端口后重跑脚本"
        $VhostHttps = 0
    }
}

# ── frps 管理 API（127.0.0.1 随机端口 + 随机凭据；复用旧 node.env 中的值） ──
$oldEnv = Get-EnvMap $EnvFile
$FrpsAdminPort = 0
if ($oldEnv.ContainsKey("CLOUDFRP_FRPS_ADMIN_PORT")) {
    $tmpPort = 0
    if ([int]::TryParse([string]$oldEnv["CLOUDFRP_FRPS_ADMIN_PORT"], [ref]$tmpPort) -and
        $tmpPort -ge 1 -and $tmpPort -le 65535) {
        $FrpsAdminPort = $tmpPort
    }
}
if ($FrpsAdminPort -le 0) {
    for ($i = 0; $i -lt 200 -and $FrpsAdminPort -le 0; $i++) {
        $cand = Get-Random -Minimum 7400 -Maximum 7600
        if (-not (Test-PortBusy $cand)) { $FrpsAdminPort = $cand }
    }
}
if ($FrpsAdminPort -le 0) { $FrpsAdminPort = 7400 }
$FrpsAdminUser = [string]$oldEnv["CLOUDFRP_FRPS_ADMIN_USER"]
if (-not $FrpsAdminUser) { $FrpsAdminUser = "cf" + (Get-Random -Minimum 1000 -Maximum 10000) }
$FrpsAdminPass = [string]$oldEnv["CLOUDFRP_FRPS_ADMIN_PASS"]
if (-not $FrpsAdminPass) {
    $rngBytes = New-Object byte[] 12
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $rng.GetBytes($rngBytes)
    $rng.Dispose()
    $FrpsAdminPass = -join ($rngBytes | ForEach-Object { $_.ToString("x2") })
}

# ── 写入 frps 配置 ─────────────────────────────────────────────────────────
$tomlLines = @(
    "# Managed-by: cloudfrp-installer",
    "bindAddr = `"$bindAddr`"",
    "bindPort = $FRPS_PORT",
    "auth.token = `"$FRPS_TOKEN`""
)
if ($VhostHttp -gt 0)  { $tomlLines += "vhostHTTPPort = $VhostHttp" }
if ($VhostHttps -gt 0) { $tomlLines += "vhostHTTPSPort = $VhostHttps" }
$tomlLines += @(
    'webServer.addr = "127.0.0.1"',
    "webServer.port = $FrpsAdminPort",
    "webServer.user = `"$FrpsAdminUser`"",
    "webServer.password = `"$FrpsAdminPass`"",
    "transport.maxPoolCount = 1000",
    "transport.tcpMux = true",
    'log.level = "info"',
    "log.maxDays = 3"
)
[System.IO.File]::WriteAllLines($FrpsToml, [string[]]$tomlLines, $Utf8NoBom)
Protect-SecretFile $FrpsToml
Ok "配置已写入 $FrpsToml（管理 API 127.0.0.1:$FrpsAdminPort）"
if ($VhostHttp -gt 0 -or $VhostHttps -gt 0) {
    Ok "已启用域名回源端口：HTTP=$VhostHttp HTTPS=$VhostHttps"
}

# ── 注册并启动服务 ─────────────────────────────────────────────────────────
sc.exe query $SvcName | Out-Null 2>$null
if ($LASTEXITCODE -ne 0) {
    sc.exe create $SvcName binPath= "`"$FrpsExe`" -c `"$FrpsToml`"" start= auto DisplayName= "CloudFRP Node (frps)" | Out-Null
} else {
    # 已存在：确保启动类型为自动
    sc.exe config $SvcName start= auto | Out-Null
}
# 开机自启后异常退出自动拉起（5s / 10s / 30s，之后每 30s 重试）
sc.exe failure $SvcName reset= 86400 actions= restart/5000/restart/10000/restart/30000 | Out-Null
sc.exe stop $SvcName | Out-Null 2>$null
Start-Sleep -Seconds 1
sc.exe start $SvcName | Out-Null
Start-Sleep -Seconds 2
$svc = Get-Service -Name $SvcName -ErrorAction SilentlyContinue
if ($svc -and $svc.Status -ne "Running" -and $IPV6_MODE -eq "auto" -and $bindAddr -eq "::") {
    Warn "IPv6 绑定失败，自动回退 IPv4（bindAddr = 0.0.0.0）"
    $tomlText = [System.IO.File]::ReadAllText($FrpsToml, $Utf8NoBom)
    $tomlText = [regex]::Replace($tomlText, '(?m)^bindAddr = .*$', 'bindAddr = "0.0.0.0"')
    [System.IO.File]::WriteAllText($FrpsToml, $tomlText, $Utf8NoBom)
    sc.exe start $SvcName | Out-Null
    Start-Sleep -Seconds 2
    $svc = Get-Service -Name $SvcName -ErrorAction SilentlyContinue
    $bindAddr = "0.0.0.0"
    # 回退 IPv4 后重新探测 IPv4 地址，避免继续上报已失效的 IPv6 地址
    $newHost = Get-PublicIPv4
    if ($newHost -and $newHost -ne $HOSTIP) {
        Ok "IPv4 回退：更新节点地址 $HOSTIP -> $newHost"
        $HOSTIP = $newHost
    } elseif (-not $newHost) {
        Warn "IPv4 回退后未能探测到 IPv4 地址，节点地址仍为 $HOSTIP，请在面板确认节点地址"
    }
}
if ($svc -and $svc.Status -eq "Running") {
    Ok "frps 服务已注册并启动（$SvcName）"
} else {
    Warn "frps 服务未能启动，请检查 $FrpsToml 与事件日志"
}

# ── 防火墙放行（仅放行实际启用的端口） ─────────────────────────────────────
$fwPorts = @($FRPS_PORT)
if ($VhostHttp -gt 0)  { $fwPorts += $VhostHttp }
if ($VhostHttps -gt 0) { $fwPorts += $VhostHttps }
$fwPorts = $fwPorts | Select-Object -Unique
foreach ($p in $fwPorts) {
    try {
        if (-not (Get-NetFirewallRule -DisplayName "CloudFRP frps $p" -ErrorAction SilentlyContinue)) {
            New-NetFirewallRule -DisplayName "CloudFRP frps $p" -Direction Inbound -Protocol TCP `
                -LocalPort $p -Action Allow | Out-Null
            Ok "已放行防火墙 TCP $p"
        }
    } catch { Warn "防火墙规则写入失败，请手动放行 TCP $p" }
}

# ── 写入心跳客户端环境文件（Token/凭据只进受 ACL 保护的 node.env，不进命令行） ──
New-Item -ItemType Directory -Force -Path $StateDir | Out-Null
$envMap = [ordered]@{
    "CLOUDFRP_PANEL"            = $PANEL
    "CLOUDFRP_HOST"             = [string]$HOSTIP
    "CLOUDFRP_PORT"             = [string]$FRPS_PORT
    "CLOUDFRP_NAME"             = $NODE_NAME
    "CLOUDFRP_DONATED_BY"       = $NODE_NAME
    "CLOUDFRP_TOKEN"            = $FRPS_TOKEN
    "CLOUDFRP_INTERVAL"         = "10"
    "CLOUDFRP_VHOST_HTTP_PORT"  = [string]$VhostHttp
    "CLOUDFRP_VHOST_HTTPS_PORT" = [string]$VhostHttps
    "CLOUDFRP_REGION"           = $RegionName
    "CLOUDFRP_BANDWIDTH_MBPS"   = [string]$BandwidthMbpsValue
    "CLOUDFRP_ADMIN_PORT"       = [string]$AdminPortValue
    "CLOUDFRP_ALLOWED_PORTS"    = $AllowedPortsValue
    "CLOUDFRP_EXPIRES_AT"       = $ExpiresAtValue
    "CLOUDFRP_IS_OVERSEAS"      = [string]$IsOverseasValue
    "CLOUDFRP_MANAGE_FRPS"      = "0"
    "CLOUDFRP_STATE_DIR"        = $StateDir
    "CLOUDFRP_FRPS_ADMIN_PORT"  = [string]$FrpsAdminPort
    "CLOUDFRP_FRPS_ADMIN_USER"  = [string]$FrpsAdminUser
    "CLOUDFRP_FRPS_ADMIN_PASS"  = [string]$FrpsAdminPass
}
$envLines = foreach ($k in $envMap.Keys) { "$k=$($envMap[$k])" }
[System.IO.File]::WriteAllLines($EnvFile, [string[]]$envLines, $Utf8NoBom)
Protect-SecretFile $EnvFile

# ── 心跳客户端（需要 Python） ──────────────────────────────────────────────
$py = (Get-Command python -ErrorAction SilentlyContinue)
if ($py) {
    try {
        # 总是从面板刷新客户端，确保支持 --env-file 与最新修复
        try {
            Invoke-WebRequest -Uri ($PANEL.TrimEnd('/') + "/static/client/node_client.py") -OutFile $ClientPy -UseBasicParsing -TimeoutSec 60
        } catch {
            if (-not (Test-Path $ClientPy)) { throw }
            Warn "刷新节点客户端失败，沿用已有 $ClientPy（可能包含旧版本缺陷）"
        }
        $arg = "-u `"$ClientPy`" --foreground --env-file `"$EnvFile`""
        $action = New-ScheduledTaskAction -Execute $py.Source -Argument $arg -WorkingDirectory $BaseDir
        $trigger = New-ScheduledTaskTrigger -AtStartup
        $settings = New-ScheduledTaskSettingsSet `
            -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
            -ExecutionTimeLimit ([TimeSpan]::Zero) `
            -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)
        $principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
        Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger `
            -Settings $settings -Principal $principal -Force | Out-Null
        Start-ScheduledTask -TaskName $TaskName
        Ok "心跳客户端已注册开机自启（$TaskName，SYSTEM 账户，失败自动重启）"
    } catch {
        Warn "心跳客户端注册失败：$($_.Exception.Message)"
    }
} else {
    Warn "未检测到 Python，frps 已运行但节点不会上报心跳；安装 Python 3.8+ 后重跑本脚本即可"
}

# ── 开机自启项汇总 ─────────────────────────────────────────────────────────
Write-Host ""
Write-Host "================ 开机自启 ================" -ForegroundColor Cyan
$frpsSvc = Get-Service -Name $SvcName -ErrorAction SilentlyContinue
if ($frpsSvc) {
    $startMode = (Get-CimInstance Win32_Service -Filter "Name='$SvcName'" -ErrorAction SilentlyContinue).StartMode
    Write-Host ("  frps 服务：{0}（启动类型 {1}，状态 {2}）" -f $SvcName, $startMode, $frpsSvc.Status)
} else {
    Write-Host "  frps 服务：未注册" -ForegroundColor Yellow
}
$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($task) {
    Write-Host ("  心跳任务：{0}（触发器 {1}，状态 {2}）" -f $TaskName,
        ($task.Triggers | ForEach-Object { $_.CimClass.CimClassName }) -join ',', $task.State)
} else {
    Write-Host "  心跳任务：未注册（未安装 Python 时会有此提示）" -ForegroundColor Yellow
}
$qos = Get-NetQosPolicy -PolicyStore ActiveStore -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -like "$QosPrefix*" }
if ($qos) { Write-Host ("  限速策略：{0}（PersistentStore 已持久化）" -f ($qos.Name -join ', ')) }
Write-Host "=========================================="

Write-Host ""
Write-Host "================ 节点信息 ================" -ForegroundColor Green
Write-Host "面板地址：$PANEL"
Write-Host "节点名称：$NODE_NAME"
Write-Host "节点地址：${HOSTIP}:$FRPS_PORT"
Write-Host "=========================================="
Write-Host ""
Write-Host "卸载：powershell -ExecutionPolicy Bypass -File $PSCommandPath -Uninstall"
