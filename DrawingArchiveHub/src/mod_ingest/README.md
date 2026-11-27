# Mod.Ingest（S1/S2）

来源接入模块：三类来源**只读**扫描、SHA-256 哈希、盘点归口、去重、版本候选、目录画像。

## 设计

| 能力 | 实现 | 可替换点（契约） |
|---|---|---|
| 扫描 | `LocalScanner` / `SmbScanner`(UNC) / `HttpScanner`(GET 清单+拉取中转) | `SourceScanner.scan(source)` |
| 校验 | `PdfHeaderValidator`（扩展名 + `%PDF-` 文件头双重校验） | — |
| 哈希 | `Sha256HashPolicy`（1MB 流式，只读） | `HashPolicy.compute(path)` |
| 归口 | `GovernanceRules`（正则 + 白黑名单 + 客户类型） | `GovernanceRule.apply(path)` |
| 编排 | `IngestService.run(source)` | 对外唯一稳定入口 |

- **只读保证**：全程 `open(path,"rb")` / `os.walk`，HTTP 源仅 GET；不写、不删、不改源文件（对应方案"源目录只读"）。
- **去重**：按 sha256 分组，输出重复组与冗余文件数；noop 哈希不参与去重（链路验证用）。
- **归口**：默认规则 `大客户A / 大客户B / 零散`，未命中且不在白名单则进未归口清单；可用 `build_governance_rule("regex", rules)` 替换。
- **版本候选**：同基名（去 `_v1` / `(1)` / `_CRC` 后缀）但哈希不同才标记，**不自动判最新版**。

## 调用位置（当前仅两处）

1. **CLI**：`src/mod_ingest/cli.py:38` → `--source local|smb|http` 选扫描器。
2. **Python API**：`IngestService(scanner=build_scanner(kind)).run(source)`。

> Web 看板（`ocr-service/界面.html`）目前是**静态演示数据**，没有调用三类入口；`mod_api/app.py` 仅暴露 `/healthz`、`/drawings`、`/drawings/{ref:path}` 三个只读端点，未接入盘点接口。

## 独立验证入口

运行包内嵌 Python 忽略 `PYTHONPATH`，用 `-c` 注入 `src`：

```bash
PY="ocr-service/runtime/python/python.exe"
"$PY" -c "import sys; sys.path.insert(0,'src'); from mod_ingest.cli import main; sys.argv=['cli','verify',r'/path/to/drawings','--source','local','--json']; sys.exit(main())"
"$PY" -m pytest tests/ingest/ -q
```

三类来源的 `source` 传参：
- `local`：本地目录绝对路径。
- `smb`：Windows UNC（`\\\\server\\share\\dir`），需已挂载/可访问。
- `http`：索引 URL（JSON 数组 / `{"files":[...]}` / HTML 目录列表），文件下载到 `data/http_staging`，源站只读。

## 用法示例

```python
from mod_ingest import IngestService, build_scanner, build_hash_policy

service = IngestService(
    scanner=build_scanner("local", extensions={".pdf", ".dwg"}),
    hasher=build_hash_policy("sha256"),
)
report = await service.run("/data/drawings")
print(report.governance.counts, report.duplicates, report.version_candidates)
```
