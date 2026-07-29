# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules


project_root = Path.cwd()

datas = []
for source, target in (
    (project_root / "assets", "assets"),
    (project_root / "src" / "app" / "ui" / "assets" / "logo.png", "app/ui/assets"),
    (project_root / "release" / "seed" / "storage.db", "seed"),
):
    if source.exists():
        datas.append((str(source), target))

hiddenimports = (
    collect_submodules("app.api")
    + collect_submodules("app.db")
    + collect_submodules("fastapi")
    + collect_submodules("starlette")
    + collect_submodules("uvicorn")
    + collect_submodules("reportlab.graphics.barcode")
    + collect_submodules("sqlalchemy.dialects.sqlite")
    + [
        "aiosqlite",
        "h11",
        "sqlalchemy.dialects.sqlite.aiosqlite",
        "uvicorn",
        "uvicorn.lifespan.on",
        "uvicorn.protocols.http.auto",
        "uvicorn.protocols.websockets.auto",
        "uvicorn.loops.auto",
        "app.api.server",
        "app.api.routers.products",
        "app.api.routers.sales",
        "app.api.routers.suppliers",
        "app.api.routers.reports",
    ]
)
hiddenimports = sorted(set(hiddenimports))

a = Analysis(
    ["src/app/main.py"],
    pathex=[str(project_root / "src")],
    binaries=[],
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
    name="FTHEC_ERP",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="FTHEC_ERP",
)
