# macOS 版本适配方案

> 版本 v1.0 ｜ 2026-12-14 ｜ 对应 trainer 0.5.4
> 结论先行：**《平野孤鸿》在 macOS 上没有可运行的游戏版本，macOS 端不存在可注入/可读取的游戏进程，因此 macOS 版修改器在功能上无法可用。** 本方案说明硬约束、现有代码的跨平台程度、在该约束下能交付什么、以及若未来游戏出 macOS 版需要重做哪些部分。

---

## 1. 前置硬约束（实测，非推测）

### 1.1 游戏平台支持

Steam 商店 API（AppID `2656540`）实测返回：

```json
{"2656540":{"success":true,"data":{"platforms":{"windows":true,"mac":false,"linux":false}}}}
```

| 平台 | 游戏可运行 | 能否做对应修改器 |
| --- | --- | --- |
| Windows | 是 | 是（当前 0.5.4 即 Windows 版） |
| macOS | **否** | **否**：没有游戏进程，注入/读内存/执行 Lua 均无作用对象 |
| Linux | 否 | 否 |

### 1.2 为什么"移植修改器"绕不开这条约束

当前 trainer 的核心动作全部发生在**游戏进程内部**：

- DLL 注入到游戏进程 → 在游戏主线程 inline-hook `lua_pcall` 执行 Lua；
- 读取/改写游戏内存、枚举模块、扫描特征码；
- 全局热键钩子、游戏内覆盖层、离线补丁替换 `steam_api64.dll`。

macOS 上若没有游戏可启动，这些动作没有目标进程；即便把界面和壳子搬过去，所有功能也无从触发。**修改器的跨平台移植，前提是游戏先有对应平台构建。**

---

## 2. 现有代码跨平台程度盘点

### 2.1 已经跨平台、可直接复用的部分

| 模块 | 说明 |
| --- | --- |
| `trainer_ui_tk.py` / Tkinter GUI | 界面框架为 Tkinter，Python 标准库，macOS 原生可起；三栏布局、主题、i18n 不依赖平台 API |
| `lua_engine.py` / Lua 脚本封装 | 纯 Python 封装；脚本内容是游戏侧 Lua，与宿主平台无关 |
| `game_status.py` / `resource_defs.py` / `resource_editor.py` | 状态缓存、资源定义、映射表，纯数据与逻辑 |
| `ai/`（桥接/观测/动作 schema/LLM 客户端） | 纯 Python，跨平台 |
| `config.py` / `i18n.py` / `theme_manager.py` / `operation_history.py` / `preset_manager.py` / `save_codec.py` / `save_fields.py` | 配置、文案、主题、历史、预设、存档编解码，均为纯 Python |
| `hotkey_conflict.py` / `diagnostic.py`（纯逻辑部分） | 纯逻辑 |

### 2.2 已有平台守卫、非 Windows 会安全降级的部分

| 位置 | 现状 | 非 Windows 行为 |
| --- | --- | --- |
| `injector/__init__.py` 进程枚举 | `os.name != "nt"` 直接返回空；Toolhelp32 仅在函数内调用 | 返回空进程列表，不崩 |
| `hotkey_manager.py` | `sys.platform == 'win32'` 才调 `windll`；`keyboard` 库缺失 `HAS_KEYBOARD=False` | 热键禁用，不崩 |
| `offline_crack.py` | `platform.system() != "Windows"` 守卫，返回空进程集 | 离线补丁不可用 |
| `diagnostic.py` / `perf_optimizer.py` | `windll` 调用包在 `try/except` 内 | 非 Windows 抛 `AttributeError` 被吞，返回默认值，不崩 |
| `injector_client.py` | 注入器目录找不到时 `try_get_client` 降级返回 `(None, 原因)` | 不加载注入器，离线/存档等页面照常打开 |
| `transport.py`（注入器随行副本） | 命名管道为 Windows ctypes；已有文件轮询兜底；`msvcrt` 锁 `ImportError` 降级 | 非 Windows 不连管道，退文件兜底；定位不到注入器则不加载 |

### 2.3 Windows 专有、macOS 上不可用的能力清单

| 能力 | 实现位置 | macOS 状态 | 备注 |
| --- | --- | --- | --- |
| DLL 注入 / Lua 执行通道 | 注入器 `woldvein_injector0.4.7` + `injector_client.py` | 不可用 | macOS 需改为 dylib 注入（`DYLD_INSERT_LIBRARIES` / mach 端口），注入器仓重做 |
| 内存扫描 / AOB 特征码 | `aob_scanner.py`、`memory_scanner.py`、`process_handle_cache.py`、`address_validator.py` | 不可用 | 依赖 Windows 进程句柄 / `ReadProcessMemory`；主链当前未导入，仅测试引用 |
| 全局热键 | `hotkey_manager.py`（`keyboard` 库 + Win 钩子） | 不可用 | macOS 全局钩子机制不同，且键盘库不支持 |
| 游戏内覆盖层 | `overlay_controller.py` | 不可用 | 依赖 Windows 管道与窗口覆盖机制 |
| 离线补丁（替换 `steam_api64.dll`） | `offline_crack.py`、`assets/offline_crack/steam_api64.dll` | 不可用 | macOS 为 `libsteam_api.dylib`，且游戏无 mac 版 |
| 进程优先级 / 内存占用优化 | `perf_optimizer.py` | 部分不可用 | 进程枚举、`GlobalMemoryStatusEx`、`psapi` 为 Win API；非 Windows 返回默认值 |
| 进程监控 / 游戏运行检测 | `game_monitor.py`、`injector/__init__.py` | 不可用 | 进程枚举为 Win API |
| 单实例互斥体 | `main.py` | 已降级 | `os.name != "nt"` 直接返回，跨平台 |

### 2.4 通道层的跨平台差异

- **命名管道**：`transport.py` 用 ctypes 调 Windows `kernel32` 命名管道；macOS/Linux 无此机制。
- **文件轮询兜底**：命令/结果文件（`lua_cmd.txt` / `lua_result.txt`）+ 请求 ID 防串号 + 原子写入，这套机制是**跨平台可复用**的，非 Windows 可直接作为兜底通道。
- **跨进程文件锁**：`msvcrt` 仅 Windows；非 Windows 已 `ImportError` 退化为进程内锁。

---

## 3. 在当前约束下，macOS 端能交付什么

### 3.1 可以做到

- 修改器 GUI 在 macOS 上启动，界面、文案、主题、i18n、存档查看（离线只读）、预设、历史、设置等**与注入无关的页面**可用。
- 注入/监控/热键/覆盖层/离线补丁等页面明确标注"仅 Windows 可用"，并给出原因说明，而不是点击后崩溃或假成功。
- 打包为 macOS `.app` 结构（前提见 §5：需要 Mac 环境构建并签名）。

### 3.2 做不到（受硬约束限制）

- 在 macOS 上修改/读取《平野孤鸿》的任何游戏数据、执行 Lua、开创造模式、调资源、控 NPC、加速/暂停游戏。
- macOS 端任何依赖游戏进程内状态的实时功能（状态监控、城市面板、实时事件）。
- 用 Windows/Linux 机器直接产出可分发的 macOS 签名安装包。

---

## 4. 若未来游戏发布 macOS 版，需要重做的部分

> 仅作前置规划，当前不实施。

1. **注入通道重做**：Windows DLL 注入 → macOS dylib 注入；`lua_pcall` hook 改用 macOS 侧可行的符号导出 / 动态插桩方式。
2. **进程与内存接口**：`ReadProcessMemory` / 模块枚举 / 句柄管理 → macOS `mach_vm_read` / `task_for_pid` / `dyld` 模块遍历。
3. **通信通道**：命名管道 → Unix domain socket（或沿用文件轮询兜底）；跨进程锁 → `fcntl` 文件锁。
4. **热键 / 覆盖层**：改用 macOS 全局事件 API 与原生窗口层级。
5. **离线补丁**：`steam_api64.dll` → `libsteam_api.dylib`，签名与路径适配。
6. **打包签名**：macOS `.app` / `.dmg`，需要 Apple 开发者签名 + 公证（notarization），否则 Gatekeeper 拦截。

---

## 5. 打包与真机验证前提

| 项 | 现状 | 前置条件 |
| --- | --- | --- |
| 构建环境 | 本机 LC = Windows，vm = Linux | **需要一台 macOS（或 macOS CI runner）** 才能构建 `.app`/`.dmg` |
| 签名公证 | 无 Apple 开发者证书 | Apple 开发者账号 + 签名证书 + 公证凭证 |
| 真机验证 | 无 mac 设备、游戏无 mac 版 | 需 macOS 设备 + macOS 版游戏（当前不具备） |

> 当前 Windows 产物（0.5.4 `.exe` / Inno Setup 安装包）不受影响，继续仅面向 Windows。

---

## 6. 本次落地的代码加固项

为让 macOS 起壳更干净、能力边界清晰，本次在源码侧做最小加固（不改变 Windows 行为）。
验证环境为 Windows；非 Windows 行为为代码级推断，未在 mac/Linux 真机回归（见 §7）。

**已完成：**

1. **新增 `src/platform_info.py`**：统一平台探测与能力位（`is_windows / is_macos / is_linux`、`inject_supported / hotkey_supported / memory_scan_supported / overlay_supported / offline_patch_supported`），供 GUI 统一判断禁用与提示；附离线单测 `tests/test_platform_info.py`。
2. **补全平台守卫**：`diagnostic.py` 管理员权限检测先判平台再调用 `windll`；`perf_optimizer.py` 原有 `platform.system() != "Windows"` 守卫保持不变。消除依赖 `try/except` 吞异常的隐患。
3. **路径常量按平台降级**：`constants.py` 中 Windows 默认游戏路径 / 可执行名保持原值；非 Windows 给占位默认值，并标注游戏无 mac 版。

**后续步骤（未在本次实施）：**

4. **UI 禁用提示**：GUI 读取 `platform_info` 能力位，在非 Windows 隐藏/禁用注入类功能并展示原因。

### 6.1 不在本次范围

- 不实现 macOS dylib 注入通道、macOS 内存扫描、macOS 热键/覆盖层（§4）。
- 不在 Windows/Linux 机器上产出 macOS 安装包。
- 不改 Windows 版 0.5.4 既有行为与发布产物。

---

## 7. 风险与缺口

| 项 | 说明 |
| --- | --- |
| 硬约束风险 | 游戏若长期不出 macOS 版，macOS 端修改器始终只能是空壳，无实际功能 |
| 打包缺口 | 无 Mac 构建环境与开发者证书，当前无法出可分发 mac 包 |
| 验证缺口 | 无 macOS 真机、无 macOS 游戏，任何 mac 相关改动都无法真机回归 |
| 代码复用边界 | 存档编解码、资源映射、AI 桥接等纯逻辑可复用；注入/内存/进程相关不可直接移植 |
