# 文档中心

本项目文档按模式分区管理，不同模式的文档独立建表、互不混排。工程文档的命名、取号与状态流转规则由 [`engineering/MAINTENANCE.md`](./engineering/MAINTENANCE.md) 统一约束。

## 模式导航

| 顶层模式 | 子模式 / 入口 | 定位与职责 | 状态流转 |
| --- | --- | --- | --- |
| **工程研发模式**（`docs/engineering/`） | [调研模式 `research/`](./engineering/research/) | 客观现状、外部机制与实测证据 | 无状态（仅记日期） |
| **工程研发模式**（`docs/engineering/`） | [设计模式 `design/`](./engineering/design/) | 模块职责、数据接口、异常处理与验证方式 | `draft → rfc → adr` |
| **工程研发模式**（`docs/engineering/`） | [规范模式 `spec/`](./engineering/spec/) | 跨模块标准、协议格式与长期架构红线 | `draft → rfc → adr` |
| **工程研发模式**（`docs/engineering/`） | [手册模式 `runbook/`](./engineering/runbook/) | 部署发布、告警排查与故障止血恢复 SOP | `draft → active → deprecated` |
| **实施计划模式**（`docs/plan/`） | [计划看板 `./plan/README.md`](./plan/README.md) | 分阶段改造路线、兼容迁移与切流回滚（完结归入 `archive/`） | `draft → ready → in-progress → done` |
| **项目基建模式**（`docs/` 与 `engineering/` 根级） | [`scope-manage.md`](./scope-manage.md) · [`engineering/MAINTENANCE.md`](./engineering/MAINTENANCE.md) | 业务域词表总账与工程文档维护器公约 | 持续维护 |
| **高级扩展模式**（`docs/reader/`） | [直读视图 `./reader/README.md`](./reader/README.md) | 面向用户直接浏览的 `.html` 界面、架构渲染图与交互报告 | 无状态（自由命名） |
| **高级扩展模式**（`docs/develop/`） | [工程备忘 `./develop/README.md`](./develop/README.md) | AI 留存的高价值工程脉络与机制记录（评审/交叉审查报告等） | 无状态（不保留记录状态） |

## 工程文档台账（按模式分表）

### 调研模式（`research/`）

| 编号 | 文档 | Scope | 调研日期 |
| --- | --- | --- | --- |
| 0001 | [0001-monitor-data-sources.md](./engineering/research/0001-monitor-data-sources.md) — 现有 frp 面板、tailscale/headscale 数据源实测与多云兜底调研（含 2026-10-20 aliyun 补充核实） | `monitor` | 2026-08-15 / 2026-10-20 |
| 0002 | [0002-ops-terraform-reuse.md](./engineering/research/0002-ops-terraform-reuse.md) — terraform 功能替代调研（证书/跨机巡检边界与职责三分） | `ops` | 2026-10-20 |

### 设计模式（`design/`）

| 编号 | 文档 | Scope | 阶段状态 |
| --- | --- | --- | --- |
| 0001 | [0001-monitor-tech-architecture.md](./engineering/design/0001-monitor-tech-architecture.md) — 统一链路监控面板技术方案 v1.1（受 Issue #16 止血收敛约束，待新版重设计替代） | `monitor` | `adr` |
| 0002 | [0002-monitor-release-monitor.md](./engineering/design/0002-monitor-release-monitor.md) — Release 监控区块设计（grm 只读聚合） | `monitor` | `adr` |
| 0003 | [0003-monitor-service-registry-ports.md](./engineering/design/0003-monitor-service-registry-ports.md) — 服务台账与端口约定（受 Issue #16 主动扫描默认关闭影响） | `monitor` | `adr` |
| 0004 | [0004-monitor-redesign-decisions.md](./engineering/design/0004-monitor-redesign-decisions.md) — 重设计决策与待确认项（双模型交叉审查沉淀：K1–K7、冗余/盲区与退出条件） | `monitor` | `draft` |

### 规范模式（`spec/`）

| 编号 | 文档 | Scope | 阶段状态 |
| --- | --- | --- | --- |
| 0001 | [0001-api-backend-contract.md](./engineering/spec/0001-api-backend-contract.md) — 后端接口规范（API Contract 与 API-first 工作流） | `api` | `adr` |
| 0002 | [0002-ui-datatable-spec.md](./engineering/spec/0002-ui-datatable-spec.md) — 前端通用表格组件 DataTable 规范 | `ui` | `adr` |

### 手册模式（`runbook/`）

| 编号 | 文档 | Scope | 状态 |
| --- | --- | --- | --- |
| 0001 | [0001-ops-ingest-and-ops.md](./engineering/runbook/0001-ops-ingest-and-ops.md) — 现行运维与 `/api/ingest` 统一事件契约手册（含止血开关与备份恢复演练） | `ops` | `active` |
| 0002 | [0002-ops-device-onboarding.md](./engineering/runbook/0002-ops-device-onboarding.md) — 设备接入手册（Tailscale/子网路由/cloud-2） | `ops` | `active` |

## 扩展与实施看板入口

- **实施计划**：[docs/plan/README.md](./plan/README.md)（当前暂无活动或归档计划）
- **工程备忘（含历史评审与交叉审查报告）**：[docs/develop/README.md](./develop/README.md)（3 篇）
- **直读视图与渲染产物**：[docs/reader/README.md](./reader/README.md)（当前暂无文件）
