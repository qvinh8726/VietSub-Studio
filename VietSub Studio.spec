# -*- mode: python ; coding: utf-8 -*-
"""The one build recipe of VietSub Studio, for both layouts.

VIETSUB_BUILD_LAYOUT=onefile  (default) a single portable EXE. Releases ship this one:
                              tools/make_release.py packs it for the updater (see RELEASING.md).
VIETSUB_BUILD_LAYOUT=onedir   a folder with the EXE and its libraries beside it. It starts
                              faster because nothing is unpacked at launch.
"""
import os

LAYOUT = os.environ.get("VIETSUB_BUILD_LAYOUT", "onefile").strip().lower()
if LAYOUT not in ("onefile", "onedir"):
    raise SystemExit(f"VIETSUB_BUILD_LAYOUT must be onefile or onedir, not {LAYOUT!r}")

# UPX-packed executables are a common antivirus false positive, and with upx=True the
# result would depend on whether the build machine happens to have UPX installed.
USE_UPX = False

datas = [
    ('templates', 'templates'),
    ('vietsub/uploader/selectors.json', 'vietsub/uploader'),
    ('avatar.jpg', '.'),
    ('avatar.ico', '.'),
]

SUBSET_FONTS_DIR = os.environ.get("VIETSUB_SUBSET_FONTS_DIR", "").strip()
if SUBSET_FONTS_DIR:
    resolved_subset_dir = os.path.abspath(SUBSET_FONTS_DIR)
    if not os.path.isdir(resolved_subset_dir):
        raise SystemExit(f"VIETSUB_SUBSET_FONTS_DIR does not exist: {resolved_subset_dir}")
    expected_fonts = sorted(
        name for name in os.listdir(os.path.join('static', 'fonts'))
        if os.path.isfile(os.path.join('static', 'fonts', name))
    )
    missing_fonts = [
        name for name in expected_fonts
        if not os.path.isfile(os.path.join(resolved_subset_dir, name))
    ]
    if missing_fonts:
        raise SystemExit(f"VIETSUB_SUBSET_FONTS_DIR is missing font files: {', '.join(missing_fonts)}")
    for entry in sorted(os.listdir('static')):
        if entry == 'fonts':
            continue
        source_entry = os.path.join('static', entry)
        if os.path.isdir(source_entry):
            datas.append((source_entry, f'static/{entry}'))
        else:
            datas.append((source_entry, 'static'))
    datas.append((resolved_subset_dir, 'static/fonts'))
else:
    datas.append(('static', 'static'))


a = Analysis(
    ['app.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    # yt-dlp is imported lazily; yt_dlp_ejs holds the YouTube challenge scripts.
    hiddenimports=['webview', 'yt_dlp', 'yt_dlp_ejs', 'Cryptodome.PublicKey.ECC', 'Cryptodome.Signature.eddsa', 'Cryptodome.Hash.SHA512'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # Heavy speech/separation runtimes execute in an external Python worker only, and optional
    # models/providers stay outside the core even on a build host that has them installed.
    excludes=['edge_tts', 'audio_separator', 'onnxruntime', 'torch', 'torchaudio', 'demucs', 'Cryptodome.SelfTest', 'fontTools'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe_options = dict(
    name='VietSub Studio',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=USE_UPX,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    icon='avatar.ico',
    codesign_identity=None,
    entitlements_file=None,
)

if LAYOUT == "onefile":
    exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], **exe_options)
else:
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, **exe_options)
    coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=USE_UPX, upx_exclude=[], name='VietSub Studio')
