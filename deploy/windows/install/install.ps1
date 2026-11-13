<#
CCTV NEXUS kurulumu (Windows): veritabanı ve uygulama hizmetleri, klasör izinleri, gece yedekleme görevi.
Claude veya başka bir programa bağlı değildir; bilgisayar açılınca kendiliğinden başlar.

Yönetici olarak açılmış PowerShell'de, sürüm klasöründen:

  Yeni kurulum:
    powershell -ExecutionPolicy Bypass -File install\install.ps1
  Var olan bir sistemi taşıma (eski MongoDB kapalı olmalı; kaynaklar yalnızca okunur):
    powershell -ExecutionPolicy Bypass -File install\install.ps1 -ImportEnv <eski .env> `
        -ImportMongoData <eski MongoDB veri klasörü> -ImportStorage <eski fotoğraf/dosya klasörü>
  Kurulu sistemde sürüm yükseltme (veri ve ayarlar yerinde kalır):
    powershell -ExecutionPolicy Bypass -File install\install.ps1

Kurulanlar:
  Hizmet CCTVNexus-MongoDB  "CCTV NEXUS Veritabanı"  hesap NT SERVICE\CCTVNexus-MongoDB
  Hizmet CCTVNexus-App      "CCTV NEXUS Uygulama"    hesap NT SERVICE\CCTVNexus-App
  Görev  "CCTV NEXUS Yedekleme"  her gün 03:00, SYSTEM
  Program: C:\Program Files\CCTV NEXUS\versions\<sürüm>  ("current" bağlantısı etkin sürümü gösterir)
  Veri:    C:\ProgramData\CCTV NEXUS\  config, mongodb, storage (fotoğraflar), backup-sets, logs, tmp

Var olan veriyi silmez ve üzerine yazmaz: içe aktarma yalnızca boş klasöre yapılır, her dosya
SHA-256 ile karşılaştırılır. Güvenlik duvarı kuralı eklemez (firewall.ps1 ayrıca çalıştırılır).
#>
[CmdletBinding()]
param(
    [string]$Instance = "",
    [string]$InstallRoot = "",
    [string]$DataRoot = "",
    [int]$HttpPort = 0,
    [string]$HttpHost = "",
    [int]$MongoPort = 0,
    [string]$ReplSet = "",
    [string]$DbName = "",
    [string]$ImportEnv = "",
    [string]$ImportMongoData = "",
    [string]$ImportStorage = "",
    [string]$ImportBackupSets = "",
    [string]$BackupAt = "03:00",
    [switch]$NoBackupTask,
    [switch]$NoStart,
    [int]$HealthIntervalSec = 30,
    [int]$HealthFailures = 4,
    [int]$HealthGraceSec = 240
)
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "common.ps1")
Assert-Admin

$Release = Split-Path -Parent $PSScriptRoot
$Version = (Get-Content -LiteralPath (Join-Path $Release "VERSION") -Raw).Trim()
$N = Get-CctvNames $Instance $InstallRoot $DataRoot
$VerDir = Join-Path $N.InstallRoot "versions\$Version"
$Upgrade = [bool](Get-Service -Name $N.SvcApp -ErrorAction SilentlyContinue)
$started = Get-Date
Say ("CCTV NEXUS {0} {1}{2}" -f $Version, $(if ($Upgrade) { "yükseltme" } else { "kurulumu" }), $(if ($Instance) { " ($Instance)" } else { "" }))
Say "Program: $($N.InstallRoot)"
Say "Veri:    $($N.DataRoot)"

# ---------------- checks ----------------
if ($Upgrade -and ($ImportEnv -or $ImportMongoData -or $ImportStorage -or $ImportBackupSets)) {
    Fail "Bu bilgisayarda CCTV NEXUS$($N.Suffix) zaten kurulu; yükseltmede veri içe aktarılmaz (veri yerinde kalır)."
}
foreach ($p in @($ImportEnv, $ImportMongoData, $ImportStorage, $ImportBackupSets)) {
    if ($p -and -not (Test-Path -LiteralPath $p)) { Fail "Bulunamadı: $p" }
}
$known = if ($Upgrade) { $N.EnvFile } else { $ImportEnv }
if ($HttpPort -le 0) { $v = Get-EnvValue $known "PORT"; $HttpPort = if ($v) { [int]$v } else { 8001 } }
if (-not $HttpHost) { $v = Get-EnvValue $known "HOST"; $HttpHost = if ($v) { $v } else { "0.0.0.0" } }
if (-not $DbName) { $v = Get-EnvValue $known "DB_NAME"; $DbName = if ($v) { $v } else { "cctv_nexus" } }
$oldUri = if ($Upgrade) { Get-EnvValue $N.EnvFile "MONGO_URL" } else { "" }
if ($MongoPort -le 0) { $MongoPort = if ($oldUri -match ":(\d+)/") { [int]$Matches[1] } else { 27017 } }
if (-not $ReplSet) { $ReplSet = if ($oldUri -match "replicaSet=([^&]+)") { $Matches[1] } else { "rs0" } }

if (-not $Upgrade) {
    $dataDir = Join-Path $N.DataRoot "mongodb\data"
    if ((Test-Path -LiteralPath $dataDir) -and (Get-ChildItem -LiteralPath $dataDir -Force | Select-Object -First 1)) {
        Fail "Veritabanı klasörü dolu ama hizmet kurulu değil: $dataDir. Önceki bir kurulumun verisi olabilir; elle inceleyin, silinmez."
    }
    foreach ($port in @($MongoPort, $HttpPort)) {
        if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {
            Fail "Port $port kullanımda. Eski sistem hâlâ çalışıyor olabilir; önce onu durdurun."
        }
    }
}

# ---------------- program files ----------------
$relPy = Join-Path $Release "runtime\python\python.exe"
$relSetup = Join-Path $Release "app\backend\tools\service_setup.py"
Say "Sürüm klasörü denetleniyor (SHA-256)"
$sums = Invoke-Setup $N @("verify-sums", "--root", $Release) -Python $relPy -Setup $relSetup -NoFail
if (-not $sums.ok) { Fail "Sürüm klasörü bozuk ya da eksik: değişen $(@($sums.changed).Count), eksik $(@($sums.missing).Count) dosya." }

$sameDir = (Test-Path -LiteralPath $VerDir) -and ((Resolve-Path -LiteralPath $Release).Path -eq (Resolve-Path -LiteralPath $VerDir).Path)
if ($Upgrade -and (Get-CurrentTarget $N) -and ((Get-CurrentTarget $N).TrimEnd("\") -eq $VerDir.TrimEnd("\"))) {
    Stop-CctvServices $N   # the same version again: its files are in use
}
if (-not $sameDir) {
    Say "Program dosyaları kopyalanıyor: $VerDir"
    New-Item -ItemType Directory -Force -Path $VerDir | Out-Null
    Invoke-Native "robocopy.exe" @($Release, $VerDir, "/MIR", "/R:2", "/W:2", "/NFL", "/NDL", "/NJH", "/NJS", "/NP") -NoFail | Out-Null
    if ($script:LastNativeExit -ge 8) { Fail "Program dosyaları kopyalanamadı (robocopy $($script:LastNativeExit))." }
    $sums = Invoke-Setup $N @("verify-sums", "--root", $VerDir) -Python (Join-Path $VerDir "runtime\python\python.exe") -Setup (Join-Path $VerDir "app\backend\tools\service_setup.py") -NoFail
    if (-not $sums.ok) { Fail "Kopyalanan program dosyaları sürüm klasörüyle aynı değil." }
}
Say "Python dosyaları derleniyor"
Invoke-Native (Join-Path $VerDir "runtime\python\python.exe") @("-s", "-m", "compileall", "-q", "-j", "0", (Join-Path $VerDir "app\backend"), (Join-Path $VerDir "runtime\python\Lib")) -NoFail | Out-Null

if ($Upgrade) { Stop-CctvServices $N }
Set-CurrentLink $N $VerDir
Say "Etkin sürüm: $Version ($($N.Current))"

# ---------------- data folders and settings ----------------
foreach ($d in @("config", "mongodb\data", "mongodb\log", "storage", "backup-sets", "logs", "tmp")) {
    New-Item -ItemType Directory -Force -Path (Join-Path $N.DataRoot $d) | Out-Null
}
$envArgs = @("make-env", "--out", $N.EnvFile, "--generate-jwt")
if ($ImportEnv) { $envArgs += @("--import", $ImportEnv) }
$adminPwFile = Join-Path $N.Config "ilk-admin-sifresi.txt"
$fresh = -not $Upgrade -and -not $ImportEnv -and -not $ImportMongoData
if ($fresh) { $envArgs += @("--admin-password-file", $adminPwFile) }
foreach ($s in @(
        "MONGO_URL=mongodb://127.0.0.1:$MongoPort/?replicaSet=$ReplSet",
        "DB_NAME=$DbName", "HOST=$HttpHost", "PORT=$HttpPort",
        "STORAGE_DIR=$(Join-Path $N.DataRoot 'storage')",
        "BACKUP_SETS_DIR=$(Join-Path $N.DataRoot 'backup-sets')",
        "MONGO_TOOLS_DIR=$(Join-Path $N.Current 'runtime\mongodb-tools\bin')",
        "MONGOD_PATH=$(Join-Path $N.Current 'runtime\mongodb\bin\mongod.exe')",
        "BACKUP_EVENT_SOURCE=$($N.BackupSource)")) { $envArgs += @("--set", $s) }
$envInfo = Invoke-Setup $N $envArgs
Say "Uygulama ayarları: $($N.EnvFile) ($(@($envInfo.keys).Count) ayar; yeni üretilen: $(if (@($envInfo.generated).Count) { $envInfo.generated -join ', ' } else { 'yok' }))"

Invoke-Setup $N @("mongod-cfg", "--out", $N.MongoCfg, "--dbpath", (Join-Path $N.DataRoot "mongodb\data"),
    "--logpath", (Join-Path $N.DataRoot "mongodb\log\mongod.log"), "--port", "$MongoPort", "--replset", $ReplSet,
    "--service-name", $N.SvcMongo) | Out-Null
# An upgrade keeps the health-check settings of the installed service unless they are given again
if ($Upgrade -and (Test-Path -LiteralPath $N.HostCfg)) {
    $oldHost = @{}
    foreach ($line in [IO.File]::ReadAllLines($N.HostCfg)) {
        if ($line -match '^\s*(health_interval_sec|health_failures|health_grace_sec)\s*=\s*(\d+)\s*$') { $oldHost[$Matches[1]] = [int]$Matches[2] }
    }
    if (-not $PSBoundParameters.ContainsKey("HealthIntervalSec") -and $oldHost.ContainsKey("health_interval_sec")) { $HealthIntervalSec = $oldHost["health_interval_sec"] }
    if (-not $PSBoundParameters.ContainsKey("HealthFailures") -and $oldHost.ContainsKey("health_failures")) { $HealthFailures = $oldHost["health_failures"] }
    if (-not $PSBoundParameters.ContainsKey("HealthGraceSec") -and $oldHost.ContainsKey("health_grace_sec")) { $HealthGraceSec = $oldHost["health_grace_sec"] }
}
Say "Sağlık denetimi: her $HealthIntervalSec sn; $HealthFailures kez üst üste yanıt yoksa uygulama yeniden başlatılır"
$healthUrl = Get-HealthUrl $N
Invoke-Setup $N @("service-conf", "--out", $N.HostCfg,
    "--set", "name=$($N.SvcApp)", "--set", "event_source=$($N.HostSource)",
    "--set", "exe=$($N.Python)", "--set", "args=-s run.py", "--set", "workdir=$(Join-Path $N.Current 'app\backend')",
    "--set", "log_dir=$(Join-Path $N.DataRoot 'logs')", "--set", "log_name=app", "--set", "log_retention_days=90",
    "--set", "stop_timeout_sec=25", "--set", "health_url=$healthUrl",
    "--set", "health_interval_sec=$HealthIntervalSec", "--set", "health_failures=$HealthFailures",
    "--set", "health_grace_sec=$HealthGraceSec",
    "--set", "env_remove=PYTHONHOME,PYTHONPATH,PYTHONSTARTUP,PYTHONUSERBASE",
    "--set", "env.CCTV_ENV_FILE=$($N.EnvFile)",
    "--set", "env.TEMP=$(Join-Path $N.DataRoot 'tmp')", "--set", "env.TMP=$(Join-Path $N.DataRoot 'tmp')",
    "--set", "env.PYTHONIOENCODING=utf-8", "--set", "env.PYTHONUNBUFFERED=1", "--set", "env.PYTHONNOUSERSITE=1") | Out-Null

# ---------------- services ----------------
function Install-CctvService([string]$Name, [string]$Display, [string]$Description, [string]$Bin, [string]$DependsOn) {
    $svc = Get-CimInstance Win32_Service -Filter "Name='$Name'"
    if (-not $svc) {
        $p = @{ Name = $Name; BinaryPathName = $Bin; DisplayName = $Display; Description = $Description; StartupType = "Automatic" }
        if ($DependsOn) { $p.DependsOn = $DependsOn }
        New-Service @p | Out-Null
    } else {
        if ($svc.PathName -ne $Bin) { $svc | Invoke-CimMethod -MethodName Change -Arguments @{ PathName = $Bin } | Out-Null }
        Invoke-Native "sc.exe" @("config", $Name, "start=", "auto") | Out-Null
        Invoke-Native "sc.exe" @("description", $Name, $Description) | Out-Null
        if ($DependsOn) { Invoke-Native "sc.exe" @("config", $Name, "depend=", $DependsOn) | Out-Null }
    }
    Invoke-Native "sc.exe" @("config", $Name, "obj=", "NT SERVICE\$Name") | Out-Null
    Invoke-Native "sc.exe" @("sidtype", $Name, "unrestricted") | Out-Null
    Invoke-Native "sc.exe" @("failure", $Name, "reset=", "86400", "actions=", "restart/5000/restart/15000/restart/60000") | Out-Null
    Invoke-Native "sc.exe" @("failureflag", $Name, "1") | Out-Null
}
Say "Hizmetler kuruluyor"
Install-CctvService $N.SvcMongo "CCTV NEXUS Veritabanı$($N.Suffix)" `
    "CCTV NEXUS veritabanı (MongoDB). Bilgisayar açılınca başlar; kapanırsa Windows yeniden başlatır." `
    ("`"{0}`" --config `"{1}`" --service" -f (Join-Path $N.Current "runtime\mongodb\bin\mongod.exe"), $N.MongoCfg) ""
Install-CctvService $N.SvcApp "CCTV NEXUS Uygulama$($N.Suffix)" `
    "CCTV NEXUS web uygulaması. Veritabanından sonra başlar; kapanır veya yanıt vermezse yeniden başlatılır. Kayıtlar: $(Join-Path $N.DataRoot 'logs')" `
    ("`"{0}`" --config `"{1}`"" -f (Join-Path $N.Current "service\CCTVNexusService.exe"), $N.HostCfg) $N.SvcMongo
if (-not [Diagnostics.EventLog]::SourceExists($N.HostSource)) { New-EventLog -LogName Application -Source $N.HostSource }

# ---------------- folder permissions ----------------
Say "Klasör izinleri ayarlanıyor"
$sys = "*S-1-5-18"; $adm = "*S-1-5-32-544"
$app = "NT SERVICE\$($N.SvcApp)"; $dbAcct = "NT SERVICE\$($N.SvcMongo)"
function Grant([string]$Path, [string[]]$Rules, [switch]$Reset) {
    $a = @($Path)
    if ($Reset) { $a += @("/inheritance:r", "/grant:r") } else { $a += "/grant" }
    Invoke-Native "icacls.exe" ($a + $Rules + @("/Q")) | Out-Null
}
# Only SYSTEM and administrators by default; nothing for ordinary users
Grant $N.DataRoot @("${sys}:(OI)(CI)F", "${adm}:(OI)(CI)F") -Reset
Grant (Join-Path $N.DataRoot "mongodb") @("${dbAcct}:(OI)(CI)M")
Grant (Join-Path $N.DataRoot "storage") @("${app}:(OI)(CI)M")
Grant (Join-Path $N.DataRoot "logs") @("${app}:(OI)(CI)M")
Grant (Join-Path $N.DataRoot "tmp") @("${app}:(OI)(CI)M")
Grant (Join-Path $N.DataRoot "backup-sets") @("${app}:(OI)(CI)RX")
Grant $N.EnvFile @("${app}:(R)")
Grant $N.HostCfg @("${app}:(R)")
Grant $N.MongoCfg @("${dbAcct}:(R)")

# ---------------- moving an existing system ----------------
foreach ($imp in @(
        @{ Src = $ImportMongoData; Dst = "mongodb\data"; Label = "veritabanı"; Extra = @("--mongo-data") },
        @{ Src = $ImportStorage; Dst = "storage"; Label = "fotoğraf ve dosyalar"; Extra = @() },
        @{ Src = $ImportBackupSets; Dst = "backup-sets"; Label = "yedek zinciri"; Extra = @() })) {
    if (-not $imp.Src) { continue }
    Say "Kopyalanıyor ($($imp.Label)): $($imp.Src)"
    $r = Invoke-Setup $N (@("copy-tree", "--src", $imp.Src, "--dst", (Join-Path $N.DataRoot $imp.Dst)) + $imp.Extra)
    Say ("  {0} dosya, {1:N1} MB, {2} sn; hepsi SHA-256 ile doğrulandı" -f $r.files, ($r.bytes / 1MB), $r.seconds)
}

# ---------------- start ----------------
if (-not $NoStart) {
    Start-CctvServices $N -Initiate:(-not $ImportMongoData -and -not $Upgrade)
    if ($fresh) {
        # The first admin now exists in the database; the password stays only in ilk-admin-sifresi.txt
        Invoke-Setup $N @("make-env", "--out", $N.EnvFile, "--set", "ADMIN_PASSWORD=") | Out-Null
        Grant $N.EnvFile @("${app}:(R)")
    }
    $sum = Invoke-Setup $N @("summary", "--env-file", $N.EnvFile) -NoFail
    if ($sum.counts) {
        $total = 0; foreach ($p in $sum.counts.PSObject.Properties) { $total += [int]$p.Value }
        Say ("Veritabanı: {0}, {1} koleksiyon, {2} kayıt; denetim zinciri: {3}" -f $sum.db, @($sum.counts.PSObject.Properties).Count, $total, $(if ($sum.audit_chain.ok) { "sağlam" } else { "SORUNLU" }))
    }
}

# ---------------- nightly backup ----------------
if (-not $NoBackupTask) {
    # An upgrade keeps the time and the on/off state of the existing task unless -BackupAt is given
    $oldTask = $(if ($Upgrade) { Get-ScheduledTask -TaskName $N.TaskName -ErrorAction SilentlyContinue } else { $null })
    if ($oldTask -and -not $PSBoundParameters.ContainsKey("BackupAt")) {
        $begin = @($oldTask.Triggers | Where-Object { $_.StartBoundary } | ForEach-Object { $_.StartBoundary }) | Select-Object -First 1
        if ($begin) { $BackupAt = ([datetime]$begin).ToString("HH:mm") }
    }
    $wasDisabled = [bool]($oldTask -and "$($oldTask.State)" -eq "Disabled")
    $cli = Join-Path $N.Current "app\backend\tools\backup_cli.py"
    $action = New-ScheduledTaskAction -Execute $N.Python -Argument ("-s `"{0}`" --env-file `"{1}`" run" -f $cli, $N.EnvFile) `
        -WorkingDirectory (Join-Path $N.Current "app\backend")
    $trigger = New-ScheduledTaskTrigger -Daily -At $BackupAt
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 6) -MultipleInstances IgnoreNew `
        -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    $principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
    Register-ScheduledTask -TaskName $N.TaskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal `
        -Description "CCTV NEXUS gece yedeği: haftalık tam, günlük artımlı, doğrulama. Kayıt: $(Join-Path $N.DataRoot 'backup-sets\logs')" -Force | Out-Null
    if ($wasDisabled) {
        Disable-ScheduledTask -TaskName $N.TaskName | Out-Null
        Warn "Yedekleme görevi yükseltmeden önce kapalıydı ve kapalı bırakıldı. Açmak için: Enable-ScheduledTask -TaskName '$($N.TaskName)'"
    }
    Say "Yedekleme görevi: '$($N.TaskName)', her gün $BackupAt (SYSTEM)$(if ($wasDisabled) { ', kapalı' } else { '' })"
}

# ---------------- record ----------------
$record = [ordered]@{
    version = $Version; at = (Get-Date).ToString("o"); mode = $(if ($Upgrade) { "upgrade" } else { "install" })
    instance = $Instance; install_root = $N.InstallRoot; data_root = $N.DataRoot
    services = @($N.SvcMongo, $N.SvcApp); task = $(if ($NoBackupTask) { "" } else { $N.TaskName })
    http = "${HttpHost}:$HttpPort"; mongo = "127.0.0.1:$MongoPort ($ReplSet)"; db = $DbName
    imported = [ordered]@{ env = $ImportEnv; mongo_data = $ImportMongoData; storage = $ImportStorage; backup_sets = $ImportBackupSets }
}
$json = $record | ConvertTo-Json -Depth 4
[IO.File]::WriteAllText((Join-Path $N.Config "install.json"), $json, (New-Object Text.UTF8Encoding $false))
Add-Content -LiteralPath (Join-Path $N.Config "install-history.log") -Value ("{0}  {1} {2}" -f (Get-Date).ToString("s"), $record.mode, $Version) -Encoding UTF8

Say ("Tamamlandı ({0:N0} sn)." -f ((Get-Date) - $started).TotalSeconds)
Say "Adres: http://<bu bilgisayarın IP adresi>:$HttpPort  (bu bilgisayarda: $($healthUrl -replace '/api/$', '/'))"
if ($fresh -and (Test-Path -LiteralPath $adminPwFile)) {
    Say "İlk admin şifresi: $adminPwFile (yalnızca yöneticiler okuyabilir; ilk girişten sonra silin)"
}
if ($HttpHost -notin @("127.0.0.1", "localhost")) {
    Say "Diğer bilgisayarlardan erişim için güvenlik duvarı kuralı gerekir: install\firewall.ps1 -Port $HttpPort"
}
