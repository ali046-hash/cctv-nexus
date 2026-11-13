# CCTV NEXUS kurulum betiklerinin ortak işlevleri (install, uninstall, verify, rollback-version).
# Tek başına çalıştırılmaz.

function Say([string]$Text) { Write-Host "[CCTV NEXUS] $Text" }
function Warn([string]$Text) { Write-Host "[CCTV NEXUS] UYARI: $Text" -ForegroundColor Yellow }
function Fail([string]$Text) {
    Write-Host "[CCTV NEXUS] DURDU: $Text" -ForegroundColor Red
    exit 1
}

function Assert-Admin {
    $p = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
    if (-not $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        Fail "Bu betik yönetici olarak açılmış PowerShell'de çalıştırılmalı."
    }
}

# Names of one installation. Instance "" = the live system; e.g. "Test" = a second, separate one.
function Get-CctvNames([string]$Instance, [string]$InstallRoot, [string]$DataRoot) {
    $suffix = if ($Instance) { " $Instance" } else { "" }
    if (-not $InstallRoot) { $InstallRoot = Join-Path $env:ProgramFiles "CCTV NEXUS$suffix" }
    if (-not $DataRoot) { $DataRoot = Join-Path $env:ProgramData "CCTV NEXUS$suffix" }
    $current = Join-Path $InstallRoot "current"
    $config = Join-Path $DataRoot "config"
    return [pscustomobject]@{
        Instance     = $Instance
        Suffix       = $suffix
        SvcMongo     = "CCTVNexus$Instance-MongoDB"
        SvcApp       = "CCTVNexus$Instance-App"
        TaskName     = "CCTV NEXUS$suffix Yedekleme"
        HostSource   = "CCTV NEXUS$suffix Hizmet"
        BackupSource = "CCTV NEXUS$suffix Yedek"
        InstallRoot  = $InstallRoot
        DataRoot     = $DataRoot
        Current      = $current
        Python       = Join-Path $current "runtime\python\python.exe"
        Setup        = Join-Path $current "app\backend\tools\service_setup.py"
        Config       = $config
        EnvFile      = Join-Path $config "app.env"
        MongoCfg     = Join-Path $config "mongod.cfg"
        HostCfg      = Join-Path $config "app-service.conf"
    }
}

# Runs a program; returns its output lines. Stops the script when it fails unless -NoFail.
function Invoke-Native([string]$Exe, [string[]]$Arguments, [switch]$Show, [switch]$NoFail) {
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try { $out = @(& $Exe @Arguments 2>&1 | ForEach-Object { "$_" }) } finally { $ErrorActionPreference = $prev }
    $code = $LASTEXITCODE
    if ($Show -or ($code -ne 0 -and -not $NoFail)) { foreach ($l in $out) { Write-Host "    $l" } }
    if ($code -ne 0 -and -not $NoFail) {
        $what = ([IO.Path]::GetFileName($Exe) + " " + (($Arguments | Select-Object -First 3) -join " ")).Trim()
        Fail "$what başarısız (çıkış kodu $code)"
    }
    $script:LastNativeExit = $code
    return $out
}

# service_setup.py with the installed Python; its JSON answer as an object
function Invoke-Setup($Names, [string[]]$Arguments, [string]$Python = "", [string]$Setup = "", [switch]$NoFail) {
    if (-not $Python) { $Python = $Names.Python }
    if (-not $Setup) { $Setup = $Names.Setup }
    $out = Invoke-Native $Python (@("-s", $Setup) + $Arguments) -NoFail:$NoFail
    $text = ($out | Where-Object { $_ -notmatch "^HATA:" }) -join "`n"
    try { return ($text | ConvertFrom-Json) } catch { return [pscustomobject]@{ ok = $false; error = $text } }
}

function Get-EnvValue([string]$File, [string]$Key) {
    if (-not $File -or -not (Test-Path -LiteralPath $File)) { return $null }
    foreach ($line in [IO.File]::ReadAllLines($File)) {
        if ($line -match ("^\s*" + [regex]::Escape($Key) + "\s*=\s*(.*)$")) {
            return $Matches[1].Trim().Trim("'").Trim('"')
        }
    }
    return $null
}

function Get-CurrentTarget($Names) {
    if (-not (Test-Path -LiteralPath $Names.Current)) { return $null }
    $t = (Get-Item -LiteralPath $Names.Current -Force).Target
    if ($t -is [array]) { $t = $t[0] }
    return $t
}

# "current" is a folder link (junction) to versions\<version>; services and the task use it
function Set-CurrentLink($Names, [string]$Target) {
    $cur = $Names.Current
    if (Test-Path -LiteralPath $cur) {
        $item = Get-Item -LiteralPath $cur -Force
        if (-not ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { Fail "$cur bir klasör bağlantısı değil; elle inceleyin." }
        cmd.exe /c rmdir "$cur" | Out-Null
    }
    cmd.exe /c mklink /J "$cur" "$Target" | Out-Null
    if (-not (Test-Path -LiteralPath (Join-Path $cur "VERSION"))) { Fail "current bağlantısı kurulamadı: $cur" }
}

function Stop-CctvServices($Names) {
    foreach ($s in @($Names.SvcApp, $Names.SvcMongo)) {
        $svc = Get-Service -Name $s -ErrorAction SilentlyContinue
        if ($svc -and $svc.Status -ne "Stopped") {
            Say "Durduruluyor: $s"
            Stop-Service -Name $s -Force
            $svc.WaitForStatus("Stopped", [TimeSpan]::FromSeconds(120))
        }
    }
}

function Get-HealthUrl($Names) {
    $port = Get-EnvValue $Names.EnvFile "PORT"
    if (-not $port) { $port = "8001" }
    $hostName = Get-EnvValue $Names.EnvFile "HOST"
    if (-not $hostName -or $hostName -in @("0.0.0.0", "::")) { $hostName = "127.0.0.1" }
    $scheme = if (Get-EnvValue $Names.EnvFile "SSL_CERTFILE") { "https" } else { "http" }
    return "${scheme}://${hostName}:$port/api/"
}

function Get-MongoUri($Names) { return Get-EnvValue $Names.EnvFile "MONGO_URL" }

function Start-CctvServices($Names, [switch]$Initiate) {
    Say "Başlatılıyor: $($Names.SvcMongo)"
    Start-Service -Name $Names.SvcMongo
    $dbArgs = @("wait-db", "--uri", (Get-MongoUri $Names), "--timeout", "180")
    if ($Initiate) { $dbArgs += "--initiate" }
    $db = Invoke-Setup $Names $dbArgs -NoFail
    if (-not $db.ok) { Fail "Veritabanı hazır olmadı: $($db.error). Kayıt: $(Join-Path $Names.DataRoot 'mongodb\log\mongod.log')" }
    Say "Başlatılıyor: $($Names.SvcApp)"
    Start-Service -Name $Names.SvcApp
    $url = Get-HealthUrl $Names
    $web = Invoke-Setup $Names @("wait-http", "--url", $url, "--timeout", "240") -NoFail
    if (-not $web.ok) { Fail "Uygulama yanıt vermedi ($url): $($web.error). Kayıt: $(Join-Path $Names.DataRoot 'logs')" }
    Say "Uygulama yanıt veriyor: $url"
}
