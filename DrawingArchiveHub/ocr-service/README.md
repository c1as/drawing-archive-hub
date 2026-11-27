# OCR 引擎服务（Ocr.Service）

图纸识别归档中枢 · 第一个独立模块。跨语言独立进程，供 `Mod.Recognition` 通过 HTTP 调用。

## 契约（对齐开发计划）

| 端点 | 方法 | 说明 |
|---|---|---|
| `/health` | GET | 存活 + 引擎状态聚合 |
| `/ready` | GET | 就绪探针（模型是否加载） |
| `/warmup` | POST | 预热引擎 |
| `/ocr` | POST | 识别图片或 PDF（PDF 逐页识别），返回结构化结果 |

DTO 与 Python `Arch.Contracts` 对齐：`OcrOptions(dpi, preprocess)`、`OcrResult(text, boxes, confidence, extension_data)`，其中 `extension_data` 即契约 DTO 的 `ExtensionData` 扩展位。整个中枢系统（含主服务 7 模块）均为 Python 技术栈，主服务用 FastAPI，契约层用 `typing.Protocol` + Pydantic，详见 V3.0 开发计划。

## 三态引擎（配置切换，调用方无感）

| 引擎 | `OCR_ENGINE` | 用途 |
|---|---|---|
| Stub（默认） | `stub` | 固定返回标注文本，链路验证用，不依赖 OCR 模型 |
| Noop | `noop` | 空实现，隔离 OCR 依赖 |
| PaddleOCR | `paddle` | 真实现，延迟导入；未安装时报 503 而非拖垮启动 |

## Windows 傻瓜部署（目标机无需装 Python）

**脚本查找 Python 的顺序**：`python.bat` 统一入口 → ① 本包内置 `runtime\python\python.exe`（优先）→ ② 系统 `python`（PATH）→ ③ 都没有则给中文指引，不静默失败。三个 bat 全部经此入口，因此**目标机完全不需要预装 Python**。

**目标机（没装 Python）直接用**：
1. 确保目录里有 `runtime\python\python.exe`（由构建机生成，随包拷贝）
2. 双击 `一键安装.bat` —— 用内置运行时装依赖，询问是否装真引擎（可选）
3. 双击 `一键自检.bat` —— 跑契约冒烟测试
4. 双击 `启动服务.bat` —— 监听 `http://127.0.0.1:8811`

**构建机（有网 + 已装 Python）首次生成内置运行时**：
- 双击 `下载运行时.bat` —— 自动下载官方 python-embed 3.11.9 绿色版、解包到 `runtime\python\`、启用 pip
- 生成后把**整个 ocr-service 文件夹**拷到目标机即可，目标机无需任何 Python 安装步骤
- 如果真要用 PaddleOCR 引擎，在构建机的 `一键安装.bat` 里选 Y 装真引擎（体积约 1GB，随包拷贝）

## 配置（全部环境变量，启动 fail-fast）

| 变量 | 默认 | 说明 |
|---|---|---|
| `OCR_ENGINE` | `stub` | 引擎类型 |
| `OCR_HOST` / `OCR_PORT` | `127.0.0.1` / `8811` | 监听地址 |
| `OCR_DPI_DEFAULT` | `200` | 默认 DPI（72–600） |
| `OCR_PREPROCESS_DEFAULT` | `true` | 默认预处理 |
| `OCR_MAX_IMAGE_MB` | `20` | 上传大小上限（图片/PDF 均适用） |
| `OCR_MAX_PDF_PAGES` | `50` | PDF 页数上限，超出返回 413 |
| `OCR_EXTENSION_DATA` | `true` | 是否回传扩展位 |
| `OCR_MODEL_DIR` | `""`（空） | OCR 模型存放根目录，见下节；空则用 paddle 默认路径 |

## OCR 引擎：已全部内置，目标机零下载

> 本包已把真引擎所需的一切随包内置，目标机**无需联网、无需下载任何东西**。

### 内置清单

| 内容 | 位置 | 说明 |
|---|---|---|
| **paddlepaddle 2.6.2**（CPU 推理框架） | `wheels\` | 78MB，官方源 Windows cp311 wheel |
| **paddleocr 2.10.0** + 全部依赖 | `wheels\` | 共 54 个 wheel（含 httpx/protobuf/decorator/astor/opt-einsum 等 paddle 私有依赖） |
| **基础服务依赖**（fastapi/uvicorn 等） | `wheels\` | 与真引擎依赖统一版本，避免冲突 |
| **OCR 模型三件套** det/rec/cls | `models\whl\` | PP-OCRv4 检测(4.7M)+识别(11M)+方向分类(2.1M)，共 18MB |

`一键安装.bat` 从 `wheels\` **纯离线**（`--no-index`）一次装齐全部依赖；`requirements-all.txt` 是完整版本清单。依赖闭包已用 pip 跨平台解析验证（57 包无缺失、无冲突）。

### 存放路径

模型按 PaddleOCR 官方约定放在 `PADDLE_OCR_BASE_DIR` 下，目录结构与官方自动下载完全一致：
```
models\whl\
  ├── det\ch\ch_PP-OCRv4_det_infer\     检测模型（inference.pdmodel + inference.pdiparams）
  ├── rec\ch\ch_PP-OCRv4_rec_infer\     识别模型
  └── cls\ch_ppocr_mobile_v2.0_cls_infer\  方向分类模型
```
`paddle.py` 的查找优先级：**显式 `OCR_MODEL_DIR`** → **服务目录下内置 `models\`（默认自动探测，无需配置）** → paddle 用户目录默认路径。因此目标机开箱即用，模型随包走。

### 版本锁定

锁定 `paddlepaddle 2.6.2 + paddleocr 2.10.0`（PaddleOCR 2.x 最后稳定版），与 `paddle.py` 的 2.x API 写法一致；已固定 `protobuf<=3.20.2`（paddle Windows 硬约束）、`numpy 2.4.6`（opencv 5.x 要求 numpy>=2）、`pydantic 2.14.4`。**不要升级到 PaddleOCR 3.x**，其 API（`predict()` 等）与当前实现不兼容。

## 交互工作台界面

服务目录 `界面.html` 是随包携带的交互工作台（同源访问，无需跨域）：启动服务后浏览器打开
`http://127.0.0.1:8811/` 即可使用。含 8 个页面，其中「OCR 工作台」可直接上传 PDF/图片调用 `/ocr`
并渲染中文原文与逐页 boxes；「服务自检」页点击「立即自检」调用真实 `/health`、`/ready`。
若该文件缺失，根路径回退到简易落地页。工作区根目录的 `图纸识别归档中枢-界面预览.html` 是同一份界面的原型源文件。

## PDF 识别

`/ocr` 同时接受图片与 PDF：按文件头自动识别，PDF 以 200 DPI 逐页渲染后送 OCR 引擎，结果按页合并——
`text` 按页换行拼接，`boxes[].page` 标注页码，`pages` 为页数，`extension_data` 含 `source_type`。
依赖 `pypdfium2`（wheel 内置 PDFium 二进制，目标机无需系统 Poppler）；由 `一键安装.bat` 随其他依赖离线安装。
非图片/非 PDF 文件返回 400 + 中文提示，不再产生 500（对应截图中的旧问题）。

## 自检结果

`python smoke_test.py`：覆盖健康检查、就绪、预热、图片识别、PDF 逐页识别、非法文件 400、空文件 400。

## 已知限制

- 真引擎已随包内置；默认 `OCR_ENGINE=stub` 便于先验证链路，切换到 `paddle` 即可用内置模型做真识别（首次加载模型约数秒）。
- 内置运行时为 64 位（python-embed 3.11.9 amd64）；如需 32 位，改 `下载运行时.bat` 中的 URL 为 `win32` 版本。
- 嵌入运行时首次不含 pip，`下载运行时.bat` 已自动引导；离线构建机需手动放置 `get-pip.py`。
- 一次只识别单张图片；批量/并发由上游 `Mod.Recognition` 编排控制（对应计划中的并发上限策略）。
