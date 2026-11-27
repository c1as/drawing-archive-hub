# Mod.Audit（S11/S12）

全过程记录、追溯、报表看板。实现 Arch.Contracts 的 AuditSink/AuditLog/DomainEventPublisher 协议。

| 能力 | 实现 | 可替换 |
|---|---|---|
| 落点 | 内存 / JSONL 追加写 | `AuditSink` |
| 日志 | `AuditLogService.write/query/trace` | `AuditLog` |
| 事件 | 内存发布 + 订阅 | `DomainEventPublisher` |
| 服务 | `AuditService.record/trace/report` | — |

**不变量**：任一图纸（target）可回溯完整链路；只追加不修改历史记录。

## 验证
```bash
PYTHONPATH=src python3 -m mod_audit.cli
PYTHONPATH=src python3 -m pytest tests/audit/ -q
```
