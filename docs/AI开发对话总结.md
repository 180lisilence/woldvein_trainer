# AI 开发对话总结记录 — woldvein Trainer

> 本文档汇总 AI 辅助开发本工程期间的协作方式、承担模块、典型问题修复轨迹与沉淀的工程约定。
> 记录口径：只写可由仓库源码、测试与变更日志核实的事实；真机未闭环项明确标注，不冒充完成。

---

## 一、协作背景

- **工程对象**：西山居城建经营游戏《平野孤鸿》(BalladsOfHongye, AppID 2656540) 的 Windows 桌面修改器 + 独立注入器。
- **双仓结构**：
  - `woldvein_trainer`：Python/tkinter GUI 与后端业务模块
  - `woldvein_injector`：注入、管道、进程枚举、AOB 扫描、注入 DLL（C 源）
- **开发环境**：Windows x64 本机；离线可跑的部分在本机静态闭环，需真实游戏进程 / 图形会话 / 注入通道的项登记为真机阻塞。
- **协作模式**：AI 在既有代码基线上做静态分析、离线单测、CI 修复与模块补强；版本演进、打包投递与真机验收由人确认后执行。

---

## 二、AI 承担 / 补强的模块

### 修改器仓（trainer）

| 模块 | AI 工作内容 |
| --- | --- |
| `save_codec.py` | 逆向复刻 `.boh` 正文编解码（rol3 / ror3 + 16 字节块反转），离线回环校验 |
| `save_fields.py` | 存档字段只读映射：时间 / 环境 / 资源 SourceID 与 CID 角色，兼容旧档数组与新档字典 |
| `npc_controller.py` | 单个 NPC 受控操作：详情 / 传送 / 走向 / 朝向 / 显隐 / 职业 / 岗位 / 喊话 / 销毁 / 相机定位，配套离线单测 |
| `aob_scanner.py` | 抽出 `_scan_regions`，`scan_module` 按模块基址 / 大小区间扫描，取不到基址降级全内存 |
| `injector_client.py` / `injector/__init__.py` | 透传模块枚举 ex 接口；注入器不可用时的降级 shim；`try_get_client()` 绝不抛异常 |
| `process_handle_cache.py` | psutil 模块级可选导入，缺失 / 异常时降级不抛 ImportError |
| 测试套件 | AOB 区间扫描 / 模块限定 / 降级；进程存活 no-psutil / 缺号 PID / 异常降级；存档编解码与字段映射用例 |

### 注入器仓（injector）

| 模块 | AI 工作内容 |
| --- | --- |
| `injector/__init__.py` | `MODULEINFO` 结构 + `get_process_modules_ex`（psapi `GetModuleInformation`）；旧 `get_process_modules` 复用 ex 仅取名称 |
| `aob_scanner.py` | 与修改器侧对齐的区间扫描 / 降级全内存逻辑 |
| `process_handle_cache.py` | psutil 可选导入与判空降级 |
| `process_handle_cache` / `diagnostic` / `__init__` | 逐一核对 psutil 导入兜底，缺包时自动降级到 Toolhelp32 或裸接口 |
| `requirements.txt` | 声明 psutil>=5.9.0（可选增强），CI 从 requirements 安装 |
| 测试套件 | 与修改器侧对称的 AOB 离线用例；缓存降级用例；test 作业改 unittest discover 覆盖全部用例 |

---

## 三、典型问题修复轨迹

### 1. CI 编译不出 DLL
- **现象**：CI `build_dll` 产不出 DLL 产物。
- **根因**：① vcvars 路径硬编码 `2022\Enterprise`，runner 实为 VS18，`cl` 未进 PATH；② C 源在独立公开注入器仓，编译命令却在修改器目录找不存在的源路径。
- **修复**：vswhere 动态定位 VS 安装路径；跨仓检出注入器源码；release 作业去掉产物下载的容错（缺失即阻断）。

### 2. 注入器仓 EXE 打包失败
- **现象**：EXE 打包作业失败，产物缺失。
- **根因（三层）**：① build 作业残留修改器仓逻辑，判断 / 编译不存在的 spec 与入口文件；② 第三方依赖 psutil 未在 CI 安装、spec hiddenimports 未声明；③ 存活判定函数内硬 `import psutil` 无 ImportError 兜底。
- **修复**：build 作业直接使用注入器 spec 与入口名；CI 加装 psutil 并写入 requirements；spec hiddenimports 补 psutil；改为模块级可选导入 + 判空降级；spec 的 DLL datas 改为存在才打入。

### 3. 打包产物启动即崩（v0.5.0 遗留）
- **现象**：onefile EXE 双击秒退，提示「未找到 woldvein_injector v0.4.7」。
- **根因（三层叠加）**：模块级求值打断 import；spec 漏资源与 hiddenimports；UPX 触发误报与重复解压。
- **修复**：注入器定位增加 frozen 分支与不抛异常的 `try_get_client`；资源查找「exe 旁优先、`_MEIPASS` 回退」；关闭 UPX。

### 4. 通信竞态串号
- **现象**：多页同时定时刷新时，结果 JSON 串号。
- **修复**：单一状态刷新 worker 共享同一次 Lua 查询；请求 ID 双向校验，不匹配即跳过。

### 5. 可选依赖裸环境崩溃隐患
- **现象**：psutil 未安装时，部分模块在函数内直接 `import psutil`，ImportError 不被后续 except 捕获。
- **修复**：统一改为模块级 `try import` 判空降级；补齐对应离线用例。

---

## 四、沉淀的工程约定

1. **定义源唯一**：资源项 / 热键以 `resource_defs.py` / `hotkey_defs.py` 为唯一来源，配置、预设、文档向其对齐。
2. **版本号唯一源**：`src/constants.py::APP_VERSION`，打包脚本自动读取，发新版只改一处。
3. **证据驱动**：功能与字段结论须有逆向证据或真机读取支撑；未确认的 API 一律先「探查」输出真实字段再操作。
4. **离线单测优先**：可离线闭环的逻辑用替身 / 临时目录 / 回环写测试；需真机的用例按预期 skip，不冒充通过。
5. **真机项显式登记**：必须真实进程 / 图形会话 / 注入通道才能闭环的项，进入阻塞清单（B1–B10），标注静态现状与所需环境。
6. **降级优先**：可选增强依赖（psutil 等）缺失时模块自动降级，不阻断主流程；注入器不可用时离线 / 优化 / 存档页面照常可用。
7. **安全边界**：纯内存操作不改磁盘；`pcall` 保护 Lua 执行；仅限单机离线，不做反作弊绕过、不接联机。

---

## 五、验证基线（离线）

| 仓 | 离线回归 | CI 作业 |
| --- | --- | --- |
| woldvein_trainer | 228 passed / 9 skipped | test / lint / EXE / DLL 全绿 |
| woldvein_injector | 31 passed | test / lint / DLL / EXE 全绿 |

- 9 个 skipped 为需真实游戏 / 注入通道 / 图形会话的用例。
- 两仓工作区干净，本地与远端 main 一致，无误忽略的源码文件。

---

## 六、局限与未闭环

- 存档写回仅离线回环 + 备份 + JSON 校验，未真机进档；UI 尚未暴露写回入口；人口 SourceID 7/8 读数疑似互换待运行时核对。
- Overlay DX11 / ImGui、注入通道真机往返、自动更新端到端、性能基准、DLL 工具链产物比对、面板可视绑定、AOB 基址真机标定、兜底常量真机校准均待真机环境。
- `overlay.c` 仍是未完成 ImGui 框架，CI 不编译。
- 历史死代码（0.3 / 0.4.1 旧 runtime）未纳入当前仓；旁支工具（引擎优化包、早期插件框架实验）与逆向素材不在产品仓内。

---

## 七、后续对话 / 交接约定

- 续做同一工程时，优先复用已加载上下文；开工先核对执行环境与目标目录，不跨目录操作。
- 代码改动后先跑离线回归，0 错误再走打包 / 投递；真机项补齐后回填阻塞清单结果。
- 版本演进、市场投递、Release 归档按既有偏好直接执行；涉及新仓组织或范围扩大时先对齐口径。
