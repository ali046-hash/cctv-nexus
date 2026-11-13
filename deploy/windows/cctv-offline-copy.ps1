<#
CCTV NEXUS - weekly copy to an external (offline) USB disk.

Installs nothing and needs no administrator rights. Plug in the backup disk (volume label starting
with "CCTV-YEDEK", e.g. CCTV-YEDEK-1 and CCTV-YEDEK-2 used in turns), then run:

    powershell -ExecutionPolicy Bypass -File deploy\windows\cctv-offline-copy.ps1            # weekly
    powershell -ExecutionPolicy Bypass -File deploy\windows\cctv-offline-copy.ps1 -Prepare   # first use of a disk
    ... -Drive E:                                                                            # disk given by letter

Steps: checks the disk (another physical disk than C:, enough space, writable), copies the new
backup files and photos (each read back and compared by SHA-256), verifies the whole copy, then
tells you to remove the disk. Nothing is deleted on the disk. Use BitLocker To Go on the disk:
the copies contain personal data.
#>
param([string]$Drive = "", [string]$Label = "CCTV-YEDEK", [switch]$Prepare)

$Repo = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$Python = Join-Path $Repo "backend\.venv\Scripts\python.exe"
$Cli = Join-Path $Repo "backend\tools\backup_cli.py"

if (-not $Drive) {
    $vol = Get-Volume | Where-Object { $_.DriveLetter -and $_.FileSystemLabel -like "$Label*" } | Select-Object -First 1
    if (-not $vol) {
        Write-Host "Etiketi '$Label' ile baslayan bir disk bulunamadi. Diski takin veya -Drive E: verin." -ForegroundColor Red
        exit 1
    }
    $Drive = "$($vol.DriveLetter):"
    $Label = $vol.FileSystemLabel
}
$Target = Join-Path "$Drive\" "CCTV-YEDEK"

$checkArgs = @($Cli, "target-check", "--to", $Target, "--label", $Label)
if ($Prepare) { $checkArgs += "--prepare" }
& $Python @checkArgs
if ($LASTEXITCODE -ne 0) { Write-Host "Disk uygun degil; kopya alinmadi." -ForegroundColor Red; exit 1 }

& $Python $Cli offline --to $Target
if ($LASTEXITCODE -ne 0) { Write-Host "Kopyalama BASARISIZ." -ForegroundColor Red; exit $LASTEXITCODE }

& $Python $Cli verify --root $Target --deep-photos
if ($LASTEXITCODE -ne 0) { Write-Host "Dogrulama BASARISIZ: disk bozuk olabilir." -ForegroundColor Red; exit 1 }

Write-Host "Kopya tamam ve dogrulandi. Diski 'Donanimi Guvenle Kaldir' ile cikarip kilitli dolaba koyun." -ForegroundColor Green
