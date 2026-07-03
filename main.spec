# -*- mode: python ; coding: utf-8 -*-

import shutil
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_dynamic_libs, copy_metadata


project_root = Path(SPEC).resolve().parent
bundle_name = 'VidLingo Studio' if sys.platform.startswith('win') else 'vidlingo-studio'

hiddenimports = [
    'vlc',
    'sentencepiece',
    'transformers.models.nllb.tokenization_nllb',
    'transformers.models.m2m_100.modeling_m2m_100',
    'transformers.generation.utils',
    'app.translator.process_client',
    'app.translator.worker',
]

binaries = []
binaries += collect_dynamic_libs('torch')
binaries += collect_dynamic_libs('tokenizers')

datas = [(str(project_root / 'models'), 'models')]
if sys.platform.startswith('win'):
    datas.append((str(project_root / 'vlc_path'), 'vlc_path'))
    ffmpeg_path = shutil.which('ffmpeg.exe') or shutil.which('ffmpeg')
    if not ffmpeg_path:
        raise SystemExit('FFmpeg is required to build the Windows package.')
    datas.append((ffmpeg_path, '.'))
datas += copy_metadata('transformers')
datas += copy_metadata('tokenizers')
datas += copy_metadata('sentencepiece')
datas += copy_metadata('torch')


a = Analysis(
    ['main.py'],
    pathex=[str(project_root)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=bundle_name,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name=bundle_name,
)
