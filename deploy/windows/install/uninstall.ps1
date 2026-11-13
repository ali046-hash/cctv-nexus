<#
CCTV NEXUS hizmetlerini ve yedekleme görevini kaldırır. VERİ SİLİNMEZ.

    powershell -ExecutionPolicy Bypass -File install\uninstall.ps1 [-Instance Test] [-KeepProgramFiles]

Kaldırılanlar: iki hizmet, "CCTV NEXUS Yedekleme" görevi, hizmet olay kaynağı ve (istenmezse)
C:\Program Files\CCTV NEXUS. Yerinde kalanlar: C:\ProgramData\CCTV NEXUS (veritabanı, fotoğraflar,
yedekler, ayarlar, kayıtlar). Yeniden kurulumda bu veriler -Import... seçenekleriyle kullanılabilir.
#>
[CmdletBinding()]
param(
    [string]$Instance = "",
    [string]$InstallRoot = "",
    [string]$DataRoot = "",
    [switch]$KeepProgramFiles
)
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "common.ps1")
Assert-Admin
$N = Get-CctvNames $Instance $InstallRoot $DataRoot
Say "CCTV NEXUS$($N.Suffix) kaldırılıyor (veri yerinde kalır: $($N.DataRoot))"

Stop-CctvServices $N
foreach ($s in @($N.SvcApp, $N.SvcMongo)) {
    if (Get-Service -Name $s -ErrorAction SilentlyContinue) {
        Invoke-Native "sc.exe" @("delete", $s) | Out-Null
        Say "Hizmet kaldırıldı: $s"
    }
}
if (Get-ScheduledTask -TaskName $N.TaskName -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName $N.TaskName -Confirm:$false
    Say "Görev kaldırıldı: $($N.TaskName)"
}
try {
    if ([Diagnostics.EventLog]::SourceExists($N.HostSource)) { Remove-EventLog -Source $N.HostSource; Say "Olay kaynağı kaldırıldı: $($N.HostSource)" }
} catch { Warn "Olay kaynağı kaldırılamadı: $($_.Exception.Message)" }

if (-not $KeepProgramFiles -and (Test-Path -LiteralPath $N.InstallRoot)) {
    if (Test-Path -LiteralPath $N.Current) { cmd.exe /c rmdir "$($N.Current)" | Out-Null }   # the link only, never its target's content
    for ($i = 0; $i -lt 5; $i++) {
        try { Remove-Item -LiteralPath $N.InstallRoot -Recurse -Force; break } catch { Start-Sleep -Seconds 2 }
    }
    if (Test-Path -LiteralPath $N.InstallRoot) { Warn "Program klasörü tamamen silinemedi: $($N.InstallRoot)" } else { Say "Program dosyaları kaldırıldı: $($N.InstallRoot)" }
}
Say "Tamamlandı. Veri klasörü yerinde: $($N.DataRoot)"
