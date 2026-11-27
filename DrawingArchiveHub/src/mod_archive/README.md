# Mod.Archive（S9/S10）

按零件号归档、重复不覆盖、同名不同内容转人工、批次索引、四目录分离。实现 Arch.Contracts 的 Archiver/NamingRule/VersionPolicy/ReviewSink 协议（签名冻结不变）。

| 能力 | 实现 | 可替换 |
|---|---|---|
| 命名 | `PartNumberNamingRule`（目录=零件号前两段，文件=零件号_页码） | `NamingRule` |
| 版本判定 | 无候选→归档；全同哈希→重复；不同哈希→转人工 | `VersionPolicy` |
| 归档校验 | `validate_pdf=True` 校验 `%PDF-` 文件头，伪装文件转人工 | — |
| 置信度门槛 | `min_confidence` + 解析层 `needs_review` → 低置信/多候选转人工 | — |
| 归档索引 | `ArchiveIndex`（SQLite：零件号/批次/哈希/来源/页码/原文检索） | — |
| 四类目录 | `ArchiveLayout(enabled=True)`：formal / raw / review / batches + 批次 manifest | — |
| 待确认队列 | `MemoryReviewSink` / `FileReviewSink` / `ReviewQueue`（SQLite，筛选+导出+状态流转） | `ReviewSink` |
| 编排 | `ArchiveService.archive/run_batch` | `Archiver` |

**不变量**：重复内容绝不覆盖已归档文件；疑似不同版本不自动判定，转人工队列；默认布局保持 legacy 兼容旧行为。

`ReviewQueue` 状态流转：`pending → claimed → resolved/rejected`，异常分类 `invalid_pdf / low_confidence / version_conflict / unassigned`，可按批次/状态/类别/零件号筛选，导出 CSV/JSON 清单。

## 验证
```bash
PY="ocr-service/runtime/python/python.exe"
"$PY" -c "import sys; sys.path.insert(0,'src'); from mod_archive.cli import main; sys.argv=['cli']; sys.exit(main())"
"$PY" -c "import sys; sys.path.insert(0,'src'); from mod_archive.review_cli import main; sys.argv=['cli','stats']; sys.exit(main())"
"$PY" -m pytest tests/archive/ -q
```
