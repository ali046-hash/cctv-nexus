<#
CCTV NEXUS kurulumunu denetler; hiçbir şeyi değiştirmez.

    powershell -ExecutionPolicy Bypass -File install\verify.ps1 [-Instance Test] [-JsonOut sonuc.json]

Denetlenenler: hizmetler (otomatik başlama, hesap, yeniden başlatma ayarı, bağımlılık), çalışan
süreçlerin hesabı ve Claude'dan bağımsızlığı (Windows hizmet oturumu 0), web yanıtı, veritabanı ve
denetim zinciri, yedekleme görevi, klasör izinleri, program dosyalarının bütünlüğü, olay günlüğü.
Çıkış kodu: 0 hepsi tamam, 1 en az bir sorun.
#>
[CmdletBinding()]
param(
    [string]$Instance = "",
    [string]$InstallRoot = "",
    [string]$DataRoot = "",
    [string]$JsonOut = ""
)
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "common.ps1")
Assert-Admin
$N = Get-CctvNames $Instance $InstallRoot $DataRoot
$results = New-Object System.Collections.ArrayList

function Check([string]$Name, [bool]$Ok, [string]$Detail = "") {
    [void]$results.Add([ordered]@{ check = $Name; ok = $Ok; detail = $Detail })
    $tag = if ($Ok) { "[TAMAM]" } else { "[SORUN]" }
    $color = if ($Ok) { "Green" } else { "Red" }
    Write-Host ("{0} {1}{2}" -f $tag, $Name, $(if ($Detail) { ": $Detail" } else { "" })) -ForegroundColor $color
}

function Sid([string]$Account) {
    try { return (New-Object Security.Principal.NTAccount($Account)).Translate([Security.Principal.SecurityIdentifier]).Value } catch { return "" }
}

function Rights([string]$Path, [string]$SidValue) {
    $acl = Get-Acl -LiteralPath $Path
    $r = 0
    foreach ($ace in $acl.Access) {
        try { $s = $ace.IdentityReference.Translate([Security.Principal.SecurityIdentifier]).Value } catch { continue }
        if ($s -eq $SidValue -and $ace.AccessControlType -eq "Allow") { $r = $r -bor [int]$ace.FileSystemRights }
    }
    return $r
}

# ---------------- services ----------------
foreach ($s in @($N.SvcMongo, $N.SvcApp)) {
    $svc = Get-CimInstance Win32_Service -Filter "Name='$s'"
    if (-not $svc) { Check "Hizmet $s" $false "kurulu değil"; continue }
    Check "Hizmet $s çalışıyor" ($svc.State -eq "Running") $svc.State
    Check "Hizmet $s bilgisayar açılınca başlar" ($svc.StartMode -eq "Auto") $svc.StartMode
    Check "Hizmet $s kendi hesabıyla çalışır" ($svc.StartName -eq "NT SERVICE\$s") $svc.StartName
    $qf = (Invoke-Native "sc.exe" @("qfailure", $s) -NoFail) -join " "
    Check "Hizmet $s çökerse Windows yeniden başlatır" ($qf -match "RESTART") (($qf -replace "\s+", " ") -replace ".*RESET_PERIOD", "RESET_PERIOD")
}
$dep = (Get-Service -Name $N.SvcApp -ErrorAction SilentlyContinue)
if ($dep) { Check "Uygulama veritabanından sonra başlar" ([bool]($dep.ServicesDependedOn | Where-Object Name -eq $N.SvcMongo)) (($dep.ServicesDependedOn | ForEach-Object Name) -join ", ") }

# ---------------- processes ----------------
$hostSvc = Get-CimInstance Win32_Service -Filter "Name='$($N.SvcApp)'"
$dbSvc = Get-CimInstance Win32_Service -Filter "Name='$($N.SvcMongo)'"
$procs = @(Get-CimInstance Win32_Process)
function Owner($p) { $o = Invoke-CimMethod -InputObject $p -MethodName GetOwner; return "$($o.Domain)\$($o.User)" }
$mongod = $procs | Where-Object { $dbSvc -and $_.ProcessId -eq $dbSvc.ProcessId } | Select-Object -First 1
if ($mongod) { Check "Veritabanı süreci hizmet hesabıyla, Windows hizmet oturumunda" ((Owner $mongod) -eq "NT SERVICE\$($N.SvcMongo)" -and $mongod.SessionId -eq 0) ("{0}, oturum {1}, süreç {2}" -f (Owner $mongod), $mongod.SessionId, $mongod.ProcessId) }
else { Check "Veritabanı süreci" $false "çalışmıyor" }
$hostProc = $procs | Where-Object { $hostSvc -and $_.ProcessId -eq $hostSvc.ProcessId } | Select-Object -First 1
$app = $procs | Where-Object { $hostProc -and $_.ParentProcessId -eq $hostProc.ProcessId -and $_.Name -eq "python.exe" } | Select-Object -First 1
if ($app) {
    $parentOfHost = $procs | Where-Object ProcessId -eq $hostProc.ParentProcessId | Select-Object -First 1
    Check "Uygulama süreci hizmet hesabıyla, Windows hizmet oturumunda" ((Owner $app) -eq "NT SERVICE\$($N.SvcApp)" -and $app.SessionId -eq 0) ("{0}, oturum {1}, süreç {2}" -f (Owner $app), $app.SessionId, $app.ProcessId)
    Check "Uygulama Claude'a bağlı değil (services.exe > CCTVNexusService.exe > python.exe)" ($parentOfHost.Name -eq "services.exe") ("{0} > {1} > {2}" -f $parentOfHost.Name, $hostProc.Name, $app.Name)
} else { Check "Uygulama süreci" $false "çalışmıyor" }

# ---------------- web, database ----------------
$url = Get-HealthUrl $N
$web = Invoke-Setup $N @("wait-http", "--url", $url, "--timeout", "15") -NoFail
Check "Uygulama yanıt veriyor" ([bool]$web.ok) $url
$sum = Invoke-Setup $N @("summary", "--env-file", $N.EnvFile) -NoFail
if ($sum.counts) {
    $total = 0; foreach ($p in $sum.counts.PSObject.Properties) { $total += [int]$p.Value }
    Check "Veritabanı birincil ve yazılabilir" ([bool]$sum.primary) ("{0}, {1} kayıt" -f $sum.db, $total)
    Check "Denetim zinciri sağlam" ([bool]$sum.audit_chain.ok) ("{0} zincirli kayıt" -f $sum.audit_chain.checked)
} else { Check "Veritabanı" $false "$($sum.error)" }

# ---------------- backup task ----------------
$task = Get-ScheduledTask -TaskName $N.TaskName -ErrorAction SilentlyContinue
if ($task) {
    $info = Get-ScheduledTaskInfo -TaskName $N.TaskName
    Check "Yedekleme görevi SYSTEM ile, her gün" ($task.Principal.UserId -eq "SYSTEM" -and $task.State -ne "Disabled") ("durum {0}, sonraki {1}" -f $task.State, $info.NextRunTime)
    Check "Yedekleme görevi yeni program yolunu kullanıyor" ($task.Actions[0].Execute -like "$($N.Current)*") $task.Actions[0].Execute
    Check "Son yedekleme sonucu" ($info.LastTaskResult -in @(0, 267011, 267009)) ("{0} (0 = başarılı, 267011 = henüz çalışmadı)" -f $info.LastTaskResult)
} else { Check "Yedekleme görevi" $false "kurulu değil" }

# ---------------- permissions ----------------
$appSid = Sid "NT SERVICE\$($N.SvcApp)"; $dbSid = Sid "NT SERVICE\$($N.SvcMongo)"
$write = [int][Security.AccessControl.FileSystemRights]::WriteData
$read = [int][Security.AccessControl.FileSystemRights]::ReadData
$open = @()
foreach ($wide in @("S-1-1-0", "S-1-5-11", "S-1-5-32-545")) { if (Rights $N.DataRoot $wide) { $open += $wide } }
Check "Veri klasörüne sıradan kullanıcılar erişemez" ($open.Count -eq 0) ($(if ($open) { "açık: " + ($open -join ", ") } else { "yalnızca SYSTEM, yöneticiler ve hizmet hesapları" }))
$mongoDir = Join-Path $N.DataRoot "mongodb"
Check "Veritabanı dosyaları: yalnızca veritabanı hizmeti yazar" ((Rights $mongoDir $dbSid) -band $write -and -not ((Rights $mongoDir $appSid) -band $read)) "uygulama hesabı veritabanı dosyalarını okuyamaz"
$storage = Join-Path $N.DataRoot "storage"
Check "Fotoğraflar ve dosyalar: uygulama yazar, veritabanı hesabı erişemez" ((Rights $storage $appSid) -band $write -and -not ((Rights $storage $dbSid) -band $read)) ""
$sets = Join-Path $N.DataRoot "backup-sets"
Check "Yedekler: uygulama yalnızca okur, değiştiremez" (((Rights $sets $appSid) -band $read) -and -not ((Rights $sets $appSid) -band $write)) "yedekleri yalnızca SYSTEM görevi yazar"
Check "Ayar dosyası (gizli anahtarlar): uygulama okur, veritabanı hesabı okuyamaz" (((Rights $N.EnvFile $appSid) -band $read) -and -not ((Rights $N.EnvFile $dbSid) -band $read) -and -not ((Rights $N.EnvFile $appSid) -band $write)) ""

# ---------------- files, logs, events ----------------
$sums = Invoke-Setup $N @("verify-sums", "--root", $N.Current) -NoFail
Check "Program dosyaları sürüm listesiyle aynı (SHA-256)" ([bool]$sums.ok) ("{0} dosya" -f $sums.files)
$todayLog = Join-Path $N.DataRoot ("logs\app-{0}.log" -f (Get-Date -Format "yyyy-MM-dd"))
Check "Uygulama kayıt dosyası yazılıyor" (Test-Path -LiteralPath $todayLog) $todayLog
$errors = @(Get-WinEvent -FilterHashtable @{ LogName = "Application"; ProviderName = $N.HostSource; Level = 2; StartTime = (Get-Date).AddHours(-24) } -ErrorAction SilentlyContinue)
Check "Son 24 saatte hizmet hatası yok" ($errors.Count -eq 0) ("{0} hata kaydı" -f $errors.Count)

$bad = @($results | Where-Object { -not $_.ok })
Say ("{0} denetim, {1} sorun" -f $results.Count, $bad.Count)
if ($JsonOut) { [IO.File]::WriteAllText($JsonOut, ($results | ConvertTo-Json -Depth 3), (New-Object Text.UTF8Encoding $false)) }
exit $(if ($bad.Count) { 1 } else { 0 })
