# 图纸识别归档中枢 V3.0 — 完整交付包

> 全 Python 技术栈 · 7+1 模块代码骨架 · OCR 插件真引擎离线内置 · 目标机零下载

## 一、包内容

```
图纸识别归档中枢-V3.0/
├── README.md                         本文件
├── 图纸识别归档中枢-模块化开发计划.md   V3.0 设计 + 实现状态附录
├── 图纸识别归档中枢-界面预览.html       8 页暖色高保真原型（浏览器直接打开）
├── 图纸识别归档中枢-风险深度分析与决策清单.md
└── DrawingArchiveHub/
    ├── pyproject.toml                 统一依赖 / pytest 配置
    ├── src/                           7+1 模块源码
    │   ├── arch_contracts/            契约层（接口冻结）
    │   ├── mod_ingest/                来源扫描 / 哈希 / 归口 / 去重
    │   ├── mod_recognition/           识别链路 5 Provider 编排
    │   ├── mod_scheduler/             任务队列 / 重试 / 断点 / 限速
    │   ├── mod_archive/               命名 / 版本判定 / 转人工
    │   ├── mod_audit/                 记录 / 追溯 / 报表
    │   ├── mod_api/                   FastAPI 只读对外 API
    │   └── ocr-service/               OCR 插件（完整离线包）
    └── tests/                         57 项单测 + 端到端脚本
```

## 二、已实现模块

| 模块 | 状态 | 独立验证入口 |
|---|---|---|
| Arch.Contracts | 已实现 | `python -m arch_contracts.verify` |
| Mod.Ingest | 已实现 | `python -m mod_ingest.cli verify <目录>` |
| Mod.Recognition | 已实现(全 Stub) | `python -m mod_recognition.cli verify <图片>` |
| Mod.Scheduler | 已实现 | `python -m mod_scheduler.cli` |
| Mod.Archive | 已实现 | `python -m mod_archive.cli` |
| Mod.Audit | 已实现 | `python -m mod_audit.cli` |
| Mod.Api | 已实现(FastAPI 只读) | `python -m mod_api.cli` |
| Ocr.Service | 已实现(真引擎内置) | 双击 `一键自检.bat` |

## 三、Windows 快速启动（目标机无需 Python）

### 主入口：启动器（推荐）

双击 `DrawingArchiveHub\launcher\图纸识别归档中枢启动器.exe`（当前版本 **v4.3.0**，右键属性可见文件/产品版本 4.3.0.0），点「启动工作台」：

- 自动启动 OCR 服务并轮询 `/health` 判就绪
- 自动打开 V4 Web 工作台（默认 `http://127.0.0.1:8811/`，端口可在「服务控制」页改）
- 同一窗口还提供环境检查、下载更新、数据管理、OCR 检查、日志诊断
- 关闭窗口只是缩到托盘，再双击 exe 会唤醒原窗口，不会新开
- 图标矢量源与多尺寸 ICO 位于 `DrawingArchiveHub\launcher\assets\`，EXE 文件图标、窗口图标、托盘图标共用；重新打包用 `DrawingArchiveHubLauncher.spec`

首次使用若缺运行时，在启动器「下载与更新」页配好 GitHub/WebDAV 更新源后点「在线一键部署 OCR」：自动拉取运行时、wheels/模型、离线安装依赖并复检；同页也可用本地 zip 单独部署 Web / OCR 资源（覆盖前自动备份），或用下面的备份脚本补齐。部署完成后启动器会自动把归档目录对接到 `ocr-service/data/archive`。

「下载与更新」页支持配置 GitHub Releases / WebDAV 源，点「保存更新源」持久化配置，并可勾选「自动检测」在启动时后台检查更新。

「数据管理」页可配置自定义归档目录（只读统计与打开，不修改其内容），清空数据不会触及该目录；部署 Web/OCR 后会自动对接默认归档目录。「数据管理」页危险操作统一提供「删除 OCR」（整体隔离 ocr-service）、「删除 Web」（隔离两个界面文件）、「清空数据」和「恢复最近项」，全部可从隔离区恢复；设置页危险区只做入口引导，避免重复。

### 备份启动方式（启动器不可用时使用）

进入 `DrawingArchiveHub\ocr-service\`：

- 双击 `一键安装.bat`：纯离线安装全部依赖（嵌入式 Python + 59 个 wheel）
- 双击 `一键自检.bat`：9 项冒烟自检 + 服务健康
- 双击 `启动服务.bat`：只启动 OCR 服务，浏览器访问 `http://127.0.0.1:8811/health`
- `python.bat` / `环境诊断.bat` / `下载运行时.bat`：底层排查用

也可双击项目根的 `图纸识别归档中枢-WebUI-V4.html` 独立查看界面（无服务时数据不可用）。

默认引擎由启动器固定为 `paddle`；用备份 bat 启动时默认 `stub`，切换真识别需在 bat 里设 `OCR_ENGINE=paddle` 后重启，首次加载模型约数秒，CPU 推理即可，无需 GPU/CUDA。

内置资源（全部离线，目标机零下载）：
- 嵌入式 Python 3.11.9（amd64）
- 59 个 wheel：`paddlepaddle 2.6.2` / `paddleocr 2.10.0` / `protobuf 3.20.2` / `numpy 2.4.6` / `fastapi 0.128.2` / `uvicorn 0.40.0` 等
- PaddleOCR 模型三件套：det / rec / cls（ch_PP-OCRv4 + mobile cls）

### 2）主中枢模块（需本机 Python 3.11 或使用 OCR 包内 runtime）

```bat
cd DrawingArchiveHub
python -m pytest tests\ -q                       :: 57 passed
python tests\e2e_test.py                         :: 端到端全链路
python -m mod_api.cli --port 5000                :: 起对外 API
python -m mod_ingest.cli verify <目录>           :: 模块独立验证
```

## 四、关键约束（改动前必读）

1. 所有 `.bat` 必须是 **GBK + CRLF**（已就位）。用 UTF-8 保存会导致双击无反应。
2. **不要升级 PaddleOCR 到 3.x**：API 不兼容，当前为 2.x 写法。
3. `protobuf 3.20.2`、`numpy 2.4.6` 版本已锁死，升级会崩。
4. 契约层 `arch_contracts` 的接口已冻结；变更接口须评审后执行 `python -m arch_contracts.verify --approve` 更新基线，否则自检失败。

## 五、已知限制

代码骨架已完成并全链路串通，以下属后续阶段、需真实 Windows 环境推进：
- 各 Provider 的真实现（分类/拆分/定位目前为轻量版，OCR 真引擎需 Windows 实测）
- 七步量化指标达标
- Windows 整套服务化安装包（可复用 OCR 离线方案）
- 真 OCR 端到端样本验收

## 六、GitHub 仓库说明

本仓库只发布源码、文档、Web UI 与 CI 工作流。OCR 离线运行资源（嵌入式 Python 3.11、59 个 wheel、PaddleOCR det/rec/cls 模型，合计约 1.3G，含多个 >100MB 单文件）超过 GitHub 单文件 100MB 限制，**未入库**；Windows 目标机请在本地依次运行 `DrawingArchiveHub\ocr-service\下载运行时.bat` 与 `一键安装.bat` 生成。

CI 工作流位于 `.github/workflows/ci.yml`：push / PR 到 `main` 时自动执行 Python 3.11 依赖安装、pytest（225 项通过，4 个依赖本机阈值的 real provider 用例在 CI 排除）、契约基线校验、WebUI 结构与内联 JS `node --check` 检查，以及 Windows 下的启动器下载/更新/维护/单实例冒烟测试。

## 七、OCR 离线资源的 GitHub 分发（启动器下载更新）

`runtime/`（约 880M）不入库也不上 Release：由 `下载运行时.bat` 从 python.org 在线组装 + `一键安装.bat` 离线装 wheel 得到。真正需要托管的只有两块，已支持从 GitHub Release 拉取：

- `wheels/`（61 个 win_amd64 wheel，打包后约 317M）→ `ocr-wheels.zip`
- `models/`（PaddleOCR det/rec/cls，打包后约 14M）→ `ocr-models.zip`

两种发布方式：

1. **CI 自动构建（推荐）**：GitHub Actions 页面手动运行 `Build OCR offline resources` 工作流（`.github/workflows/build-ocr-resources.yml`），自动从 python.org / PyPI / PaddleOCR 官方源重建资源，打包生成 `manifest.json`（含 SHA256）并上传到 Release tag `ocr-resources`。
2. **本地上传**：`python ocr-service/pack_resources.py` 生成 `release_out/`（含 manifest），再用 `gh release create ocr-resources release_out/*` 上传。

启动器侧已有配套实现：`launcher/update_sources.py` 的 `GitHubSource` 按 Release 附件 + `manifest.json` 解析下载地址与 SHA256，`launcher/downloader.py` 提供断点续传与校验。Release 单附件上限 2GB，公开仓库匿名可下载。

### 三条更新通道（启动器「下载与更新」页）

| 更新内容 | Release tag | 附件 | 工作流 |
| --- | --- | --- | --- |
| 启动器 exe | `launcher` | `launcher.zip` + `manifest.json` | `build-launcher.yml` |
| Web 工作台（V4 界面 + 服务源码） | `webui` | `webui.zip` + `manifest.json` | `build-webui.yml` |
| OCR 离线资源（wheels + 模型） | `ocr-resources` | `ocr-wheels.zip` / `ocr-models.zip` + `manifest.json` | `build-ocr-resources.yml` |

`launcher` / `webui` 两个 tag 的 manifest 是 `GitHubSource` 兼容格式（`version` / `file` / `sha256` / `size` / `notes`），启动器选 **GitHub Releases** 源、填仓库 `c1as/drawing-archive-hub` 和对应 Tag 即可自动解析、校验并应用更新。`ocr-resources` 的 manifest 为多文件清单（`files[]`，每项 `name / size / sha256 / path`），需在启动器「直链/本地」下逐个填写附件地址与对应 SHA256。所有 zip 均由启动器 `downloader.py` 断点续传下载，`data/` `runtime/` `models/` `wheels/` 受保护不被覆盖。

发布新版本：在 Actions 页手动运行对应工作流，或推送 `v*` tag 同时触发启动器与 Web 两个打包工作流。统一打包脚本为 `scripts/make_update_package.py`，本地也可直接调用生成更新包。
