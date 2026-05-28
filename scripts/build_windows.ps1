param(
    [switch]$Installer,
    [switch]$SkipBuild
)

$ErrorActionPreference = "Stop"

$Root = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $Root

$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    $Python = "python"
}

if (-not $SkipBuild) {
    & $Python -m PyInstaller --clean --noconfirm "FTHEC_ERP.spec"
}

$AppExe = Join-Path $Root "dist\FTHEC_ERP\FTHEC_ERP.exe"
if (-not (Test-Path $AppExe)) {
    throw "Executavel nao encontrado em $AppExe"
}

Write-Host "Executavel gerado: $AppExe"

if ($Installer) {
    $InnoCandidates = @(@(
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
    ) | Where-Object { $_ -and (Test-Path $_) })

    if (-not $InnoCandidates) {
        Write-Host "Inno Setup nao encontrado. Instale o Inno Setup 6 para gerar o instalador."
        exit 0
    }

    $Iscc = [string]$InnoCandidates[0]
    $SetupExe = Join-Path $Root "dist\installer\FTHEC_ERP_Setup_0.1.0.exe"
    if (Test-Path $SetupExe) {
        try {
            Remove-Item -LiteralPath $SetupExe -Force
        } catch {
            throw "Nao foi possivel substituir o instalador existente. Feche o arquivo se ele estiver aberto: $SetupExe"
        }
    }

    & $Iscc (Join-Path $Root "installer\FTHEC_ERP.iss")
    if ($LASTEXITCODE -ne 0) {
        throw "Inno Setup falhou com codigo $LASTEXITCODE"
    }

    if (Test-Path $SetupExe) {
        $Hash = Get-FileHash -Algorithm SHA256 $SetupExe
        Write-Host "Instalador gerado: $SetupExe"
        Write-Host "SHA256: $($Hash.Hash.ToLower())"
    } else {
        throw "Instalador nao encontrado em $SetupExe"
    }
}
