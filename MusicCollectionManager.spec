# -*- mode: python ; coding: utf-8 -*-
"""Spec do PyInstaller — executável do Music Collection Manager.

Build (na raiz do projeto):
    pyinstaller --noconfirm MusicCollectionManager.spec

Resultado em ``dist/MusicCollectionManager/`` (onedir — inicia rápido e
não precisa de extração). Os assets (ícones/temas SVG) vão para
``_internal/assets`` e são lidos por ``app.core.paths.assets_dir()``.
"""

block_cipher = None

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=[
        # ícones, temas QSS e demais assets usados em runtime
        ("assets", "assets"),
    ],
    hiddenimports=[
        # SQLAlchemy precisa do dialeto SQLite explicitamente
        "sqlalchemy.dialects.sqlite",
        # migrações usadas em runtime (import dinâmico em migrations.py)
        "alembic",
        "alembic.config",
        "alembic.command",
        # bibliotecas importadas dentro de funções
        "mutagen",
        "mutagen.id3",
        "mutagen.flac",
        "mutagen.oggvorbis",
        "mutagen.mp4",
        "openpyxl",
        "PIL",
        "PIL.Image",
        "httpx",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # não usadas pelo aplicativo (reduz o tamanho do build)
        "tkinter",
        "PyQt5",
        "PyQt6",
        "pytest",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MusicCollectionManager",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=False,  # aplicação gráfica (sem janela de console)
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="MusicCollectionManager",
)
