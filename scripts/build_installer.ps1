param(
    [string]$PythonPath = ".\venv\Scripts\python.exe"
)

$ErrorActionPreference = "Stop"

function Resolve-InnoSetupCompiler {
    $candidates = @(
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "${env:ProgramFiles}\Inno Setup 6\ISCC.exe"
    )

    foreach ($candidate in $candidates) {
        if (Test-Path $candidate) {
            return $candidate
        }
    }

    return $null
}

function Sync-PackagedMsvcRuntime {
    param([string]$BundlePath)

    $qtBinPath = Join-Path $BundlePath "_internal\PyQt6\Qt6\bin"
    if (-not (Test-Path -LiteralPath $qtBinPath)) {
        throw "Packaged Qt runtime directory not found: $qtBinPath"
    }

    $runtimeNames = @(
        "concrt140.dll",
        "msvcp140.dll",
        "msvcp140_1.dll",
        "msvcp140_2.dll",
        "vcruntime140.dll",
        "vcruntime140_1.dll"
    )
    foreach ($runtimeName in $runtimeNames) {
        $source = Join-Path $env:SystemRoot "System32\$runtimeName"
        if (Test-Path -LiteralPath $source) {
            Copy-Item -LiteralPath $source -Destination (Join-Path $qtBinPath $runtimeName) -Force
        }
    }
}

$projectRoot = Split-Path -Parent $PSScriptRoot
$resolvedPythonPath = Join-Path $projectRoot $PythonPath.TrimStart('.\')

if (-not (Test-Path $resolvedPythonPath)) {
    throw "Python executable not found: $resolvedPythonPath"
}

Push-Location $projectRoot

try {
    Remove-Item -Recurse -Force .\build -ErrorAction SilentlyContinue
    Remove-Item -Recurse -Force .\dist -ErrorAction SilentlyContinue
    Remove-Item -Recurse -Force .\installer-output -ErrorAction SilentlyContinue

    & $resolvedPythonPath -m PyInstaller .\main.spec --noconfirm --clean
    Sync-PackagedMsvcRuntime -BundlePath (Join-Path $projectRoot "dist\VidLingo Studio")

    $isccPath = Resolve-InnoSetupCompiler
    if (-not $isccPath) {
        Write-Host "PyInstaller build completed, but Inno Setup 6 was not found." -ForegroundColor Yellow
        Write-Host "Install Inno Setup 6 and run this script again to generate the installer EXE." -ForegroundColor Yellow
        exit 0
    }

    & $isccPath .\installer\VidLingoStudio.iss
    Write-Host "Installer created in .\installer-output\VidLingoStudioSetup.exe" -ForegroundColor Green
}
finally {
    Pop-Location
}
