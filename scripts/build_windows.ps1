param(
    [switch]$Installer,
    [switch]$SkipBuild,
    [string]$SeedSourceDb,
    [switch]$SkipSeed
)

$ErrorActionPreference = "Stop"

$Root = Resolve-Path (Join-Path $PSScriptRoot "..")
Set-Location $Root
$BuildRoot = "C:\tmp\fthec-erp-build"
$BuildDist = Join-Path $BuildRoot "dist"
$BuildWork = Join-Path $BuildRoot "build"
$VersionManifestPath = Join-Path $Root "release\version.json"
$ReleaseVersion = "0.1.0"
if (Test-Path $VersionManifestPath) {
    $VersionManifest = Get-Content -LiteralPath $VersionManifestPath -Raw | ConvertFrom-Json
    if ($VersionManifest.version) {
        $ReleaseVersion = [string]$VersionManifest.version
    }
}

$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    $Python = "python"
}

$ReleaseSeed = Join-Path $Root "release\seed\storage.db"
if (-not $SkipSeed) {
    $SeedArgs = @(
        (Join-Path $Root "scripts\prepare_seed_db.py"),
        "--target",
        $ReleaseSeed
    )
    if ($SeedSourceDb) {
        $SeedArgs += @("--source", $SeedSourceDb)
    }

    & $Python @SeedArgs
    if ($LASTEXITCODE -ne 0) {
        throw "Falha ao gerar release\seed\storage.db com os clientes/senhas."
    }
}

if (-not $SkipBuild) {
    if (Test-Path $BuildRoot) {
        Remove-Item -LiteralPath $BuildRoot -Recurse -Force
    }
    New-Item -ItemType Directory -Path $BuildRoot -Force | Out-Null

    & $Python -m PyInstaller --clean --noconfirm --distpath $BuildDist --workpath $BuildWork "FTHEC_ERP.spec"
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller falhou com codigo $LASTEXITCODE"
    }
}

$AppDir = Join-Path $BuildDist "FTHEC_ERP"
if (-not (Test-Path $AppDir)) {
    $AppDir = Join-Path $Root "dist\FTHEC_ERP"
}

$AppExe = Join-Path $AppDir "FTHEC_ERP.exe"
if (-not (Test-Path $AppExe)) {
    throw "Executavel nao encontrado em $AppExe"
}

$PackagedSeed = Join-Path $AppDir "_internal\seed\storage.db"
if (Test-Path $ReleaseSeed) {
    New-Item -ItemType Directory -Path (Split-Path $PackagedSeed) -Force | Out-Null
    Copy-Item -LiteralPath $ReleaseSeed -Destination $PackagedSeed -Force
    Write-Host "Seed de clientes no pacote: $PackagedSeed"
} else {
    Write-Host "Aviso: release\seed\storage.db nao encontrado; o pacote sera gerado sem clientes pre-cadastrados."
}

Write-Host "Executavel gerado: $AppExe"
Write-Host "Pasta do aplicativo: $AppDir"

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
    $SetupExe = Join-Path $Root "dist\installer\FTHEC_ERP_Setup_$ReleaseVersion.exe"
    if (Test-Path $SetupExe) {
        try {
            Remove-Item -LiteralPath $SetupExe -Force
        } catch {
            throw "Nao foi possivel substituir o instalador existente. Feche o arquivo se ele estiver aberto: $SetupExe"
        }
    }

    & $Iscc "/DSourceDir=$AppDir" "/DMyAppVersion=$ReleaseVersion" (Join-Path $Root "installer\FTHEC_ERP.iss")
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
