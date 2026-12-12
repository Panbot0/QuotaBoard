# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_all

datas = [
    ('source/app/web/index.html', 'app/web'),
    ('source/app/assets/quota.ico', 'app/assets'),
    ('source/app/assets/grok.png', 'app/assets'),
    ('source/app/assets/providers', 'app/assets/providers'),
]
binaries = []
hiddenimports = ['pystray._win32', 'PIL._tkinter_finder', 'tkinter']
tmp_ret = collect_all('webview', include_py_files=False)
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]
tmp_ret = collect_all('uvicorn', include_py_files=False)
datas += tmp_ret[0]; binaries += tmp_ret[1]
hiddenimports += [
    h for h in tmp_ret[2]
    if not any(p in h for p in ('uvloop', 'httptools', 'websockets', 'watchfiles'))
]

EXCLUDES = [
    'tzdata',  # Timestamps use the OS clock and explicit UTC offsets.
    # Optional documentation, terminal formatting and alternate JSON backends.
    'email_validator', 'rich', 'pygments', 'orjson', 'ujson',
    # Heavy scientific / test / packaging libs pulled transitively (e.g. Pillow -> numpy/OpenBLAS ~36 MB)
    'numpy', 'scipy', 'pandas', 'matplotlib', 'pytest', '_pytest', 'py',
    'IPython', 'jupyter', 'notebook', 'setuptools', 'pkg_resources', 'distutils',
    'pip', 'wheel', 'lib2to3', 'pydoc', 'doctest',
    # Unused non-Windows GUI toolkits
    'PyQt5', 'PyQt6', 'PySide2', 'PySide6', 'qtpy', 'wx', 'gi', 'gtk', 'cairo', 'cefpython3',
    # Unused uvicorn optional extras & stdlib modules
    'uvloop', 'httptools', 'websockets', 'watchfiles', 'yaml',
    'PIL.ImageQt', 'PIL.ImageShow', 'PIL.SpiderImagePlugin', 'PIL.FpxImagePlugin', 'PIL.MicImagePlugin',
    'xmlrpc', 'turtle', 'turtledemo', 'idlelib', 'ensurepip', 'venv', 'curses',
]

a = Analysis(
    ['source/main.py'],
    pathex=['source'],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
    optimize=0,
)

# Tk only draws the widget. Avoid extracting hundreds of Tcl clock zone files.
a.datas = [entry for entry in a.datas
           if not entry[0].replace('\\', '/').startswith('_tcl_data/tzdata/')]

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='QuotaBoard',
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
    icon='source/app/assets/quota.ico',
    version='file_version_info.txt',
)
