# Mod.Api（S13）

FastAPI 对外只读 API + 权限 + 自检页。实现 Arch.Contracts.ExternalApiAccessPolicy。

| 端点 | 方法 | 说明 |
|---|---|---|
| `/healthz` | GET | 自检页：API/存储/OCR 四项状态 |
| `/drawings` | GET | 列出已归档图纸（相对标识，无物理路径） |
| `/drawings/{ref}` | GET | 查询单个，仅 PDF，拒绝越界路径 |

**安全约束**（对应完成定义"仅返回已归档 PDF、无路径泄露"）：
- 只扫描归档根目录下的 `.pdf`；返回相对标识，绝不回物理路径。
- 拒绝绝对路径与 `..` 越界。
- 每个请求经 `ExternalApiAccessPolicy.allow` 校验（认证后仍校验资源范围）。
- 全程只读，无修改端点。
- **限流**（可选）：`create_app(rate_limiter=ApiRateLimiter(rate=2))` 按 `X-Principal`（缺失时 client ip）令牌桶计量，超限 429 + `Retry-After`，并写 `rate_limited` 审计事件；默认 `rate=0` 不限速。CLI 用 `--rate-limit 2 [--rate-capacity 4]` 开启。

## 验证
```bash
PYTHONPATH=src python3 -m pytest tests/api/ -q
PYTHONPATH=src python3 -m mod_api.cli --port 5000   # 起服务（默认拒绝）
PYTHONPATH=src python3 -m mod_api.cli --port 5000 --policy static_token --tokens T1 --rate-limit 2
```
