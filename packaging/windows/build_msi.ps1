param(
    [string]$Version = "",
    [switch]$SkipPyInstaller
)

$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RootDir = Split-Path -Parent (Split-Path -Parent $ScriptDir)
Set-Location $RootDir

if (-not $Version) {
    $InitFile = Join-Path $RootDir "aurora_borealis\__init__.py"
    $Match = Select-String -Path $InitFile -Pattern '__version__\s*=\s*"([^"]+)"' | Select-Object -First 1
    if (-not $Match) {
        throw "Could not extract __version__ from $InitFile"
    }
    $Version = $Match.Matches[0].Groups[1].Value
}
$Version = $Version.TrimStart("v")

if (-not $SkipPyInstaller) {
    Write-Host "[1/3] Building PyInstaller bundle for Aurora Borealis v$Version..."
    python -m PyInstaller --noconfirm --clean packaging/aurora_borealis.spec
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller build failed with exit code $LASTEXITCODE"
    }
}

$DistDir = Join-Path $RootDir "dist\AuroraBorealis"
$ExePath = Join-Path $DistDir "AuroraBorealis.exe"
if (-not (Test-Path $ExePath)) {
    throw "PyInstaller output executable not found: $ExePath"
}

Write-Host "[2/3] Smoke-testing frozen executable..."
& $ExePath --help
if ($LASTEXITCODE -ne 0) {
    throw "Smoke test failed with exit code $LASTEXITCODE"
}

$WxsPath = Join-Path $ScriptDir "aurora_borealis.wxs"
$IconPath = Join-Path $RootDir "aurora_borealis\assets\aurora-borealis.ico"
$OutMsi = Join-Path $RootDir "dist\Aurora-Borealis-$Version-windows-x64.msi"

$ExtList = (& wix extension list -g 2>$null | Out-String)
if ($ExtList -notmatch "WixToolset\.UI\.wixext") {
    Write-Host "Adding WiX UI extension (WixToolset.UI.wixext/5.0.2)..."
    wix extension add -g WixToolset.UI.wixext/5.0.2
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to add WixToolset.UI.wixext/5.0.2"
    }
}

Write-Host "[3/3] Building MSI installer $OutMsi via WiX..."
wix build -arch x64 `
    -ext WixToolset.UI.wixext `
    -d "Version=$Version" `
    -d "DistDir=$DistDir" `
    -d "IconPath=$IconPath" `
    "$WxsPath" `
    -o "$OutMsi"
if ($LASTEXITCODE -ne 0) {
    throw "WiX MSI build failed with exit code $LASTEXITCODE"
}

Write-Host "Successfully built: $OutMsi"
