param(
    [string]$Image = "ubuntu:22.04"
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot

docker version *> $null
if ($LASTEXITCODE -ne 0) {
    throw "Docker Desktop is not running. Start it and retry."
}

$buildCommand = @'
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
export PIP_NO_CACHE_DIR=1
apt-get update
apt-get install -y --no-install-recommends \
    binutils \
    build-essential \
    ca-certificates \
    dpkg-dev \
    ffmpeg \
    libegl1 \
    libgl1 \
    libglib2.0-0 \
    libvlc-dev \
    patchelf \
    python3 \
    python3-dev \
    python3-pip \
    python3-venv \
    vlc
python3 -m venv /tmp/vidlingo-venv
/tmp/vidlingo-venv/bin/python -m pip install --upgrade pip wheel
/tmp/vidlingo-venv/bin/python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
/tmp/vidlingo-venv/bin/python -m pip install -r /workspace/requirements.txt pyinstaller
bash /workspace/scripts/build_linux_package.sh /tmp/vidlingo-venv/bin/python
'@

$dockerArgs = @(
    "run",
    "--rm",
    "--volume", "${projectRoot}:/workspace",
    "--workdir", "/workspace",
    $Image,
    "bash", "-lc", $buildCommand
)
& docker @dockerArgs

if ($LASTEXITCODE -ne 0) {
    throw "Linux package build failed."
}
