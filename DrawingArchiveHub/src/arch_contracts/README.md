# Arch.Contracts 契约层

图纸识别归档中枢 V3.0（全 Python 技术栈）的**唯一接口与 DTO 登记处**，零业务依赖，仅依赖 `pydantic v2`。

## 为什么先做这个模块

V3.0 把主服务从 .NET 全面改为 Python，7 个业务模块尚未开工。契约层先行定版，后续模块只依赖本包的 Protocol / DTO，**接口先冻结、后实现**——这是"模块少、易改动、可替换"的前提。

## 模块内容

| 文件 | 职责 |
|---|---|
| `dtos.py` | 全部跨模块 DTO（Pydantic v2），含 `extension_data` 扩展位；`OcrResult` 等与 ocr-service 对齐 |
| `protocols.py` | 21 个 `typing.Protocol` 对外契约 + `CONTRACT_INTERFACES` 登记表 |
| `events.py` | 领域事件：`Ingested` / `Recognized` / `Archived` / `SentToReview` |
| `freeze.py` | 契约冻结：签名快照 + 基线比对 |
| `verify.py` | 独立验证 CLI |

## 独立验证入口

```bash
cd DrawingArchiveHub
PYTHONPATH=src python3 -m arch_contracts.verify
# Arch.Contracts v1.0.0 / 契约版本 v1
# 登记接口数：21
# 冻结校验：通过（ok）

PYTHONPATH=src python3 -m pytest tests/contracts/ -q
# 9 passed
```

## 改接口的正确流程（契约冻结规则）

1. 评审接口变更（新增/删除/改签名）；
2. 修改 `protocols.py`；
3. 评审通过后运行 `PYTHONPATH=src python3 -m arch_contracts.verify --approve` 更新 `contract_baseline.json`；
4. 把基线变更与接口变更**一并提交**。若只改接口不更新基线，`verify_frozen()` 返回 `ok=False`，CI/自检会失败。

> 新增接口仅提示不算破坏；删除接口、删除/修改已有方法签名视为破坏，需显式批准。

## DTO 扩展位约定

所有 DTO 继承 `BaseDTO`，含 `extension_data: dict | None`。新增字段优先放扩展位，避免改方法签名牵连调用方。`extra="forbid"` 防止拼错字段静默通过。

## 与 OCR 服务的关系

`dtos.py` 的 `Box` / `OcrOptions` / `OcrResult` 与 `ocr-service/app/models.py` 字段一致（含 `confidence` 范围、默认 dpi=200）。当前 OCR 服务仍保留自身定义以保持独立进程解耦；后续可改为 import 本包消除重复。契约层的 `OcrEngine` Protocol 用 `async recognize`，与 OCR 服务已实现引擎一致。
