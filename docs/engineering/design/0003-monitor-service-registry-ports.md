# 05 · 服务台账与端口约定（issue #2 方案 C）

> 状态：adr · 日期：2026-08-17 · Scope：monitor · 承接 [0001](./0001-monitor-tech-architecture.md)

> **Issue #16 止血约束说明（2026-12-30）**：主动端口扫描已默认关闭止血——`MONITOR_SERVICES_ACTIVE_SCAN_ENABLED=0`（默认不扫 `10000–19999` 分片）与 `MONITOR_SERVICES_SCAN_LAN_DEVICES=0`（默认不扫非本机 Tailscale 局域网节点）。当前仅探测显式配置的 `MONITOR_SERVICES_EXTRA_PORTS`、已启用的 `manual` 登记及 `MONITOR_SERVICES_SCOPE_FILE` 声明的公网端口；临时排查时可显式置 `1` 并在结束后恢复 `0`（详见 [0001-ops-ingest-and-ops.md](../runbook/0001-ops-ingest-and-ops.md)）。

## 目标与边界

> 版本：v1.0 ｜ 日期：2026-08-17
> 关联：issue #2（服务台账）、issue #1（配置统一）、技术方案 §1.3（MonitorNode 抽象）
> 核心思想：**端口范围即隐式注册表** —— 自定义项目/网站统一绑定在约定区间内，
> 面板自动扫描该区间完成服务发现与探活，部署即登记，零人工维护。

### 1. 端口分区约定（全设备统一遵守）

> **注意**：下表“自动扫描纳管”及第 2 节分片扫描逻辑，仅在显式开启 `MONITOR_SERVICES_ACTIVE_SCAN_ENABLED=1` 时生效；默认 `0` 时不执行 `10000–19999` 分片扫描。此外，当前代码（`app/config.py`）不存在 `SERVICES_MANUAL` 配置入口，`source=manual` 行暂只能直接写库维护。

| 区段 | 用途 | 管理方式 |
|---|---|---|
| <1024 | 系统固定端口（22/53/80/443…） | `db source=manual` 登记（注：当前无 `SERVICES_MANUAL` 配置入口，需手工写库）或 `MONITOR_SERVICES_EXTRA_PORTS` 探测，不自动扫描 |
| 1024–9999 | 存量/通用端口（5000 摄像头、7500 frps dashboard、8080 headscale、8898/8899 面板、9090 metrics） | `db source=manual` 登记（当前无 `SERVICES_MANUAL` 配置入口）或 `MONITOR_SERVICES_EXTRA_PORTS` 探测；不自动扫描 |
| **10000–19999** | **自定义项目/网站约定区** | **显式开启 `MONITOR_SERVICES_ACTIVE_SCAN_ENABLED=1` 时自动扫描纳管（默认 `MONITOR_SERVICES_PORT_RANGE=[10000,19999]`）** |
| 20000–20099 | frp 远程端口池（frps allowPorts） | 走 tunnels 表（frp 采集器），天然不冲突 |

#### 约定区内部分配建议

`10000 + 项目号×10 + 服务序号`，例如：

- 10000–10009：本面板相关（10000 本地预览 / 10001 cloud 面板备用）
- 10010–10019：摄像头/监控类（10010 摄像头 Web）
- 10020–10029：自建 Web 站点
- 10030–10039：数据库/存储类管理端（只绑 tailscale）
- …按项目递增，新项目从下一个 10 段开始

**约束**：任何新服务（Docker 映射、uvicorn、node 等）绑定端口时，自定义服务一律落在
`10000–19999`；固定系统端口不受此约束；frp 隧道远程端口不占本区间。

## 工作方式

### 2. 自动发现机制

> **以下为显式开启 `MONITOR_SERVICES_ACTIVE_SCAN_ENABLED=1`（以及涉及 LAN 目标时开启 `MONITOR_SERVICES_SCAN_LAN_DEVICES=1`）时的行为。** 默认均为 `0`（止血），仅探测本机 `local` 与显式配置/声明端口。

- **扫描目标**：开启 `MONITOR_SERVICES_SCAN_LAN_DEVICES=1` 时为 tailscale 在线设备（devices 表 online=1）+ 本机 127.0.0.1（device_id=local）；默认 `0` 时仅包含本机 `local` 及显式声明的非回环公网目标 IP
- **扫描范围**：`SERVICES_PORT_RANGE` 区间，**分片轮巡**：每轮每设备扫 `SERVICES_SCAN_BATCH`
  （默认 256）个端口，多轮覆盖全量；已登记端口每轮必探（状态保鲜）
- **探测**：TCP 全连接（`asyncio.open_connection`，超时 1.5s，并发 64 硬限）；不做 SYN 半开
- **协议识别**：连接后 `GET / HTTP/1.0`（2s 超时，读 2KB）→ http（status/title/Server 头）；
  否则读 1s banner 判 ssh；其余标记 tcp
- **状态语义**：open → 连续 `SERVICES_MISSING_ROUNDS`（默认 3）轮未开放 → closed
- **行生命周期（2026-08-24 审查新增，治理误报根源）**：closed 不再永久保留——
  - auto 行 closed 距 **last_seen_ts**（最后在线时间；updated_ts 每轮探测都刷新，不可作判据）
    超过 `SERVICES_PRUNE_CLOSED_S`（默认 3600s）→ 删行 + resolve 对应告警
  - 约定区外且不在该设备 extra 配置的 auto 行（历史登记残留）→ 直接删行 + resolve
  - manual 行永不删
- **下线告警降噪**：① 设备离线（休眠）时其服务下线不告警（tailscale ping 同款先例）
  ② 首次发现不足 `SERVICES_ALERT_MIN_AGE_S`（默认 600s）即下线不告警（临时端口）
  ③ 同 source 持续故障只保持**一条** active 告警（不再每 30min 冷却到期堆新行）
- **命名**：人工覆盖名（`SERVICES_ALIASES`，键 `ip:port`）> HTTP `<title>` > `Server` 头 > `设备名:端口`
- **指标**：`latency_ms.<ip:port>` / `reachable.<ip:port>`（group=services，趋势图直接可用）

## 数据与接口

### 3. 数据模型

services 表（`app/db.py`）：`node_id` / `device_id` / `device_name` / `tailscale_ip` / `port` / `name`（人工覆盖）/
`auto_name` / `protocol` / `url` / `http_status` / `latency_ms` / `status`（`open` | `closed` | `unknown` | `listen`）/
`missing_rounds` / `source`（`auto` | `manual` | `agent`）/ `enabled` / `first_seen_ts` / `last_seen_ts` / `updated_ts`，
唯一约束：`UNIQUE(node_id, device_id, protocol, port)`。

- **`source=agent` 与 `status=listen` 语义**：远端节点通过 `listen_ports` 上报监听端口时，聚合层（`app/services/aggregator.py`）写入 `source='agent'` 并采用替换语义（清理本节点不在本轮清单中的 `agent` 行并 resolve 对应告警）；其中 UDP 因无连接语义无法证明“可达”，故写入 `status='listen'`（前端显示“监听中”），不参与可达性告警。
- **`source=manual` 边界**：保留行生命周期免删语义，但当前 `app/config.py` 无 `SERVICES_MANUAL` 配置入口，如需维护 `manual` 行只能直接写库。

### 4. 配置项（.env）

```bash
MONITOR_SERVICES_PORT_RANGE=[10000,19999]   # 约定区
MONITOR_SERVICES_ALIASES={}                 # {"ip:port": "显示名"}
MONITOR_SERVICES_EXTRA_PORTS={}             # 约定区外必探端口（list/dict 两种形态，键=设备 IP/local/*）
                                            #   dict 形态带探测选项：{"443": {"host": "域名", "https": true, "path": "/"}}
MONITOR_SERVICES_PUBLIC_URLS={}             # 服务公网直达地址 {"ip:port": "https://..."}（前端直达列）
MONITOR_SERVICES_SCAN_BATCH=256             # 每轮每设备扫描端口数（分片）
MONITOR_SERVICES_CONNECT_TIMEOUT=1.5        # TCP 连接超时（秒）
MONITOR_SERVICES_HTTP_TIMEOUT=2.0           # HTTP 识别超时（秒）
MONITOR_SERVICES_CONCURRENCY=64             # 并发上限
MONITOR_SERVICES_MISSING_ROUNDS=3           # 连续 N 轮未开放 → closed
MONITOR_SERVICES_PRUNE_CLOSED_S=3600        # closed 距 last_seen 超时 → 删行+resolve（行生命周期）
MONITOR_SERVICES_ALERT_MIN_AGE_S=600        # 首见不足该秒数即下线 → 不告警（临时端口）
MONITOR_INTERVAL_SERVICES=60                # 扫描周期（秒）
```

## 异常与兼容

### 5. 边界与注意事项

1. 端口约定是软约束：区间外的服务不会被自动纳管 → 走 manual 登记；
2. 约定区内第三方工具占用 = 可接受噪音，靠别名/认领收敛；
3. 只扫在线设备 + 本机，离线设备跳过（防超时放大）；
4. 扫描仅限 tailscale 内网 + 回环，不触公网；全连接探测无 root/防火墙问题；
5. 手动登记（source=manual）同样参与探活，但**不做发现**（不在区间内不自动建行）。

## 备选与取舍

- **TCP 全连接探测而非 SYN 半开**：避免 root 权限与防火墙兼容问题（依据「工作方式」§2 与「异常与兼容」§5）。
- **prune 判据取 `last_seen_ts` 而非 `updated_ts`**：`updated_ts` 每轮探测都会刷新，不能真实反映最后在线时间（依据「工作方式」§2）。

## 验证

- 原文档未单列验证命令；Issue #16 默认关闭主动扫描与 LAN 扫描的回归用例位于 `tests/test_issue16_convergence.py`（仅记录仓库实存测试路径，不代为宣称新运行结论）。

## 待确认

- 在 Issue #16 默认关闭 `10000–19999` 主动分片与 Tailscale LAN 设备扫描后，需在新版重设计中拍板：服务台账长期走「显式声明 + `probe_scope.json` / agent 上报」，还是保留可选主动扫描模式及对应适用范围。
