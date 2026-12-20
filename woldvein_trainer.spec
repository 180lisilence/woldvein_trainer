# -*- mode: python ; coding: utf-8 -*-
import os
import sys

block_cipher = None

# SPECPATH 由 PyInstaller 注入：本 spec 文件所在目录（即项目根），勿硬编码绝对路径
PROJECT_DIR = os.path.abspath(SPECPATH) if 'SPECPATH' in globals() else os.path.dirname(os.path.abspath(__file__))

# 随行 DLL 由独立 DLL 编译作业 / 本地打包产出，源码树与 CI 检出可能不带 dist/。
# 仅在 DLL 实际存在时打入；缺失时 EXE 仍可独立构建，DLL 作为随行 sidecar 单独分发。
_datas = [
    ('assets', 'assets'),
    ('locales', 'locales'),
    ('presets', 'presets'),
    ('config.json', '.'),
    # Tcl/Tk 脚本库内嵌在 tcl90/tcl9tk90 共享库 zipfs 内，与已发版 004 包一致，无需额外收集。
]
_dll_src = os.path.join(PROJECT_DIR, 'dist', 'woldvein_trainer.dll')
if os.path.isfile(_dll_src):
    _datas.insert(0, ('dist/woldvein_trainer.dll', 'dist'))

_overlay_src = os.path.join(PROJECT_DIR, 'dist', 'woldvein_overlay.dll')
if os.path.isfile(_overlay_src):
    _datas.insert(0, ('dist/woldvein_overlay.dll', 'dist'))

a = Analysis(
    ['main.py'],
    pathex=[PROJECT_DIR],
    binaries=[],
    datas=_datas,
    hiddenimports=[
        'tkinter',
        'tkinter.ttk',
        'tkinter.scrolledtext',
        'tkinter.messagebox',
        'tkinter.filedialog',
        'src.constants',
        'src.config',
        'src.logger',
        'src.lua_engine',
        'src.lua_lib',
        'src.resource_editor',
        'src.resource_defs',
        'src.creative_mode',
        'src.advanced_tools',
        'src.cheat_tools',
        'src.world_tools',
        'src.npc_controller',
        'src.save_codec',
        'src.save_fields',
        'src.game_status',
        'src.game_monitor',
        'src.hotkey_defs',
        'src.hotkey_manager',
        'src.injector',
        # v0.4.6 新增模块
        'src.input_validator',
        'src.atomic_file',
        'src.preset_manager',
        'src.diagnostic',
        'src.operation_history',
        'src.process_handle_cache',
        'src.overlay_controller',
        'src.notify_bus',
        'src.notify_overlay',
        'src.notify_game',
        'src.aob_scanner',
        'src.auto_updater',
        'src.address_validator',
        'src.hotkey_debouncer',
        'src.emergency_stop',
        'src.i18n',
        'src.lua_explorer',
        'src.transaction',
        'src.nonlinear_history',
        'src.startup_optimizer',
        'src.log_enhancer',
        'src.hotkey_conflict',
        'src.theme_manager',
        'src.crash_report',
        'src.offline_crack',
        'src.perf_optimizer',
        # v0.5.0 离线后端模块
        'src.event_bus',
        'src.game_context',
        'src.plugin_loader',
        'src.script_manager',
        'src.memory_scanner',
        'src.console_bridge',
        'src.integrity',
        'src.last_command',
        'src.history_persistence',
        'src.lua_result',
        'src.health_check',
        'src.injector_client',
        # v0.5.4 本地模型决策后端骨架（建议模式预留）
        'src.ai',
        'src.ai.observation',
        'src.ai.action_schema',
        'src.ai.llm_client',
        'src.ai.agent_loop',
        'src.ai.bridge',
        'keyboard',
        'tkinter.simpledialog',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='woldvein_trainer',
    icon=os.path.join(PROJECT_DIR, 'assets', 'app.ico'),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    # UPX 压缩常被杀软误报、且每次启动还要解压，这里关闭
    upx=False,
    upx_exclude=[],
    # 默认解压到系统 TEMP（与已发版 004 包一致）；本机 TEMP/SD/SA 经旧包实测正常。
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
