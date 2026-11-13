<#
Diğer bilgisayarların CCTV NEXUS'a ulaşması için Windows Güvenlik Duvarı kuralı.
Bir güvenlik ayarıdır: bilgisayarın yöneticisi kendisi çalıştırır.

    powershell -ExecutionPolicy Bypass -File install\firewall.ps1 -Port 8001            ekle
    powershell -ExecutionPolicy Bypass -File install\firewall.ps1 -Port 8001 -Remove    kaldır

Kural yalnızca bu TCP portuna ve yalnızca yerel ağdan (LocalSubnet) gelen bağlantılara izin verir.
Başka bir ağ aralığı gerekiyorsa -RemoteAddress ile verin (ör. 192.168.10.0/24).
#>
[CmdletBinding()]
param(
    [int]$Port = 8001,
    [string]$Instance = "",
    [string]$RemoteAddress = "LocalSubnet",
    [switch]$Remove
)
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "common.ps1")
Assert-Admin
$suffix = if ($Instance) { " $Instance" } else { "" }
$name = "CCTV NEXUS$suffix (TCP $Port)"
$existing = Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue
if ($Remove) {
    if ($existing) { Remove-NetFirewallRule -DisplayName $name; Say "Kural kaldırıldı: $name" } else { Say "Kural yok: $name" }
    return
}
if ($existing) { Remove-NetFirewallRule -DisplayName $name }
New-NetFirewallRule -DisplayName $name -Group "CCTV NEXUS" -Direction Inbound -Action Allow -Protocol TCP -LocalPort $Port `
    -RemoteAddress $RemoteAddress -Profile Any -Description "CCTV NEXUS web uygulaması; yalnızca bu port, yalnızca $RemoteAddress." | Out-Null
Say "Kural eklendi: $name (yalnızca $RemoteAddress, tüm ağ profilleri)"
