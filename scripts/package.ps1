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

$ArchRaw = if ($env:PROCESSOR_ARCHITECTURE) { $env:PROCESSOR_ARCHITECTURE.ToLowerInvariant() } else { "amd64" }
$ArchName = switch ($ArchRaw) {
    "amd64" { "x86_64" }
    "x64"   { "x86_64" }
    default { $ArchRaw }
}

$Version = (& uv run python -c "import tomllib, pathlib; print(tomllib.loads(pathlib.Path('pyproject.toml').read_text(encoding='utf-8'))['project']['version'])").Trim()
if ($LASTEXITCODE -ne 0 -or -not $Version) {
    throw "Could not read project version from pyproject.toml"
}

Write-Host "==> Building Pural v${Version} (windows-${ArchName})"

if (Test-Path "ui" -PathType Container) {
    Write-Host "==> Building Svelte 5 UI bundle with Bun..."
    & bun install --cwd ui --frozen-lockfile
    if ($LASTEXITCODE -ne 0) {
        Invoke-Checked bun install --cwd ui
    }
    Invoke-Checked bun run --cwd ui check
    Invoke-Checked bun run --cwd ui build
}

Write-Host "==> Running unit test suite..."
Invoke-Checked uv run pytest -q

Write-Host "==> Building portable PyInstaller bundle..."
Invoke-Checked uv run --group packaging pyinstaller --noconfirm --clean packaging/pural.spec

$BundleDir = Join-Path "dist" "pural"
$InternalDir = Join-Path $BundleDir "_internal"
$PiperPhontab = Join-Path $InternalDir "piper\espeak-ng-data\phontab"
$EspeakPhontab = Join-Path $InternalDir "espeakng_loader\espeak-ng-data\phontab"
$UiIndex = Join-Path $InternalDir "ui\dist\index.html"
$IntentCnn = Join-Path $InternalDir "assistant\data\intent_cnn.npz"

Write-Host "==> Verifying bundled runtime data..."
if (-not (Test-Path $EspeakPhontab -PathType Leaf)) {
    throw "Missing required bundled asset: $EspeakPhontab"
}
if (-not (Test-Path $PiperPhontab -PathType Leaf)) {
    Write-Host "    Note: $PiperPhontab not bundled separately; Piper will use espeakng_loader\espeak-ng-data fallback."
}
if (-not (Test-Path $UiIndex -PathType Leaf)) {
    throw "Missing required bundled asset: $UiIndex"
}
if (-not (Test-Path $IntentCnn -PathType Leaf)) {
    throw "Missing required bundled asset: $IntentCnn"
}

Copy-Item "src\config.yaml" (Join-Path $BundleDir "config.example.yaml") -Force
Copy-Item "scripts\download_models.py" (Join-Path $BundleDir "download_models.py") -Force
Copy-Item "LICENSE" (Join-Path $BundleDir "LICENSE") -Force
Copy-Item "README.md" (Join-Path $BundleDir "README.md") -Force

$ArchiveName = "pural-${Version}-windows-${ArchName}.zip"
$ArchivePath = Join-Path "dist" $ArchiveName
$ChecksumPath = "${ArchivePath}.sha256"

if (Test-Path $ArchivePath) {
    Remove-Item $ArchivePath -Force
}
Compress-Archive -Path $BundleDir -DestinationPath $ArchivePath -CompressionLevel Optimal

$Hash = (Get-FileHash -Path $ArchivePath -Algorithm SHA256).Hash.ToLowerInvariant()
"${Hash}  ${ArchiveName}" | Set-Content -Path $ChecksumPath -Encoding Ascii

Write-Host "==> Done!"
Write-Host "    Bundle:   $(Join-Path $BundleDir 'pural.exe')"
Write-Host "    Archive:  ${ArchivePath}"
Write-Host "    Checksum: ${ChecksumPath}"
Write-Host "    Models are kept separate - run '.\pural.exe --download-models' on target machine."
