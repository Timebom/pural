#Requires -Version 5.1
Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$RootDir = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $RootDir

function Invoke-Checked {
    param(
        [Parameter(Mandatory = $true)][string]$Command,
        [Parameter(ValueFromRemainingArguments = $true)][string[]]$Args
    )
    & $Command @Args
    if ($LASTEXITCODE -ne 0) {
        throw "Command failed with exit code ${LASTEXITCODE}: $Command $($Args -join ' ')"
    }
}

$Version = (& uv run python -c "import tomllib, pathlib; print(tomllib.loads(pathlib.Path('pyproject.toml').read_text(encoding='utf-8'))['project']['version'])").Trim()
if ($LASTEXITCODE -ne 0 -or -not $Version) {
    throw "Could not read project version from pyproject.toml"
}

Write-Host "==> Building all-in-one Pural Desktop v${Version} (Windows)"

# 1. Build & verify portable Python backend (dist\pural) + Svelte UI + unit test suite
& (Join-Path $PSScriptRoot "package.ps1")

if (-not (Test-Path "dist\pural\pural.exe" -PathType Leaf)) {
    throw "Expected PyInstaller backend at dist\pural\pural.exe"
}

# 2. Build native Tauri v2 Windows installers (.exe NSIS / .msi) with dist\pural embedded
Write-Host "==> Building native Tauri v2 desktop bundle (embedding dist\pural)..."
Invoke-Checked bun run --cwd ui tauri build --config src-tauri\tauri.bundle.json

# 3. Collect installers into dist\desktop\ with SHA-256 checksums
$OutDir = Join-Path "dist" "desktop"
$BundleRoot = Join-Path "ui" "src-tauri\target\release\bundle"
if (Test-Path $OutDir) {
    Remove-Item $OutDir -Recurse -Force
}
New-Item -ItemType Directory -Path $OutDir | Out-Null

$Artifacts = Get-ChildItem -Path $BundleRoot -Recurse -File | Where-Object {
    $_.Extension -in @(".exe", ".msi")
}

if (-not $Artifacts) {
    Write-Warning "No .exe or .msi installers found under $BundleRoot"
} else {
    foreach ($File in $Artifacts) {
        $Dest = Join-Path $OutDir $File.Name
        Copy-Item $File.FullName $Dest -Force
        $Hash = (Get-FileHash -Path $Dest -Algorithm SHA256).Hash.ToLowerInvariant()
        "${Hash}  $($File.Name)" | Set-Content -Path "${Dest}.sha256" -Encoding Ascii
    }
    Write-Host "==> Done! Collected $($Artifacts.Count) desktop installer(s) in ${OutDir}\:"
    Get-ChildItem $OutDir | Format-Table Name, Length -AutoSize
}
