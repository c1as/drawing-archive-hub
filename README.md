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

### 1）OCR 插件（8811 端口）

进入 `DrawingArchiveHub\ocr-service\`：

- 双击 `一键安装.bat`：纯离线安装全部依赖（嵌入式 Python + 59 个 wheel）
- 双击 `一键自检.bat`：9 项冒烟自检 + 服务健康
- 双击 `启动服务.bat`：启动 OCR 服务，浏览器访问 `http://127.0.0.1:8811/health`

默认引擎为 `stub`（零模型加载）。切换真识别：在 `启动服务.bat` 中设置环境变量 `OCR_ENGINE=paddle` 后重启，首次加载模型约数秒，CPU 推理即可，无需 GPU/CUDA。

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

CI 工作流位于 `.github/workflows/ci.yml`：push / PR 到 `main` 时自动执行 Python 3.11 依赖安装、57 项 pytest、契约基线校验，以及 WebUI 内联 JS 的 `node --check` 语法检查。

## 七、OCR 离线资源的 GitHub 分发（启动器下载更新）

`runtime/`（约 880M）不入库也不上 Release：由 `下载运行时.bat` 从 python.org 在线组装 + `一键安装.bat` 离线装 wheel 得到。真正需要托管的只有两块，已支持从 GitHub Release 拉取：

- `wheels/`（61 个 win_amd64 wheel，打包后约 317M）→ `ocr-wheels.zip`
- `models/`（PaddleOCR det/rec/cls，打包后约 14M）→ `ocr-models.zip`

两种发布方式：

1. **CI 自动构建（推荐）**：GitHub Actions 页面手动运行 `Build OCR offline resources` 工作流（`.github/workflows/build-ocr-resources.yml`），自动从 python.org / PyPI / PaddleOCR 官方源重建资源，打包生成 `manifest.json`（含 SHA256）并上传到 Release tag `ocr-resources`。
2. **本地上传**：`python ocr-service/pack_resources.py` 生成 `release_out/`（含 manifest），再用 `gh release create ocr-resources release_out/*` 上传。

启动器侧已有配套实现：`launcher/update_sources.py` 的 `GitHubSource` 按 Release 附件 + `manifest.json` 解析下载地址与 SHA256，`launcher/downloader.py` 提供断点续传与校验。Release 单附件上限 2GB，公开仓库匿名可下载。
