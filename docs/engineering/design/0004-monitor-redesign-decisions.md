# monitor-panel 重设计决策与待确认项（双模型交叉审查沉淀）

> 状态：draft · 日期：2026-12-30 · Scope：monitor
> 承接：[0001-monitor-tech-architecture.md](./0001-monitor-tech-architecture.md)、[0003-monitor-service-registry-ports.md](./0003-monitor-service-registry-ports.md)、[0001-api-backend-contract.md](../spec/0001-api-backend-contract.md)、[0001-ops-ingest-and-ops.md](../runbook/0001-ops-ingest-and-ops.md)
> 关联：[x-dc-coder/monitor-panel#16](https://github.com/x-dc-coder/monitor-panel/issues/16) · 异构评审来源：2026-12-30 `glm-5.4` + `step-5` A1 只读交叉审查（原始回执：`skills-output/subagent-dispatch/subagent-dispatch/20261230-docs-review/review-glm54.result.md`、`review-step5.result.md`）

## 目标与边界

本文处于 `draft`（起草）阶段，用于把 2026-12-30 `glm-5.4` 与 `step-5` 双异构模型交叉审查中经代码复核确认的**架构冗余、系统盲区、K1–K7 关键拍板项及自建面板退出条件**沉淀为受控设计记录，供后续正式启动重设计开发时逐项拍板。

本文**不**执行任何业务代码修改，也**不**替代 [0001-monitor-tech-architecture.md](./0001-monitor-tech-architecture.md) 与 [0003-monitor-service-registry-ports.md](./0003-monitor-service-registry-ports.md) 的现有状态（待 K1–K7 决议落地并形成新版设计后，再按 `design-er` 流程决定旧文是否转为 `superseded`）。

### 当前工作树现状 vs 后续重设计规划分流

> 说明：两份原始审查报告基于文档修偏前的工作树产出。以下表格按写入本文时仓库实存代码与文档现状核对分流；凡未独立复跑的测试/运行结果均不代为宣称通过。

| 维度 | 当前工作树现状（已完成，未提交） | 后续重设计规划（待拍板与实施） |
| --- | --- | --- |
| **Issue #16 止血与退役** | 已删除 `app/api/taishan.py`、`web/src/views/taishan.ts`、`tests/taishan.test.ts`、`tests/test_taishan.py`；默认关闭主动端口扫描与 LAN 探测（`app/config.py:202-203`）；老库迁移幂等 resolve 残留 `taishan:*` 告警（`app/db.py:317-324`） | 决定主动扫描代码是否彻底退役（K4），以及何时清理老库保留的 `taishan_snapshot` 历史表 |
| **告警契约与生命周期** | 后端 `alerts` 表已扩为四态列 + 兼容 `resolved` 列（`app/db.py:84-99`），`/api/ingest` 支持 `{"schema_version": 1, "events": [...]}` 与旧 `results` 双契约（`app/api/ingest.py:75-142`） | 拍板告警外发（K1）、`ingest` 节点级凭据（K2）、事件型冷却/TTL/`suppressed`/`event_id`/`labels`（K3）、`results` 契约退役（K5）与前端四态适配（K6） |
| **文档体系治理（`docs-move`）** | 12 篇文档已迁入 `docs/engineering/{research,design,spec,runbook}` 与 `docs/develop/`；四个旧中文目录已清空；`docs/README.md` 台账同步 | 新版重设计定稿后，按仍有效条款清单迁移并判定 `0001`/`0003` 是否转 `superseded`（G1） |
| **P0/P1 文档修偏** | 已修正 `README.md`（Casdoor SSO 唯一门禁，`:15,26,93,208,224`）、`design/0001` 增量注记与现行/历史章节边界（`:13-27`）、`design/0002` 双写链路、`design/0003` 唯一键与 `source=agent`/`status=listen`、`runbook/0001` 中 `suppressed`/`accepted`/`event_id`/`labels`/`probe_scope.json` 语义、`spec/0002:48` 四态注记、`.env.example:46,57` 新路径、`mdlineage.config.yaml:21` 状态词表 | 核对 `README.md:49,172,277` 等残留 Basic Auth 历史措辞与 `app/collectors/services.py:31` 之外旧注释；对齐 `runbook/0001` §7 与 `research/0001:246-260` 关于 `aliyun frps` 的矛盾（G2） |
| **冗余清理与可靠性基线** | 均未修改业务代码与部署脚本 | 清理无用 `headscale` sudoers 白名单、`HEADSCALE_CMD`、`deploy/logrotate.conf`、`UpdateProvider` 死路径、双表双写及多节点隔离缺口（K6、K7、G3） |

### 本次明确不做什么

- **不修改任何业务代码与部署配置**：本轮仅沉淀设计决策与待确认项，避免在 K1–K7 未拍板前产生返工改动。
- **不执行 `git commit` / `git push` 或修改现有 `adr` 文档状态**：保持工作树增量清晰，等待人工确认后再推进版本冻结与提交。
- **不做自动 DNS 切换或主动控制远端节点**：维持 [0001-monitor-tech-architecture.md](./0001-monitor-tech-architecture.md) §7 与 [0001-ops-ingest-and-ops.md](../runbook/0001-ops-ingest-and-ops.md) §1 的云端只读观测边界，降低误操作与故障放大风险。
- **不接管 `grm` 与 `Agent-Terraform` 的配置权**：仓库清单与防火墙声明继续以源系统为唯一权威源（见 [0002-monitor-release-monitor.md](./0002-monitor-release-monitor.md) 与 [0002-ops-terraform-reuse.md](../research/0002-ops-terraform-reuse.md)），本面板仅只读消费。

### 架构冗余清单（经源码复核）

| # | 冗余项 | 代码/配置证据 | 现状影响 | 拟处理方向 |
| --- | --- | --- | --- | --- |
| R1 | `grm_repos` 与 `update_items` 双表双写 | `app/db.py:126-165`、`app/services/aggregator.py:526-537`、`app/api/updates.py:30-33,51-52` | 同一批数据落两份表；`/api/updates` 读 `update_items` 后还要回查 `grm_repos` 补 `is_pinned`/`summary`，增加维护与生命周期复杂度 | 纳入 K6：收敛为单一权威表 |
| R2 | `UpdateProvider` 空心抽象与 `UPDATE_PROVIDERS` | `app/collectors/updates/__init__.py:11-17`、`app/collectors/updates/grm.py:68,85`、`app/config.py:175`、`tests/test_phase_updates.py:232` | `fetch()`/`fetch_all()` 零生产调用方，仅单测调用；`PROVIDERS` 仅被 `/api/updates` 用来列出源名；实际入库走 `_on_grm()` 旁路 | 纳入 K6：删除抽象，或让 `_on_grm()` 真正走 provider |
| R3 | `events` 与 `results` 双 ingest 契约及三层兼容 | `app/api/ingest.py:75-142`、`app/services/aggregator.py:568-620` | `log_sentinel` 同时兼容 `payload.events` 与旧 `payload.rules`，`source` 与 `dedup_key` 存在 `log:<node>:<rule>` / `log_sentinel:<node>:<rule>` 双命名，持续膨胀测试与安全边界 | 纳入 K5：明确 `results` 退役或收窄时间表 |
| R4 | `deploy/sudoers.monitor` 无用 `headscale` 白名单 | `deploy/sudoers.monitor:17`（放行 `/usr/bin/headscale nodes list -o json`） | `app/` 全目录检索无调用；仅在 `app/collectors/base.py:24` 注释中被提及，构成多余提权面 | 纳入 G3：从 sudoers 与文档同步移除 |
| R5 | `HEADSCALE_CMD` 闲置配置项 | `app/config.py:263` | 定义后全仓库无生产引用 | 纳入 G3：随 R4 一并删除 |
| R6 | `deploy/logrotate.conf` 仓库留存但明确不安装 | 仓库实存 `deploy/logrotate.conf`；`design/0001:27` 已标注为历史快照条款 | 易使运维误判已配置日志轮转 | 纳入 G3：删除或迁入归档并注明仅备档 |
| R7 | `services.source='manual'` 无写入入口与主动扫描代码留存 | `app/config.py:178-203`（无 `SERVICES_MANUAL` 配置项）、`app/services/aggregator.py:364-402` | 默认关闭扫描后，`manual` 行只能手工改库，`auto` 扫描路径长期仅为偶发排障维护 | 纳入 K4：收敛为“声明式 + agent 上报” |
| R8 | 老库遗留 `taishan_snapshot` 表 | `app/db.py:317-324`（仅清理告警、保留旧表）、`tests/test_issue16_convergence.py:33-81` | 当前建表逻辑已无该表，但老库迁移不 `DROP`，仅留历史残余 | 下次显式 schema 迁移时清理（须先备份） |
| R9 | `latest[(node, group)]` 快照与 `samples` 回退双读 | `app/api/system.py:35-37`（快照缺失回退 `db.query_latest_metrics`） | 历史审查报告（`docs/develop/cross-review-report-2026-10-20.md:29`）曾指出双读路径冗余，本次未复核其性能修复是否彻底消除回退必要性 | 纳入 K6：明确单一权威读路径 |

## 工作方式

现行链路从采集与上报到前端渲染如下（标注各节点当前存在的结构性风险）：

```
本地 collectors（30s-3600s）          远端 agent / 边缘哨兵
         │                                     │
         │  无 node_id 的 source/防抖键         │  全局单 token，无节点绑定
         ▼                                     ▼
  [Aggregator 内存快照]  ◀───────────  POST /api/ingest（events / results）
         │                                     │
         │  _prune_services 全表扫描            │  逐条 commit，无批事务
         ▼                                     ▼
      SQLite（WAL：samples / alerts 四态 / services / grm_repos / update_items）
         │  TTL 过期仅在 cleanup（每 3600s）触发；无告警外发通道
         ▼
      FastAPI 只读 API（调度器与 Web 同进程，无外部自监控）
         │
         ▼
      Web SPA（轮询失败静默吞错；切节点不取消旧请求；AlertRow 未适配四态）
```

### 后续重构的目标工作方式（`draft` 方向，待 K1–K7 拍板）

1. **告警与外发闭环（K1 + K3）**：产生新增/升级 `firing` 告警时，通过独立于面板 Web 渲染的外发通道送达值班端；事件型告警与阈值型告警分离冷却语义，并引入兜底 TTL 与更及时的过期流转，同时明确 `suppressed` 是否升级为服务端真抑制。
2. **多节点身份与键空间隔离（K2 + K6）**：`POST /api/ingest` 从全局单 token 演进为 per-node 凭据绑定；防抖键 `_ping_streak`、采集器告警 `source`/`dedup_key` 与 `_prune_services()` 全部显式带入 `node_id` 维度。
3. **单一来源与契约收口（K4 + K5 + K6）**：服务台账收口至显式声明（`probe_scope.json` / `extra_ports`）+ agent 上报；`results` 契约设定明确退役窗口；`grm_repos` 与 `update_items` 合并单写；前端 `alerts.ts` 完成四态展示与跨节点竞态防护。
4. **可观测自监控与恢复演练（K7）**：在面板进程之外增加 `/api/healthz` 外部探活与断采告警，把备份从“本机人工抽检”提升为含异地副本与定时自动恢复校验的最小闭环。

## 数据与接口

以下列出与重设计强相关的现行数据模型与接口契约边界（全部挂钩仓库实存路径与行号）：

| 对象 | 现行契约与实存位置 | 发现的偏差/风险 |
| --- | --- | --- |
| `alerts` 表与 `apply_alert_event()` | 建表见 `app/db.py:84-99`（四态 `state` + 兼容 `resolved` + `dedup_key`/`schema_version`/`node_id`/`rule_id`/`ttl_sec`/`expires_at`/`evidence`）；写入见 `app/db.py:832-907` | ① `suppressed` 在 `app/db.py:855-856` 直接 `return False`、不触库，无法抑制既存 `active` 告警；② 冷却查重（`:893-899`）按 `dedup_key` + `message` 在 1800s 内丢弃，若首轮 `firing` 已被 `ok` 关闭，同文案再触发会漏报；③ `ttl_sec` 过期仅在 `db.cleanup()`（`:978-981`，周期 `CLEANUP_INTERVAL_S=3600`）执行，最长延迟可达 `ttl_sec + 3600s` |
| `normalize_alert_event()` | `app/services/aggregator.py:51-109` | 接收 `event_id`、`labels` 字段但不写入返回字典，数据库亦无对应列；目前已在 [0001-ops-ingest-and-ops.md](../runbook/0001-ops-ingest-and-ops.md) 明示“仅接收不存储”，但需在 K3 决定是否落库及让 `event_id` 承担幂等 |
| `POST /api/ingest` | `app/api/ingest.py:28-57`（`_bearer` 与 `_validate_node_ids`）、`:75-142`（双契约分发） | ① 单一全局 `MONITOR_INGEST_TOKEN`，节点校验同时放行 `monitor_nodes.id` 与 `devices.name`，命中后自动登记（`:99-102`），持 token 者可冒充任意 tailnet 节点注入 `firing` 或关闭他人告警；② `data.accepted`（`:103-107` / `app/services/aggregator.py:543-565`）统计的是校验通过并处理过的条数，不等于新增落库行；③ 逐条 `commit` 无整批原子事务 |
| 采集器侧告警与 `_prune_services()` | `app/services/aggregator.py:116,177-214,258,269,364-402,623-625` | `_ping_streak` 仅以 `device_id` 为键；`frp_tunnel:{tid}`、`frp_link:{dev}` 及 `insert_alert()`（`app/db.py:910-920`）不填充 `node_id`；`_prune_services()` 调用无节点参数的 `db.get_services()`，跨节点遍历删除 `auto` 行 |
| `grm_repos` 与 `update_items` | `app/db.py:126-165`、`app/services/aggregator.py:526-537`、`app/api/updates.py:30-33,51-52` | 双写且跨表回查；`UpdateProvider`（`app/collectors/updates/__init__.py:11-17`）在生产链路未被调用 |
| `services` 唯一键与声明文件 | `app/db.py:110-124`（`UNIQUE(node_id, device_id, protocol, port)`）；`app/config.py:198-203`（`SERVICES_SCOPE_FILE`） | `SERVICES_SCOPE_FILE`（`probe_scope.json`）在默认关闭主动扫描后成为公网端口声明核心来源，格式与来源已补入 `runbook/0001`，但与代码侧主动扫描分支并存 |
| 前端 `AlertRow` 与轮询封装 | `web/src/types.ts:281-288`、`web/src/views/alerts.ts:15-41`、`web/src/api.ts:20`、`web/src/main.ts:106-167,219-230` | `AlertRow` 缺失 `state`/`evidence`/`node_id` 字段，界面按 `resolved` 二态渲染；节点切换时并发触发 9 路轮询且不取消在飞旧请求，`guard.ts` 仅防同路重入，旧节点响应可能晚到覆盖 `S.*` |
| `aliyun frps` 采集契约矛盾 | `docs/engineering/research/0001-monitor-data-sources.md:246-260` vs `scripts/ingest_agent.py:205-225` | 调研实测记录 `aliyun` frps 仅监听 `*:7000`、无 dashboard/webServer/metrics，而 `ingest_agent.py` 依赖 `/api/serverinfo` 与 `/api/proxy/{ptype}`，现行手册与调研事实存在未对齐处 |

> **关联已知 API 债务**：[0001-api-backend-contract.md](../spec/0001-api-backend-contract.md) §5 中登记的 `D1`（`devices`/`updates` 缺省 `node` 返回全节点，其余端点缺省本机）与 `D2`（`lab` 区块 `camelCase` passthrough）继续在 `## 待确认` 跟踪。

## 异常与兼容

### 架构盲区清单（合并 `glm-5.4` 与 `step-5` 复核）

| # | 盲区 | 关键证据 | 物理/运行边界与故障影响 |
| --- | --- | --- | --- |
| B1 | **告警零外发** | `app/api/overview.py:24`（仅注释“webhook 二期”）、`app/services/aggregator.py:623-625`、`design/0001:78`（F9）；全 `app/` 检索 `webhook\|smtp\|notify` 无实现 | 无人盯屏或面板进程宕机时，所有 `crit` 告警均无外部触达；这是当前监控系统最核心缺口 |
| B2 | **面板自监控缺失** | `app/main.py:74-81`（调度器与 Web 同进程）、`web/src/main.ts:106-167`（轮询异常静默吞错） | 面板进程卡死、调度器停摆或断采时无任何外部告警信号，仅剩前端保留陈旧数据 |
| B3 | **`ingest` 单 token 无节点绑定** | `app/api/ingest.py:28-57,99-102` | 任一持有全局 token 的节点均可冒充 `devices` 表内任意 tailnet 主机名上报告警并自动注册 `monitor_nodes`，可注入虚假 `firing` 或发送 `ok` 关闭他人告警 |
| B4 | **多节点键空间与 prune 未隔离** | `app/services/aggregator.py:116,177-214,258,269,364-402`、`app/db.py:910-920` | 不同节点同名设备/隧道共享 `_ping_streak` 防抖计数或互相覆盖去重、误 resolve；`_prune_services()` 全表遍历可能误删其他节点 `auto` 行 |
| B5 | **事件型告警 30min 文案冷却漏报** | `app/db.py:893-899`、`app/config.py:249`（`ALERT_COOLDOWN_S=1800`） | 同 `dedup_key` 且同 `message` 在 1800s 内直接丢弃；边缘哨兵的瞬态事件首轮 `ok` 恢复后，30 分钟内同类再触发会被静默吞掉 |
| B6 | **TTL 过期最长延迟 1 小时** | `app/db.py:978-981`、`app/config.py:257`（`CLEANUP_INTERVAL_S=3600`） | 仅在每小时一次的 `cleanup` 扫描中将过期 `active` 行转 `expired`，哨兵停报后告警最长滞留 `ttl_sec + 3600s`；未携带 `ttl_sec` 的告警则永不自动过期 |
| B7 | **`suppressed` 仅丢弃无服务端真抑制** | `app/db.py:855-856` | 当前代码对 `suppressed` 直接返回 `False`、不触库，无法在维护窗口期间主动静默既存 `active` 告警（手册已修正说明，能力仍缺失） |
| B8 | **事件批处理缺乏原子性** | `app/services/aggregator.py:543-565`、`app/db.py:832-907` | 批前校验通过后逐条 `commit`；中途发生 SQLite 异常或进程强杀会导致批次部分生效，而 HTTP 响应无法精确报告成功/失败子集 |
| B9 | **前端告警四态未适配与节点切换竞态** | `web/src/types.ts:281-288`、`web/src/views/alerts.ts:15-41`、`web/src/api.ts:20`、`web/src/main.ts:219-230` | `suppressed`/`expired` 在 UI 上不可区分、`evidence` 不可见；快速切换节点时旧节点在飞请求未取消且返回后无节点快照校验，可能覆盖新节点视图状态 |
| B10 | **`aliyun frps` 无 dashboard 矛盾** | `docs/engineering/research/0001-monitor-data-sources.md:246-260`、`scripts/ingest_agent.py:205-225` | 若线上 `aliyun` frps 确实未开启 dashboard，`ingest_agent.py` 无法采集 `/api/serverinfo` 与 `/api/proxy/*`，与 `runbook/0001` §7 描述的已接入路径需现场复核 |
| B11 | **备份无异地副本与自动恢复演练** | `deploy/backup-db.sh:7-23`（本机保留 14 天）、`deploy/backup-db.service:15`（依赖 `current` 软链） | 主机磁盘损坏时本机备份一并丢失；异常发布回退 `current` 软链时备份脚本随之回退；无定期自动化恢复校验与备份失败告警 |
| B12 | **`cert:sso` 续期闭环与日志窗口短** | `docs/engineering/spec/0001-api-backend-contract.md` D4、`docs/develop/cross-review-report-2026-10-20.md:195-196`（历史记录 journald 约 36h） | `acme.sh` 续期失败在零外发条件下无人知晓，极端情况下可致 SSO 登录中断；短日志窗口导致 `ingest` 异常事后追查困难 |

### 兼容与迁移红线

- **数据库兼容**：`alerts.resolved` 兼容列在前端完成四态适配并经过至少一个稳定周期后才可移除；老库 `taishan_snapshot` 表不在未备份情况下执行 `DROP`。
- **契约兼容**：`log:<node>:<rule_id>` 与 `log_sentinel:<node>:<rule_id>` 当前共享 `dedup_key`，在确认全量边缘哨兵已切至 `events` 契约前不得单方面拆除映射（`app/services/aggregator.py:609-617`）。
- **物理极限说明**：单进程 FastAPI + SQLite + `asyncio` 调度器方案下，**禁止承诺“绝对不丢告警”或“强实时高可用”**——当宿主整机宕机、网络分区或进程 OOM 被强杀时，进程内调度与推送均会同时中断，必须依赖外部探活与独立通道兜底。

## 备选与取舍

### K1–K7 关键拍板项

> 以下每一项均包含现状证据、方案 A/B 及其最强反驳、倾向方向与触发/退出条件。进入 `rfc` / `adr` 阶段前须逐项达成人工决议。

#### K1. 告警外发通道
- **现状证据**：`app/api/overview.py:24`、`app/services/aggregator.py:623-625`、`design/0001:78`（F9）；全仓无外发实现。
- **方案 A（面板内异步 Webhook 推送）**：在 `_alert()` 与 `_ingest_events_blocking()` 确认入库/升级为 `active` 时异步发送 Webhook（钉钉/企业微信/Bark/通用 HTTP）。
  - *最强反驳*：重试、退避、去重、限流全部压进单进程内存/SQLite，且面板自身宕机时仍发不出告警。
- **方案 B（由边缘哨兵本地外发）**：面板仅作聚合展示，告警外发由 `dc-pi` 等边缘节点在本地判定后直接推送。
  - *最强反驳*：面板自身采集的云端告警（磁盘、证书到期、frp 隧道、headscale）仍无任何出口。
- **倾向方向**：**A 为主，B 仅作边缘离线兜底**；同时必须配合 K7 外部探活覆盖“面板本身宕机”。
- **触发/退出条件**：**立即触发**（生产告警系统最低可用底线）。若选型迁移至现成开源告警/监控栈（见文末退出条件），则自建 Webhook 逻辑直接退役。

#### K2. `ingest` 凭据模型
- **现状证据**：`app/api/ingest.py:28-57,99-102`。
- **方案 A（per-node token + 强绑定 `node_id`）**：改为 `MONITOR_INGEST_TOKENS` 映射（或scoped 凭据），校验请求内所有事件的 `node_id` 必须等于 token 绑定的节点，支持单节点吊销与轮换。
  - *最强反驳*：部署复杂度从“全网共用一个 env”上升为“每节点独立凭据”，多机轮换成本增加。
- **方案 B（维持单 token，收紧白名单）**：移除 `devices` 表隐式放行，仅允许 `MONITOR_NODES` 显式登记的节点。
  - *最强反驳*：仍无法阻止任何持 token 节点冒充另一个已登记节点伪造/清除告警。
- **倾向方向**：**方案 A**（过渡期可短时兼容旧 token 映射至受限节点列表，迁移完成即撤除）。
- **触发/退出条件**：**接入第二个非受信或外部上报节点前必须完成**；若未来彻底取消外部 agent 上报，则可直接关闭 `/api/ingest` 并退出本项。

#### K3. `events` 契约冷却、TTL 与真抑制语义
- **现状证据**：`app/db.py:855-856,893-899,978-981`、`app/config.py:249,257`、`app/services/aggregator.py:51-109`。
- **方案 A（事件型绕过文案冷却 + 强制兜底 TTL + 明确 `suppressed`/`event_id` 语义）**：带 `node_id`+`rule_id` 的统一事件跳过 1800s `message` 冷却，缺省 `ttl_sec` 给合理兜底值；TTL 扫描独立为高频轻量任务（如 60s）而非挂在 3600s `cleanup` 内；同时拍板是否落库 `event_id` 做幂等、`suppressed` 是否升级为抑制窗口记录。
  - *最强反驳*：行为变更可能影响仍走旧路径的 `log_sentinel`，且无节制的 `firing` 风暴可能放大外发噪音。
- **方案 B（维持现状，由上报方保证唯一摘要与自带 TTL）**：后端不改冷却与扫描周期，只在手册中约束上报方。
  - *最强反驳*：把正确性负担转嫁给每个边缘 agent，任何一个新哨兵疏忽即造成漏报或永久残留。
- **倾向方向**：**方案 A**（并配套按 `dedup_key` 的最小限频护栏，避免风暴）。
- **触发/退出条件**：与 K1 同批实施。若半年内边缘哨兵仅保留极少量低频规则且已配独立外部监控，可仅修高频 TTL 扫描与冷却，暂缓 `suppressed` 抑制表设计。

#### K4. 服务台账定位
- **现状证据**：`app/config.py:178-203`、`app/services/aggregator.py:364-402`、`docs/engineering/design/0003-monitor-service-registry-ports.md`。
- **方案 A（彻底退役主动分片扫描）**：删除 `10000-19999` 分片游标、`SERVICES_SCAN_BATCH` 与两个止血开关，服务台账完全收敛为「`probe_scope.json` / `extra_ports` 声明式 + `listen_ports` agent 上报」。
  - *最强反驳*：失去初版“部署即登记、零配置发现”的设计卖点。
- **方案 B（保留为默认关闭的排障工具）**：维持现状，需要时手动开开关。
  - *最强反驳*：长期维护数百行几乎不执行的扫描代码与状态机，持续诱发文档漂移（如 `SERVICES_MANUAL` 幽灵配置）。
- **倾向方向**：**方案 A**。
- **触发/退出条件**：在所有目标主机均完成 `host_listen_agent.py` 或等价声明接入后执行退役；若后续明确需要恢复零配置内网发现，须重新设计权限与隔离边界。

#### K5. `results` 契约退役时间表
- **现状证据**：`app/api/ingest.py:110-142`、`app/services/aggregator.py:568-620`、`scripts/ingest_agent.py`。
- **方案 A（定日期硬切/收窄）**：发出迁移指南后限定 1 个发布周期，将 `results` 收窄为纯指标上报（彻底移除 `log_sentinel.payload.rules` 与兼容映射），或评估是否全部统一到新契约。
  - *最强反驳*：远端节点（如 `aliyun` 等）升级窗口不可控，硬切有短时断采风险。
- **方案 B（长期双契约并存）**：保持现状无终止日期。
  - *最强反驳*：三层兼容分支与双去重命名永久留存，扩大每次改动的回归矩阵与安全审视成本。
- **倾向方向**：**方案 A**；前置条件是先盘点全部现存 agent 版本并核实 `aliyun frps` 真实采集方式（G2）。
- **触发/退出条件**：旧契约终止日期不早于最后一个在用 agent 升级完成后的 1 个发布周期。

#### K6. 数据模型统一、多节点隔离与前端四态收口
- **现状证据**：`app/db.py:84-99,126-165,910-920`、`app/services/aggregator.py:116,177-214,258,269,364-402,526-537`、`app/collectors/updates/__init__.py:11-17`、`web/src/types.ts:281-288`、`web/src/views/alerts.ts:15-41`、`web/src/main.ts:219-230`。
- **方案 A（全面节点化键空间 + 单表收口 + 前端四态/竞态修复）**：防抖、采集器告警去重与 `_prune_services()` 全部带 `node_id`；`update_items` 吸收 `grm_repos`（或保留 `/api/grm` 兼容视图而非双写）并拍板 `UpdateProvider` 去留；`alerts` 以 `dedup_key` + `state` 为权威语义并标明 `resolved` 弃用期；前端补齐 `AlertRow` 四态与 `evidence` 展示，且请求携带节点快照丢弃过期响应（配合 `AbortController`）。
  - *最强反驳*：后端改动面较大，可能回归现有单节点告警习惯；`grm` 富字段迁移需同步前端与单测。
- **方案 B（仅限制 `ingest` 只写事件，不动采集器与双表）**：禁止远端节点写快照与触发本地阈值，保持现行单节点隐含假设。
  - *最强反驳*：牺牲多节点指标扩展能力，且前端四态不可见的问题依然未解决。
- **倾向方向**：**拆两步执行——先做低风险高收益的前端四态适配与竞态修复，再在接入第二个真实指标节点前完成后端节点化键空间与单表收口**。
- **触发/退出条件**：前端四态适配可随时独立启动；后端全面节点化须在第二个真实指标节点上线前完成。若半年内明确无新增指标节点，可退出全面重构，仅补齐 `_prune_services()` 防御性 `node_id` 过滤。

#### K7. 面板自监控、异地备份与日志 SLO
- **现状证据**：`app/main.py:74-81`、`deploy/backup-db.sh:7-23`、`deploy/backup-db.service:15`、`docs/develop/cross-review-report-2026-10-20.md:195-196`。
- **方案 A（外部探活 + 异地加密备份 + 自动恢复演练 + 持久化错误日志）**：利用现有 `Agent-Terraform` 巡检或外部轻量探针定期检查 `/api/healthz` 与采集器新鲜度；备份改为独立路径（解耦 `current` 软链）并增加异地同步与定时自动 `integrity_check` 校验；明确 `ingest`/调度器错误日志保留期。
  - *最强反驳*：引入外部探活与异地存储依赖，增加小规模个人基础设施的运维面。
- **方案 B（维持进程内监控 + 本机 14 天备份）**：继续依赖人工访问面板与手工演练。
  - *最强反驳*：面板与宿主同故障域时完全失明，备份可用性与磁盘故障恢复无持续证据。
- **倾向方向**：**方案 A 的最小闭环**（至少一条独立于面板的 `/api/healthz` 外部告警 + 一份异地备份与定时恢复校验）。
- **触发/退出条件**：**面板承载正式生产告警职责前必须完成**。

### 自建云端面板的重新评估与退出条件

自建 `monitor-panel` 的合理收益在于**与既有 `frps`/`headscale`/`grm`/`8899` 只读聚合及终端 ASCII 风格高度贴合，且已沉淀 Casdoor SSO 与 OpenAPI 类型管线**。但继续自建必须正视维护成本与开源替代品的真实能力（禁止以稻草人方式否定开源方案）：

| 候选替代路径 | 优势（公平对比） | 代价/约束 |
| --- | --- | --- |
| **Uptime Kuma + Beszel + 最小告警转发层** | 现成覆盖 HTTP/TCP/证书探测、多机主机指标、Webhook/钉钉/企业微信/Bark 通知、独立状态页与成熟移动端展示，无需自研告警冷却、外发重试与节点凭据模型 | 需轻量适配层或侧边链接承接 `frps` 隧道详情、`headscale` 专项指标、`grm` Release 聚合与 `log_sentinel` 事件流；需要维护 2 个容器而非 1 个服务 |
| **继续演进自建 `monitor-panel`** | 单服务统一聚合所有私有数据源，贴合既有 `Spec`/`API` 与 `Casdoor SSO` | 需自行补齐并长期维护 K1–K7 全部工程债（外发、自监控、per-node 凭据、多节点键空间、四态 UI、双契约迁移、备份闭环） |

**具体退出条件（满足任一即触发重评并启动替换 PoC，停止继续向自建面板投入架构重构）**：

1. **核心缺口长期未闭环**：本文落盘后 30 天内仍未完成 K1（告警外发）与 K7（外部自监控），导致面板继续处于“需人工盯屏、故障无人知”状态。
2. **故障验证成本兑现**：未来 3 个月内发生 ≥1 次因监控盲区、漏报（B5/B6）或自监控缺失（B2）导致的生产服务中断未被及时发现。
3. **重构投入产出失衡**：完成 K1–K7 全部后端重构与前端适配的预估净投入超过“部署 Uptime Kuma + Beszel + 最小 frps/grm 聚合脚本”迁移工时的 **1.5 倍**，或单人月度维护耗时持续高于既有监控收益。
4. **多节点诉求扩张**：纳管服务器/上报节点超过 **5 台**且需细粒度 RBAC、静默排班、值班升级与历史容量分析时，停止在 SQLite 单进程自研栈上继续叠功能。

## 验证

### 本轮文档落盘校验（已执行项，详见任务回执）

```bash
# 1. 文档结构、编号、元信息与相对链接体检（退出码 0，error=0, warning=0）
node C:\Users\32841\.verdor\daemon\plugins\engineering-design\skills\docs-clean\scripts\scan_docs.mjs E:\AllProjects202610\monitor-panel --skip-http

# 2. 新建文档内本地相对链接逐条解析（目标 broken=0）
# 人工/脚本校验 0004-monitor-redesign-decisions.md 中全部 ./ 与 ../ 相对链接均指向实存文件
```

### 后续重设计启动时的回归与验收入口（当前未执行，不代为宣称通过）

```bash
PYTHONPATH=. .venv/bin/pytest tests/ -q        # 后端全量测试
pytest tests/test_issue16_convergence.py -q    # Issue #16 止血与四态迁移回归
pytest tests/test_contract.py -q               # API 契约矩阵
npm run gen:types && npm run typecheck         # OpenAPI 类型闭环
npm run test && npm run build                  # 前端单测与打包构建
```

### K1–K7 落地时必须补齐的边界测试清单

- **K1（外发）**：Mock Webhook 超时/5xx 不阻塞采集调度；同告警周期刷新不重复刷屏；升级（`warn → crit`）可再次触发通知。
- **K2（凭据）**：Token A 尝试上报/关闭 Node B 的事件必须返回 `403`/`400` 且不自动注册 `monitor_nodes`。
- **K3（冷却与 TTL）**：同一 `node_id`+`rule_id` 首轮 `firing → ok` 后，30min 内同文案再次 `firing` 仍须正常告警；无 `ttl_sec` 事件走兜底 TTL；过期转 `expired` 延迟符合目标 SLA。
- **K4/K5（收口与退役）**：主动扫描退役后仅声明端口与 agent 行生效；`results` 切流窗口过期后拒绝旧 `log_sentinel.payload.rules`。
- **K6（隔离与四态 UI）**：双节点同名设备/隧道并发超时/离线互不影响；`_prune_services()` 仅清理目标节点 `auto` 行；前端表格正确渲染与筛选 `active`/`resolved`/`suppressed`/`expired` 及 `evidence`；模拟慢请求后切节点验证旧响应被丢弃。
- **K7（备份与自监控）**：自动化恢复演练脚本在临时路径校验 `PRAGMA integrity_check == ok` 且非空；外部探针模拟 `/api/healthz` 超时能够独立触达告警通道。

## 待确认

| 编号 | 待确认事项 | 是否阻塞后续重构 | 前置/责任方向 | 当前状态 |
| --- | --- | --- | --- | --- |
| **K1** | 告警外发通道选型（方案 A 面板内 Webhook vs B 边缘哨兵本地外发）及接收端 | **是**（阻塞重设计阶段 1 启动） | 用户拍板渠道与静默/限流偏好 | 待确认 |
| **K2** | `ingest` 凭据模型（per-node token 强绑定 vs 单 token 收紧白名单） | **是**（接入第二个非受信上报方前必须） | 用户拍板轮换方式与过渡窗口 | 待确认 |
| **K3** | 事件型告警冷却豁免、兜底 TTL、`suppressed` 真抑制与 `event_id`/`labels` 是否持久化 | **是**（与 K1 绑定，阻塞告警内核定稿） | 用户拍板是否保留抑制窗口需求 | 待确认 |
| **K4** | 服务台账定位（彻底退役主动扫描 vs 保留排障开关） | 否（可待所有目标节点接入 listen agent 后执行） | 盘点主机覆盖度 | 待确认 |
| **K5** | 旧 `results` 契约退役/收窄日期 | 否（须先完成 G2 盘点） | 盘点现存 agent 版本 | 待确认 |
| **K6** | 多节点键空间隔离、`grm_repos`/`update_items` 合并、`UpdateProvider` 去留与前端四态适配排期 | **部分是**（前端四态可先独立做；后端重构在第二个真实指标节点前阻塞） | 结合是否接多节点决策 | 待确认 |
| **K7** | 面板自监控（外部 `/api/healthz` 探活）、异地备份目标与自动恢复演练周期、日志保留 SLO | **是**（承载正式生产告警职责前必须） | 用户拍板异地存储与外部探针载体 | 待确认 |
| **G1** | `design/0001` 与 `design/0003` 何时正式转为 `superseded`（需核定仍有效条款清单） | 否 | 随新版 `rfc → adr` 定稿同步推进 | 待确认 |
| **G2** | 核实线上 `aliyun` frps 是否启用 dashboard，对齐 `research/0001:246-260` 与 `runbook/0001` §7 / `scripts/ingest_agent.py:205-225` | 否（阻塞 K5 收尾） | 实机核验 `aliyun` 节点监听与代理日志 | 待确认 |
| **G3** | 顺手清理项：`deploy/sudoers.monitor:17` 移除 `headscale nodes list`、`app/config.py:263` 移除 `HEADSCALE_CMD`、`deploy/logrotate.conf` 处置、以及 `README.md:49,172,277` 与 `spec/0001` 已知债务 `D1`/`D2` 的最终去留 | 否 | 可拆为独立 chore/docs PR | 待确认 |
