# Mod.Recognition（S4-S8）

识别主链路：页面分类 → 拆分 → 区域定位 → OCR → 零件号解析，内部 5 个 Provider 可插拔。

## 设计

| Provider | Stub | Real（cv2/numpy 真实现） | Noop | 契约（Arch.Contracts） |
|---|---|---|---|---|
| 分类 | 固定 0.99 | 图框长横线/竖线 + 文本块连通域 + 墨迹密度加权打分 | 0.0 | `PageClassifier.classify` |
| 拆分 | 单页直通 | 垂直投影找全白分隔带切并排页，无分隔单页直通 | 空 | `Splitter.split` |
| 定位 | 整页 | 底部标题栏长横线簇定位 + 裁剪标题栏带 | 空 | `RegionLocator.locate` |
| OCR | 固定标注文本 | HTTP 调 Ocr.Service `/ocr` | 空 | `OcrEngine.recognize` |
| 解析 | 固定零件号 | 正则提取 | None | `PartNumberParser.parse` |

- **编排**：`RecognitionService` 实现 `RecognitionPipeline.run` 协议；`run_with_report()` 输出逐阶段指标（verify 用）。
- **默认生产配置**：`build_pipeline()` 无参即 real 三件套 + `OcrClientHttp` + real parser，直接跑真识别（需 OCR 服务在 8811，服务默认 paddle 引擎）。
- **三态链路验证**：显式传全 stub 可脱离 OCR 验证编排；noop 用于空跑。
- **接口冻结**：本模块只 import Arch.Contracts，不改契约（方法签名与 PageContext 字段均冻结）；5 个 Provider 通过工厂 + 配置键切换。真实现的判定依据/切点/裁剪框写入 DTO 的 `extension_data` 扩展位，不新增字段。
- **定位效果**：标题栏裁剪把 OCR 聚焦到底部图号区，实测 3 张真实图纸图号全对（1.4s/1.1s/0.8s）；未启用模板时靠横线簇启发式 + 65% 兜底。
- **多模板匹配（S6）**：`providers/template.py` 的 `TemplateProviderReal` 实现 `get(key) -> dict`（冻结签名不变），按「精确客户类型 → 来源正则 → 默认」三级匹配，内置大客户/小客户/零散/未知四档模板（置信门槛与裁剪比例不同，决策 1B）。`build_pipeline(template="real", templates=...)` 启用：解析模板写入 `page.extension_data["template"]`，`LocatorReal` 按 `locate.crop_top_ratio` 覆盖裁剪起点，`ParserReal` 按 `parser.min_confidence/keywords` 覆盖解析阈值；`report.template_key/template_matched_by` 可追溯。默认不启用，兼容既有 5 阶段链路。

## 独立验证入口

```bash
cd DrawingArchiveHub
PYTHONPATH=src python3 -m mod_recognition.cli verify sample.png              # 默认 real/http 真识别
PYTHONPATH=src python3 -m mod_recognition.cli verify sample.png --mode stub --ocr stub --json  # 纯链路验证
PYTHONPATH=src python3 -m pytest tests/recognition/ -q
```

## 用法示例

```python
from mod_recognition import build_pipeline
from arch_contracts import PageContext

pipeline = build_pipeline()                     # 默认：real 三件套 + http OCR + real parser
report = await pipeline.run_with_report(PageContext(image=b"...", source_ref="s1"))
print(report.recognized_part, report.confidence)

pipeline2 = build_pipeline(ocr="stub", classifier="stub", splitter="stub", locator="stub", parser="stub")
drawing = await pipeline2.run(PageContext(image=b"..."))  # 纯链路验证，不依赖服务
```
