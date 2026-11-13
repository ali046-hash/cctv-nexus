<#
CCTV NEXUS'u bir önceki (ya da belirtilen) program sürümüne döndürür. Veri ve ayarlar değişmez.

    powershell -ExecutionPolicy Bypass -File install\rollback-version.ps1 [-Version 1.5.0] [-Instance Test]

Kurulu sürümler C:\Program Files\CCTV NEXUS\versions altında durur; "current" bağlantısı etkin
sürümü gösterir. Bu betik hizmetleri durdurur, bağlantıyı seçilen sürüme çevirir ve hizmetleri
başlatıp uygulamanın yanıt verdiğini doğrular. Kesinti genellikle bir dakikadan kısadır.
#>
[CmdletBinding()]
param(
    [string]$Version = "",
    [string]$Instance = "",
    [string]$InstallRoot = "",
    [string]$DataRoot = ""
)
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "common.ps1")
Assert-Admin
$N = Get-CctvNames $Instance $InstallRoot $DataRoot
$versions = Join-Path $N.InstallRoot "versions"
$installed = @(Get-ChildItem -LiteralPath $versions -Directory | Where-Object { Test-Path -LiteralPath (Join-Path $_.FullName "VERSION") })
$current = (Get-CurrentTarget $N)
if ($current) { $current = $current.TrimEnd("\") }
Say ("Kurulu sürümler: {0}; etkin: {1}" -f (($installed | ForEach-Object Name) -join ", "), $(if ($current) { Split-Path $current -Leaf } else { "-" }))
if ($Version) {
    $target = $installed | Where-Object { $_.Name -eq $Version } | Select-Object -First 1
    if (-not $target) { Fail "Sürüm kurulu değil: $Version" }
} else {
    $target = $installed | Where-Object { $_.FullName.TrimEnd("\") -ne $current } | Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if (-not $target) { Fail "Dönülecek başka sürüm yok." }
}
if ($target.FullName.TrimEnd("\") -eq $current) { Fail "$($target.Name) zaten etkin." }
Say "Geçiliyor: $($target.Name)"
Stop-CctvServices $N
Set-CurrentLink $N $target.FullName
Start-CctvServices $N
Add-Content -LiteralPath (Join-Path $N.Config "install-history.log") -Value ("{0}  rollback {1}" -f (Get-Date).ToString("s"), $target.Name) -Encoding UTF8
Say "Tamamlandı: etkin sürüm $($target.Name)"
