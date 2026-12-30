# 后端接口规范（API Contract）

> 状态：adr · 日期：2026-10-20（更新：2026-12-30） · Scope：api · 承接 [0001](../design/0001-monitor-tech-architecture.md)

## 适用范围与背景

> 本文是 `/api/*` 全部 HTTP 接口的**权威契约**与**新增监控项的强制工作流**。
> 依据 2026-10-20 双模型交叉审查与治理实施定稿，并在 issue #16 中移除退役的
> `/api/taishan`、收敛 `/api/ingest` 统一事件契约与告警四态生命周期。
> **任何接口变更以本文为准。**

关联审查：[cross-review-report-2026-10-20.md](../../develop/cross-review-report-2026-10-20.md)。

## 规范条款

### 1. 核心契约规则（R1–R7，变更接口前必读）

| 规则 | 内容 |
|---|---|
| R1 成功信封 | 所有 `/api/*` JSON 成功响应 = `{ok:true, data:T, ts}`，一律经 `app/api/__init__.py` 的 `ok()` 构造；`ts` = 响应生成时刻（epoch 秒 float） |
| R2 错误信封 | 所有错误 = `{ok:false, error:<字符串>, ts}`，HTTP 状态码不变。**error 一律字符串，禁止 dict**。实现：main.py 全局 `HTTPException` / `RequestValidationError` handler 兜底，业务代码直接 `raise HTTPException(...)` 即可 |
| R3 data.ts 语义 | 信封 `ts` = 响应时刻；`data.ts` **仅当数据本身有采集时刻语义时存在**（frp/certs/system/network 的快照 ts，可为 null），且禁止与信封 ts 同义重复（services/grm/updates 已删） |
| R4 参数命名 | 节点过滤 query 参数一律 `node`；缺省语义 = 本机（`config.NODE_ID`）；`"all"` 显式跨节点聚合**仅 /api/history 支持**（其余端点 `"all"` 按字面节点名处理）；path 参数 snake_case；时间戳字段后缀 `_ts` |
| R5 响应模型 | 每个 JSON 端点在 schemas.py 定义 `XxxData` + `Envelope[T]`，挂 `responses={200:{"model":...}}`——**只进 openapi，禁止 `response_model=` 运行时过滤**（会静默裁字段） |
| R6 类型管线 | 改接口/模型后必须：`npm run gen:types` → 提交 `types.gen.ts` → `npm run typecheck` 通过 → 才算契约闭合。types.gen.ts 入库，types.ts 高频类型 re-export |
| R7 错误处理分层 | 业务错误 = `HTTPException(status, "中文消息")`（handler 自动信封化）；参数校验缺失 = FastAPI 自动 422（handler 归一为信封）；SSO guard 401 与 `_bearer` 401 均走信封；`/api/ingest` 的 Bearer 校验保留 `WWW-Authenticate` header（handler 透传 headers） |

### 2. 端点清单（现行）

| 方法/路径 | 参数 | 响应模型 | node | 备注 |
|---|---|---|---|---|
| GET /api/healthz | 无 | **平铺（法定例外，形状冻结）** | 忽略 | deploy.sh 健康检查强依赖（grep `"ok":true` + `"mode":"live\|snapshot"`），有形状冻结测试 |
| GET /auth/login・callback・logout | 无 | 302 重定向流（非 JSON 契约） | — | Casdoor SSO；callback 400 走信封 |
| GET /api/me | 无 | MeEnvelope | 忽略 | 未登录 = **401 信封**（与 guard 一致）；SSO 关闭时同样 401 |
| POST /api/ingest | `{schema_version:1, events:[...]}` 或 `{results:[...]}` | **不入 schema（故意隐藏）** | body 内 `node_id` | 已上线；`MONITOR_INGEST_ENABLED=0` 时 404（未显式启用不暴露）；401 带 WWW-Authenticate；400 unknown node = 字符串含明细；详见 [0001-ops-ingest-and-ops.md](../runbook/0001-ops-ingest-and-ops.md) |
| GET /api/overview | ?node | OverviewEnvelope | ✅ 快照级 | 聚合视图；`updated_at` = 各区块快照最大 ts；lab 区块为 passthrough（见 §5 债务） |
| GET /api/alerts | ?limit、?unresolved_only | AlertsEnvelope | 忽略（全局事件流） | 四态生命周期（`active`/`resolved`/`suppressed`/`expired`），保留 `resolved` 兼容字段 |
| GET /api/devices | ?node | DevicesEnvelope | ✅ | **缺省 = 全部 tailnet 设备**（与 §5 债务 D1 一致，特例已文档化） |
| POST /api/devices/{id}/ping | path id | PingEnvelope | — | 429 限流 / 404 / 400 坏 IP / 502 采集失败；mock 分支为真实形状超集 + mock:true |
| GET /api/services | ?node | ServicesEnvelope | ✅ 缺省本机 | 默认关闭 `10000-19999` 主动分片与 LAN 设备探测 |
| GET /api/updates | ?provider、?node | UpdatesEnvelope | ✅ **缺省全部节点** | 与 `db.get_update_items(node_id=node)` 及 §5 债务 D1 一致 |
| GET /api/grm | ?node | GrmEnvelope | ✅ 缺省本机 | |
| GET /api/frp | ?node | FrpEnvelope | ✅ 快照级 | 无隧道回退 DB 并标 stale（>15min）；快照 ts 可 null |
| GET /api/history | metric 必填、?range、?bucket、?group、?node | HistoryEnvelope | ✅ **唯一支持 node=all** | 非法 metric/range = 400；缺 metric = 422（均信封化） |
| GET /api/system | ?node | SystemEnvelope | ✅ 快照级 | 快照缺失回退 samples |
| GET /api/certs | ?node | CertsEnvelope | ✅ 快照级 | ts 可 null |
| GET /api/network | ?node | NetworkEnvelope | ✅ 快照级 | ts 可 null |

### 4. 新增监控项 API-first 工作流（强制检查单）

> 用户决策（2026-10-20）：**每新增一个监控项，必须先调通并验证后端接口的数据准确性，再做前端。** 下列步骤按序执行，前置未通过不得进入前端开发：

1. **白名单登记**：`app/constants.py` 的 `GROUP_METRICS` 登记 base 指标名——漏了会出现"数据入库但查不到"的幽灵问题（db.insert_samples 按白名单静默丢弃）。
2. **契约先行**：schemas.py 定义 `XxxData` 模型 + `Envelope[T]`，挂路由 `responses={200:...}`。
3. **契约测试先行（红）**：tests/ 写该端点契约测试（信封三字段、关键字段类型、空数据形态、`?node=` 过滤），先跑红。
4. **实现转绿**：实现 collector + 聚合 handler + 端点（ok() 信封），契约测试转绿。
5. **数据准确性验证（核心）**：mock 模式全测后，起 live 服务用 curl 对照**真实数据源**人工核对值（不是只看 200）；用 sqlite 复核 samples 入库的名称与数值。
6. **类型闭环**：`npm run gen:types` → 提交 types.gen.ts → types.ts 加 re-export → `npm run typecheck` 通过。**此时前端方可动手。**
7. **回归门禁**：运行全量 `pytest` 零回归 + `npm run test` + 构建通过。

## 正反例与边界

### 3. 例外清单（法定脱离信封者）

1. **GET /api/healthz**：平铺 `{ok, uptime, version, mock, mode, node, collectors}`——部署管线契约（deploy.sh 双重 grep 校验 + 形状冻结测试），**永不信封化**。
2. **/auth/*** 三端点：浏览器 302 重定向流（Casdoor post_logout 约束），非 JSON 契约。
3. **POST /api/ingest**：`include_in_schema=False`（接口不可发现的安全设计）+ 404-on-disabled 语义，均为有意设计。

### 5. 已知债务（治理边界外，按序偿还）

| # | 债务 | 说明 | 偿还方式 |
|---|---|---|---|
| D1 | devices/updates 缺省 node 语义 | 二者缺省=全部节点（表 8 行含全部 tailnet 设备），其余端点缺省=本机——语义分裂但是有意设计（设备表即 tailnet 清单） | 文档化为特例；若改需产品决策 |
| D2 | lab 区块 camelCase passthrough | lab-monitor 上报字段原样透传（runId/cpuPct 等），与全仓 snake_case 不一致 | lab-monitor 开发时在 ingest 层归一化，schema 放宽声明 |
| D4 | ~~警告级告警的历史积压~~ | ✅ 已清偿（2026-10-20 自愈）：sso 证书续期后 resolve 机制自动消退，cert:sso 未解决告警 = 0（2026-10-21 复核） | — |

> D3/D5/D6 已于 2026-10-21 清偿（PingData 迁移 / ErrorEnvelope+4XX 声明 / api.ts 仅读信封 error）；D2 挂账等 lab-monitor；D1 为文档化特例。

## 合规与后果

### 6. 验证命令

```bash
PYTHONPATH=. .venv/bin/pytest tests/ -q        # 后端全量测试
npm run gen:types && npm run typecheck          # 类型闭环
npm run test && npm run build                   # 前端测试 + 构建（含资产戳）
pytest tests/test_contract.py -q                # 契约矩阵单跑
```

- 变更接口或 OpenAPI 模型后未执行 `npm run gen:types` 与 `npm run typecheck`，CI 类型漂移检查与类型检查将失败，契约视为未闭合。
- 新增监控指标若未在 `app/constants.py` 的 `GROUP_METRICS` 登记，`db.insert_samples` 会按白名单静默丢弃数据。

## 否决项

- 禁止错误响应 `error` 字段返回 `dict`（必须为字符串）。
- 禁止在 FastAPI 路由上使用 `response_model=` 做运行时字段过滤（仅允许 `responses={200: {"model": ...}}` 进 OpenAPI）。
- 禁止对 `GET /api/healthz` 实施信封化改造（部署脚本依赖平铺形状，且有形状冻结测试）。
- 禁止 `data.ts` 与信封 `ts` 同义重复。
- 禁止在后端数据准确性验证与前端类型闭环完成前启动前端开发。

## 待确认

- **D1**：`devices`/`updates` 缺省 `node` 参数返回全部节点，其余端点缺省返回本机——当前作为文档化特例保留，若统一需产品决策。
- **D2**：`lab` 区块 `camelCase` passthrough，挂账等待 `lab-monitor` 开发时在 ingest 层归一化。
