# monitor.dc-sy.cn 统一链路监控面板 — 技术方案设计

> 状态：adr · 日期：2026-08-15（现状增量注记：2026-12-30） · Scope：monitor · 承接 [0001](../research/0001-monitor-data-sources.md)

> **演进与止血约束说明（2026-12-30）**：本文主体为 v1.1 阶段已冻结的历史设计约束，当前受 Issue #16 止血收敛约束（TaiShan 模块退役、主动端口扫描与 Tailscale LAN 设备扫描默认关闭、`alerts` 升级为四态生命周期、`/api/ingest` 收敛为统一事件契约），**待新版重设计替代后转为 `superseded`**。

## 目标与边界

> 版本：**v1.1**（评审修订版，t3 评审"需修改（有条件通过）"已闭环）
> 作者：architect｜日期：2026-08-15（v1.1 修订）
> 关联任务：t2（设计）→ t3（评审）→ t4（修订）；上游 t1（数据源调研）；下游 t3 复审
>
> **现状增量注记（2026-12-30）**：本文主体是 v1.1 时点的历史设计快照，
> 以下内容已演进，以 README、`app/config.py` 与现行专题文档为准：
> - **认证形态变更**：现网已由 nginx Basic Auth 切换为 **Casdoor SSO 唯一门禁**（nginx 443 不写 `auth_basic`；`/api/ingest` 保留防御性豁免块并由应用层 Bearer token 鉴权，详见 `scripts/setup_nginx_cert.sh` 与 `app/main.py`）
> - **SQLite 每日备份方式变更**：服务器无 `sqlite3` CLI，原正文 `sqlite3 .backup` 命令曾导致 exit 127 零备份；已改用 Python 标准库 `sqlite3.Connection.backup()` 执行 WAL 安全热备（见 `deploy/backup-db.sh`）
> - **前端趋势图渲染变更**：已移除 Chart.js（正文 `web/chart.umd.min.js` 等表述已过期），统一改为纯文本 ASCII 趋势图（`web/src/ascii.ts`）
> - 目录结构/API 清单已包含 `collectors/grm.py`、`api/grm.py`、`api/schemas.py`、`api/updates.py`（已退役并移除 `taishan` 模块与视图）
> - 数据模型已包含 `grm_repos`、`update_items`，`services` 唯一键为 `UNIQUE(node_id, device_id, protocol, port)`，`alerts` 表已升级为四态生命周期（`active`/`resolved`/`suppressed`/`expired`）并支持 TTL 过期
> - `/api/ingest` 已上线并收敛为统一事件契约：`MONITOR_INGEST_ENABLED` 控制开关（未启用返回 404）；支持新 `{"schema_version": 1, "events": [...]}` 与旧 `{"results": [...]}` 双契约，详见 [0001-ops-ingest-and-ops.md](../runbook/0001-ops-ingest-and-ops.md)
> - 主动端口扫描默认关闭止血：`MONITOR_SERVICES_ACTIVE_SCAN_ENABLED=0`（不扫 `10000-19999` 分片）与 `MONITOR_SERVICES_SCAN_LAN_DEVICES=0`（不扫非本机 Tailscale 局域网节点）
> - 配置入口统一为 `/opt/monitor-panel/env` 单一权威源 + live 模式启动校验（README §4.1）
> - 采集周期/阈值等默认值以 `app/config.py` 与 `.env.example` 为准（如 `PROBES` 已无 cloud2 占位对）
>
> **现行有效条款 vs 历史快照章节边界**：
> - **当前仍有效条款**：8898 回环监听与 nginx 反代边界（§5）；单进程 FastAPI + 自研轻量 `asyncio` 调度器（§2.1–§2.2）；SQLite WAL + `synchronous=NORMAL` + `busy_timeout`（§2.4）；`monitor` 专用用户 + 最小 sudoers 白名单 + `sanitize()` 脱敏（§3.3、§6 步骤 6）；双通道证书签发与续期原则（§2.5）；与 8899 面板并列共存只读消费策略（§4）。
> - **历史快照章节（勿按原文直接执行）**：§1.2/§2.3 中的 Chart.js 选型；§2.5/§3.1/§6/§8 中所有 Basic Auth 默认开启条款；§3.2 目录树（含 `chart.umd.min.js`、`deploy.yml`、`logrotate.conf` 规则且缺少 `grm`/`updates` 等模块）；§3.5 旧版 SQL（缺少 `grm_repos`/`update_items` 与 `alerts` 四态扩展列）；§6 运维常态化中的 `sqlite3 .backup` 命令与 logrotate；§9 M1–M5 历史里程碑规划。

### 修订记录

| 版本 | 日期 | 修订人 | 摘要 |
|---|---|---|---|
| v1.0 | 2026-08-15 | architect | 初版技术方案（t2 产出） |
| v1.1 | 2026-08-15 | architect | 按 t3 评审闭环：①🔴证书签发改双通道（HTTP-01 预检 8a + certbot/acme.sh 双通道 + 阿里云 AK DNS-01）②7 项必须修正（frps per-type 端点、F1 补 latency/packet_loss、脱敏层、ping 超时语义+并发限流、monitor 用户+sudoers 白名单、SQLite busy_timeout/synchronous、调度器 overrun+jitter）③运维补缺 4 项（安全组确认、nginx/letsencrypt 快照、日志轮转、每日 db 备份）④风险清单更新（ingest 可达性二期方案、8899 加固排期） |

### 0. 设计目标与约束

**目标**：在 cloud（124.221.190.237，腾讯云 Ubuntu 22.04，ssh 别名 dc-sy）上部署 `monitor.dc-sy.cn`，整合 **frp 隧道监控 + tailscale 设备/连接质量监控 + 云服务器健康**，并为"第二个云服务器兜底 / 双公网 IP"预留扩展位。

**已确认环境事实**（2026-08-15 实测）：

| 设施 | 现状 |
|---|---|
| nginx | `dc-sy.cn`（→ 127.0.0.1:8899 + /cam/ → 20002）、`headscale.dc-sy.cn`（→ 127.0.0.1:8080，WebSocket 升级）两个站点 |
| frps | `/etc/frp/frps.toml`，bind 7000，dashboard `127.0.0.1:7500`（admin/basic auth），allowPorts 20000–20099 |
| 现有监控面板 | FastAPI + uvicorn `:8899`（**注意：绑定 0.0.0.0，公网可直连，`GET /` 无鉴权** — 既有风险，见 §8 E2），端点：`POST /api/report`、`GET /api/status`（含 **latency_ms / packet_loss_percent**，t1 已实测）、`GET /api/history/{id}`（上限 14 天/500 点）、`POST /api/power/*`、`GET /`；SQLite + asyncio + echarts |
| headscale | 控制面 `127.0.0.1:8080`，metrics `127.0.0.1:9090`，grpc `127.0.0.1:50443`，内嵌 DERP region 999（STUN 3478），前缀 100.64.0.0/10；服务以专用用户 `headscale` 运行；`tailscaled.sock` 权限 **666**（普通用户可连 socket，CLI 是否免 sudo 以实测为准） |
| tailscale | 4 台设备 100.64.0.1–4 |
| DNS | **dc-sy.cn 的 NS = dns31/32.hichina.com（阿里云 hichina，实测确认）** → DNS-01 挑战必须走阿里云 API；**ICP 备案状态未知（需向用户确认）** |
| 证书 | `/etc/letsencrypt/live/` 权限 **700（root only）** → 证书到期扫描需提权（sudoers 白名单覆盖）；headscale 部署曾因腾讯云 webblock 拦截 HTTP-01 改走 DNS-01（队长经验） |
| cloud 监听端口 | 22 53 80 139 443 445 7000 7500 8080 8899 9090 20000 20001 20002（8898 **空闲** ✓） |
| 域名 | monitor.dc-sy.cn **DNS 尚未添加**（用户将添加 A 记录 → 124.221.190.237） |

**硬约束**：
1. 端口避开：22/53/80/139/443/445/7000/7500/8080/8899/9090/20000-20002（及 3478 STUN、50443 grpc、3080 本地 dsh）。新面板端口 **8898**，仅绑 127.0.0.1。
2. 不得破坏现有生产服务；采集端契约（8899 agent 上报协议）是不可变基线。
3. 数据源细节以研究员 t1 报告为准（本版已按其 A/B 节实测校准 frps 端点与 8899 字段）。

### 1. 功能范围设计

#### 1.1 必含功能（MVP 核心，⭐⭐⭐）

| # | 功能 | 数据来源（v1.1 校准） | 采集周期 | 展示 |
|---|---|---|---|---|
| F1 | frp 隧道状态 + 流量 + **链路质量** | frps dashboard API（127.0.0.1:7500，basic auth）：`/api/serverinfo` + **per-type 端点 `/api/proxy/tcp\|udp\|http\|https\|stcp\|xtcp`**（t1 B5 实测；`/api/proxy/all` 是否存在未验证 → 采集器**先探测一次**，存在则用之，否则聚合 per-type）；**补充消费 8899 `/api/status`（Bearer token）的 `latency_ms / packet_loss_percent / frpc_alive / frps_alive / 带宽上下行`**（t1 A3 实测字段，frp 链路质量维度，并入 samples） | 30s | 隧道列表（名称/类型/远程端口/状态/出入流量）、链路延迟/丢包趋势、frps 在线状态 |
| F2 | tailscale 设备列表 + 连接质量 | `tailscale status --json`（Peer: HostName/TailscaleIPs/OS/Online/LastSeen/RxBytes/TxBytes/CurAddr/Relay）；`tailscale ping <ip>` 延迟与路径（直连 vs DERP） | 状态 30s；ping 60s/台轮巡 | 设备卡片/表格、延迟趋势、DERP/直连徽标；**device_map 关联 8899 设备身份**（见 1.4） |
| F3 | 云服务器健康 | 本机采集（psutil：CPU/内存/磁盘/负载/带宽） | 30s | 资源仪表盘、磁盘分区条、负载曲线 |

#### 1.2 建议含功能（按优先级）

| # | 功能 | 优先级 | 数据来源 | 说明 |
|---|---|---|---|---|
| F4 | 公网 IP 连通性探测（多云兜底雏形） | ⭐⭐⭐ | cloud 主动探测：ICMP/TCP/HTTP 到第二台云服务器公网 IP；未来对等反向探测 | "双公网 IP 互检"：A 失联时从 B 视角判断故障方位。本期 cloud→cloud2 单向 + 探测框架 |
| F5 | SSL 证书到期提醒 | ⭐⭐ | 扫描 `/etc/letsencrypt/live/*/cert.pem`（**目录 700，需 sudoers 白名单提权**）+ nginx 站点清单 | <30 天黄、<7 天红；无效/不可读目录记日志跳过（E16） |
| F6 | headscale 控制面健康 | ⭐⭐ | `127.0.0.1:9090/metrics` 关键指标 + 8080 TCP 探活 + DERP region 999 状态 | 控制面是全网单点，必须可见 |
| F7 | 出站延迟（公共网络质量） | ⭐⭐ | ICMP 到 223.5.5.5/1.1.1.1/114.114.114.114；TCP 到 example.com:443/cloud2:443；DNS 解析耗时 | ICMP 需 `cap_net_raw`（经 sudoers 白名单放行 ping，见 §6 步骤 6） |
| F8 | 历史趋势曲线 | ⭐⭐ | SQLite samples + Chart.js | 24h/7d/30d，查询时按桶降采样 |
| F9 | 告警事件流 + webhook 通知 | ⭐ | 阈值引擎 + alerts 表；通知走钉钉/企业微信/邮件 | MVP 面板内红黄灯 + 事件流；webhook 二期 |
| F10 | 旧 8899 面板入口 | ⭐ | 链接/反代 | 首页入口，避免功能割裂 |

#### 1.3 扩展位设计：监控节点（MonitorNode）抽象 ⭐⭐⭐

1. **数据模型预留 `node_id`**：devices/tunnels/samples 全表带 `node_id`，本期恒为 `cloud-1`，二期接 `cloud-2` 零 schema 变更。
2. **采集器双形态**：自采（cloud 面板内）vs 远端 agent 上报（远端节点跑轻量 agent，调用 `POST /api/ingest`，已上线，见 §7）。
3. **探测对配置化**：`config.probes = [(src_node, dst_ip, kind)]`，加节点 = 加一行配置。

#### 1.4 补充设计（评审 A 节遗漏项）

1. **device_map 身份映射（评审遗漏 1）**：tailscale HostName（oppo-pad-mini 等）与 8899 device_id（cloud-server/desktop/laptop）是两套身份。`config.device_map = {"oppo-pad-mini": "laptop", ...}`（可选），用于"frp 链路质量 ↔ tailscale 设备"对照展示；缺失不阻塞，仅展示侧关联。
2. **metric_name 枚举约束（评审遗漏 2）**：指标名收敛为常量/枚举（`constants.py`），`db.insert_sample` 白名单校验，防脏指标名污染趋势查询。

## 工作方式

### 3. 架构设计（总体架构、目录与模块职责）

#### 3.1 总体架构图

```
                        ┌─────────────────────────────────────────────┐
                        │            用户浏览器（任意设备）              │
                        └──────────────────┬──────────────────────────┘
                                           │ https://monitor.dc-sy.cn
                                           ▼
                        ┌─────────────────────────────────────────────┐
                        │            nginx :80/:443 (cloud)            │
                        │  monitor.dc-sy.cn → 127.0.0.1:8898           │
                        │  Basic Auth 默认开启                          │
                        │  /api/ingest 单独暴露 + Bearer 鉴权            │
                        └──────────────────┬──────────────────────────┘
                                           │ http://127.0.0.1:8898
                        ┌──────────────────▼──────────────────────────┐
                        │   monitor-panel (uvicorn 单进程, 用户 monitor)│
                        │  ┌────────────┐  ┌────────────────────────┐ │
                        │  │  API 层     │  │ 调度器 (asyncio, 最小堆)│ │
                        │  │ overview   │  │ overrun跳过+jitter     │ │
                        │  │ devices    │  └──────┬────────────────┘ │
                        │  │ frp/history │         │ 采集结果(规范化)  │
                        │  │ certs      │  ┌──────▼────────────────┐ │
                        │  └─────┬──────┘  │  Collectors 集合       │ │
                        │        │         │  frp/tailscale/        │ │
                        │  ┌─────▼──────┐  │  headscale/system/     │ │
                        │  │ Aggregator │  │  network/certs         │ │
                        │  │ 快照+阈值判定│  │  统一 sanitize() 脱敏   │ │
                        │  └─────┬──────┘  └──────┬────────────────┘ │
                        │        ▼                ▼                  │
                        │  ┌─────────────┐  ┌────────────────────┐   │
                        │  │ SQLite(WAL, │  │ 静态 Web (Chart.js) │   │
                        │  │ busy_timeout│  └────────────────────┘   │
                        │  │ synchronous │                           │
                        │  │ =NORMAL)    │                           │
                        │  └─────────────┘                           │
                        └──────┬──────────────────────────┬──────────┘
                               │                          │
              ┌────────────────▼───────────┐  ┌──────────▼─────────────┐
              │ 数据源（经 sudoers 白名单）   │  │ 未来扩展：cloud-2 节点   │
              │ frps dash 127.0.0.1:7500   │  │ agent → nginx 暴露的    │
              │ headscale 9090 metrics     │  │ /api/ingest（已上线）   │
              │ tailscale status/ping(白名单)│  │ + 对等探测对           │
              │ /proc /sys psutil          │  └────────────────────────┘
              │ letsencrypt(白名单读 700 目录)│
              └─────────────────────────────┘
```

#### 3.2 目录结构（本地 = 部署，保持一致）

本地开发：`/home/dc/projects/monitor-panel/`；cloud 部署：`/opt/monitor-panel/`（releases/current 原子切换）。

```
monitor-panel/
├── app/
│   ├── __init__.py
│   ├── main.py            # FastAPI 入口：路由挂载、lifespan 启停调度器、/api/healthz
│   ├── config.py          # 配置集中：端口/周期/阈值/frps-headscale 地址/探测对/device_map；
│   │                      #   敏感项从 env 注入（MONITOR_*），文件权限 600，.env 不入 git
│   ├── constants.py       # metric_name 枚举（F1 链路质量/流量、F2 延迟、F3 资源、F4-F7 探测）
│   ├── db.py              # SQLite(WAL+synchronous=NORMAL+busy_timeout=5000) 连接、建表、
│   │                      #   采样写入(白名单校验)/历史查询(降采样)/清理；借鉴 8899 db.py
│   ├── scheduler.py       # 轻量 asyncio 调度器：最小堆 + overrun跳过 + jitter + 单调时钟
│   ├── collectors/
│   │   ├── __init__.py    # 采集器注册表（周期 → collector）
│   │   ├── base.py        # Collector 基类：run_once() → CollectorResult(node_id, group,
│   │   │                  #   metrics[])；统一 sanitize() 脱敏层（过滤公钥/密钥指纹字段）；
│   │   │                  #   mock=True 本地开发模式
│   │   ├── frp.py         # frps dashboard（serverinfo + per-type proxy 端点，先探测 /api/proxy/all）；
│   │   │                  #   + 8899 /api/status 的 latency_ms/packet_loss_percent/带宽
│   │   ├── tailscale.py   # tailscale status --json（经 sudoers 白名单）；ping 轮巡（Semaphore 限并发）
│   │   ├── headscale.py   # 9090 metrics 关键指标 + 8080 TCP 探活 + DERP 状态
│   │   ├── system.py      # psutil：CPU/内存/磁盘/负载/吞吐（磁盘扫描走 asyncio.to_thread）
│   │   ├── network.py     # 探测对执行：ICMP/TCP/HTTP/DNS（asyncio 并发 + 硬超时）
│   │   └── certs.py       # letsencrypt 证书到期扫描（sudoers 白名单读 700 目录；坏目录跳过）
│   ├── services/
│   │   ├── __init__.py
│   │   ├── aggregator.py  # 最新结果 → 内存快照 + 派生指标 + 阈值判定（含 ping 超时语义，§6 步骤 6）
│   │   └── history.py     # 趋势查询：range + bucket 降采样（AVG/MAX）
│   └── api/               # 只读 API；除 /api/ingest 外无写端点
│       ├── __init__.py
│       ├── overview.py    # GET /api/overview
│       ├── devices.py     # GET /api/devices, POST /api/devices/{id}/ping（限流 5s/设备）
│       ├── frp.py         # GET /api/frp
│       ├── history.py     # GET /api/history
│       ├── system.py      # GET /api/system, /api/certs, /api/network
│       └── ingest.py      # POST /api/ingest（远端 agent 上报，Bearer token 鉴权；双契约兼容）
├── web/
│   ├── index.html         # 单入口：侧栏 + tmux 状态行 + 视图容器（引用 dist/app.js）
│   ├── src/               # TypeScript 源码（esbuild → dist/，tsc --noEmit 门禁）
│   │   ├── main.ts        # 入口：hash 路由 + 轮询调度 + 视图装配
│   │   ├── types.ts       # API 契约类型（与后端 {ok,data,ts} 信封对齐）
│   │   ├── api.ts         # fetch 封装（类型化返回 + 错误归一）
│   │   ├── state.ts       # 轮询结果缓存（overview/devices/frp/certs/probes/alerts/healthz）
│   │   ├── ascii.ts       # ASCII sparkline/水平条/字符画（纯函数）
│   │   ├── fmt.ts         # 字节/时间/百分比/毫秒格式化
│   │   ├── ui.ts          # 终端窗口/状态字符/表格/日志行组件
│   │   └── views/         # 视图注册表（每视图一模块）
│   │       ├── overview.ts devices.ts tunnels.ts links.ts
│   │       ├── probes.ts certs.ts alerts.ts settings.ts
│   │       └── index.ts   # views 注册表 + 占位视图
│   ├── dist/              # esbuild 产物（入 git，cloud 免构建）
│   ├── chart.umd.min.js   # vendored Chart.js（备用）+ CHARTJS-LICENSE
│   └── style.css          # A1 token 系统（炭蓝黑/磷光青/琥珀/星芒蓝紫）
├── scripts/
│   ├── deploy.sh          # rsync → 备份 → 符号链接切换 → systemctl reload → 健康检查 → 回滚
│   └── setup_nginx_cert.sh# nginx server block + Basic Auth + 双通道签发（--issuance http|dns）
├── deploy/
│   ├── sudoers.monitor    # monitor 用户 sudoers 白名单（tailscale/headscale/ping/证书只读）
│   ├── logrotate.conf     # 日志轮转规则
│   └── backup-db.service  # + backup-db.timer：每日 SQLite 备份
├── tests/                 # mock 数据源冒烟测试
├── requirements.txt       # fastapi uvicorn httpx psutil
├── monitor-panel.service  # systemd 模板（User=monitor，127.0.0.1:8898，StartLimit 防风暴）
├── deploy.yml             # （如走 linux-ops deploy 原子部署）
└── README.md
```

#### 3.3 模块职责

| 模块 | 职责 | 关键点 |
|---|---|---|
| **collectors** | 每源一采集器，产出规范化 `CollectorResult` | async 强制 + 每步超时；**统一 `sanitize()` 脱敏**（tailscale status --json / headscale nodes list 含节点公钥/密钥指纹，日志与入库前过滤）；同步调用 to_thread；独立 try/except |
| **aggregator** | 汇总最新结果 → 内存快照；写 samples（指标白名单）；派生指标 + 阈值判定 | 30s 内 API 读一致快照；**ping 超时语义**：在线但超时=warn 防抖（连续 3 轮）、离线=展示不告警 |
| **api** | 只读路由；手动 ping 限流（5s/设备） | 除 /api/ingest 外无写端点；统一 `{ok, data, ts}` |
| **web** | 视图注册表 + hash 路由 + ASCII 渲染层 | 类型化 API 契约（types.ts）；加视图 = 注册 views 表项；轮询 5–10s；状态字符 ■/▲/✕；esc() 全量转义 |

### 5. 端口规划

**新面板端口：8898（仅 127.0.0.1 监听）** ✅

| 依据 | 说明 |
|---|---|
| 避开所有在用端口 | 实测 cloud 监听：22 53 80 139 443 445 7000 7500 8080 8899 9090 20000-20002；另有 3478(STUN)、50443(grpc)。8898 实测空闲 |
| 记忆与归类 | 与 8899 相邻同属监控家族；避开 frps allowPorts 20000-20099 隧道区间 |
| 安全 | 只绑 127.0.0.1；nginx 层 Basic Auth 默认开启 |
| 备选 | 8900 |

frps dashboard（7500）、headscale metrics（9090）均为**只读消费**，不加端口不改监听。**安全组双确认（评审 D1）**：腾讯云控制台确认安全组**仅放行 22/80/443**，8898/7500/9090 无公网入站规则（回环监听 + 安全组规则双保险）。

### 6. 部署步骤（v1.1 修订版）

> 前置：用户添加 DNS A 记录 `monitor.dc-sy.cn → 124.221.190.237`；**确认 dc-sy.cn ICP 备案状态**（决定证书通道）；**确认/提供阿里云 RAM AK（DNS 权限，DNS-01 兜底用）**。
> DNS 生效前可先用 `ssh -L 8898:127.0.0.1:8898 dc-sy` 隧道本地预览验证。

**步骤 0 — 安全组确认（评审 D1，新增）**：腾讯云控制台核验安全组仅放行 22/80/443；8898/7500/9090 无公网入站规则；记录核对结果入部署日志。

1. **本地开发（WSL）**：`/home/dc/projects/monitor-panel/` 建项目；`uv venv` + requirements（fastapi uvicorn httpx psutil）；collectors 默认 `mock=True` 跑通全部 API 与 UI；tests 冒烟通过。
2. **git**：初始化（master），敏感项（.env、密钥）入 .gitignore，提交推私有远程，打 tag `v0.1.0`。
3. **cloud 上传**：首次 `git clone` 到 `/opt/monitor-panel/`；后续 rsync（exclude .git/venv/.env）。
4. **备份（评审 D3，v1.1 扩展）**：部署前 tar 备份当前 `/opt/monitor-panel`（如非首装）+ **`/etc/nginx`、`/etc/letsencrypt` 快照**（动 nginx/certbot 前的兜底，可用 linux-ops snapshot 工具留 ref）；数据库备份。
5. **原子切换**：`releases/<ts>` + `current` 符号链接；deploy.sh 内置健康检查 + 失败自动回滚。
6. **systemd + 权限模型（评审 C5/E7，v1.1 核心修订）**：
   - **推荐：专用用户 `monitor` + sudoers NOPASSWD 白名单**（不复制 8899 的 root 运行模式——Web 服务 root 运行把攻破面放大到整机）：
     ```
     # /etc/sudoers.d/monitor-panel
     monitor ALL=(root) NOPASSWD: /usr/bin/tailscale status --json, \
       /usr/bin/tailscale ping *, \
       /usr/bin/headscale nodes list -o json, \
       /bin/ping -c 4 *, /usr/bin/openssl x509 -in /etc/letsencrypt/live/*/cert.pem -noout -enddate
     ```
     - **参数校验防注入**：tailscale ping 目标在 Python 侧正则校验（`^[0-9a-fA-F:.\-]+$`，仅 IP/主机名字符），exec 走参数列表不走 shell。
     - ICMP 权限依赖：F7 出站 ping 经白名单 `/bin/ping`（cap_net_raw 由 ping 的 setuid 或 sudo 承担）；headscale CLI 读 `/var/lib/headscale` 由 sudo 规避；`/etc/letsencrypt/live` 700 目录读由白名单 openssl 命令规避。
     - `tailscaled.sock` 权限实测 666，若实测 `tailscale status` 无需 sudo 则可免白名单该项（以实测为准）。
   - **若开发期坚持 root**：README 记录权衡（Web 攻破面=整机），**排期 M5 收敛为 monitor 用户 + 白名单**。
   - systemd 单元：`User=monitor`、`ExecStart` 指向 `current`、`Restart=on-failure` + **`StartLimitIntervalSec=300` / `StartLimitBurst=5` 防重启风暴（评审 C4/E15）**；日志 journald。
7. **nginx**：`setup_nginx_cert.sh` 生成 server block → 127.0.0.1:8898（标准反代头 + **Basic Auth 默认开启**，htpasswd 由脚本生成，`nginx -t && reload`）。
8. **预检 8a（评审 C1 阻塞项，新增）**：DNS 生效后从**外部网络**（无代理视角）执行：
   ```
   curl -sI --max-time 10 http://monitor.dc-sy.cn/.well-known/acme-challenge/probe
   ```
   - 404/200（nginx 正常）→ 走 http 通道；302 到 webblock.tencentyun.com / qcloud 拦截页 → 走 dns 通道。
   - 结合步骤 0 的备案确认结果，确定 `--issuance` 参数。
9. **证书签发（评审 C1，v1.1 双通道）**：
   ```
   scripts/setup_nginx_cert.sh --issuance http   # certbot --nginx -d monitor.dc-sy.cn（HTTP-01）
   scripts/setup_nginx_cert.sh --issuance dns    # acme.sh --issue --dns dns_ali -d monitor.dc-sy.cn（阿里云 AK，推荐兜底）
   ```
   - dns 通道：Ali_Key/Ali_Secret 注入（RAM 子账号，仅 DNS 解析读写权限），凭据文件 600 不入 git。
   - 不动现有 dc-sy.cn / headscale 证书与续期任务。
10. **续期配置（评审 C1 要求，新增）**：与签发方式一致——http 通道沿用 certbot timer；dns 通道配置 acme.sh `--cron` 自动续期（复用同一凭据）+ 续期后 reload nginx（install-cert/--reloadcmd）。上线 checklist 验证续期 dry-run。
11. **健康检查**：`curl -fsS https://monitor.dc-sy.cn/api/healthz`；页面截图核验（vision 清单：总览卡片/设备表/隧道表/趋势图/状态灯）。
12. **回滚预案**：`deploy.sh --rollback` 切回上一 releases + restart + 健康检查；数据库 schema 向前兼容，回滚仅丢新采样。

**运维常态化（评审 D4/D5，v1.1 新增）**：
- **日志轮转**：journald 容量上限（`SystemMaxUse=200M`）或 `/etc/logrotate.d/monitor-panel`（文件日志 7 天 × 10MB × 4 份）——文件+journald 双份中文件份必须轮转，防磁盘涨满。
- **每日数据库备份**：systemd timer（`backup-db.timer`）每日 `sqlite3 monitor.db ".backup /opt/monitor-panel/backups/monitor-$(date +%F).db"`（WAL 下安全），保留 14 份，与既有备份计划合并。

**上线 checklist**：DNS 生效 ✓ / 备案状态确认 ✓ / 安全组仅 22/80/443 ✓ / 8898 空闲且回环绑定 ✓ / **预检 8a 通过或已用 DNS-01 签发** ✓ / certbot/acme.sh 签发成功 + 续期 dry-run ✓ / nginx -t ✓ / Basic Auth 生效 ✓ / systemd enabled + StartLimit ✓ / /api/healthz 200 ✓ / 页面截图核验 ✓ / 备份快照存在 ✓ / 日志轮转与 db 备份 timer 就绪 ✓。

### 9. 里程碑与开发计划（v1.1 更新）

| 阶段 | 内容 | 产出 / 评审闭环项 |
|---|---|---|
| M1 骨架 | 脚手架、config/db(PRAGMA)/scheduler(overrun+jitter)/healthz、mock 采集器、单页框架 | 本地空面板跑通 |
| M2 数据源接入 | frp（**per-type 端点 + 8899 latency/packet_loss**）+ tailscale + system 真实接入（对齐 t1 字段）；**脱敏层 sanitize()**；**sudoers 白名单落地** | 双模式验证（mock + cloud 实数据）；修正项 2/3/4/6 闭环 |
| M3 面板完善 | overview 聚合、设备/隧道表（含 device_map 对照）、趋势图、证书/headscale/网络探测 | 完整面板；修正项 5/7 闭环 |
| M4 部署上线 | 步骤 0–12 全量：安全组确认 → 原子部署 → systemd(monitor 用户) → nginx(Basic Auth) → **预检 8a → 双通道签发 → 续期配置** → 健康检查 → 截图核验；**日志轮转 + 每日 db 备份 timer 就绪** | monitor.dc-sy.cn 上线；**阻塞项 1 + 运维补缺 D1/D3/D4/D5 闭环** |
| M5 加固扩展 | Basic Auth 复核、告警 webhook、**8899 加固前置任务（需用户审批）**、cloud-2 节点接入（agent + nginx 暴露 /api/ingest + 探测对） | 多云兜底就绪；E2/E10 闭环 |

## 数据与接口

#### 3.4 API 设计

| 端点 | 方法 | 说明 | 响应要点 |
|---|---|---|---|
| `/api/overview` | GET | 聚合总览（主轮询点） | frp 隧道数/在线数、ts 设备数/在线数、derp 状态、云健康摘要、证书到期 Top、告警数 |
| `/api/devices` | GET | tailscale 设备列表 | HostName/IP/OS/Online/LastSeen/Relay/直连/RxTx/最近延迟/**映射的 8899 device_id** |
| `/api/devices/{id}/ping` | POST | 手动 ping（只读，限流 5s/设备） | 延迟 ms、路径（直连/DERP）、丢包 |
| `/api/frp` | GET | frps 隧道 + 链路质量 | 名称/类型/远程端口/状态/出入流量/**latency_ms/packet_loss**/更新时间 |
| `/api/system` | GET | 本机资源 | CPU%/内存%/磁盘%/负载/吞吐 |
| `/api/network` | GET | 公网探测结果 | 每探测对：类型/目标/延迟/可达性/时间 |
| `/api/certs` | GET | 证书到期 | 域名/到期/剩余天数/状态（ok/warn/crit） |
| `/api/history?metric=&range=&bucket=` | GET | 趋势（降采样） | 时间序列；range=1h/24h/7d/30d |
| `/api/healthz` | GET | 探活 | `{ok, uptime}` |
| `/api/ingest` | POST | 远端节点上报（已上线，Bearer token） | 兼容 `{schema_version:1, events:[...]}` 与旧 `{results:[...]}` 批量契约 |
| `/` | GET | 单页面板 | index.html |

**暴露策略（现行）**：服务仅监听 127.0.0.1；Web 面板由 SSO（Casdoor OIDC）/ nginx 反代保护；`/api/ingest` 已通过 nginx 单独 `location = /api/ingest`（`auth_basic off`）暴露，应用层强制 Bearer token 鉴权（`MONITOR_INGEST_ENABLED=0` 时返回 404，见 §7）。

#### 3.5 数据模型（SQLite）

```sql
CREATE TABLE monitor_nodes (
  id          TEXT PRIMARY KEY,      -- 'cloud-1', 'cloud-2'
  name        TEXT NOT NULL,
  role        TEXT DEFAULT 'primary',-- 'primary' | 'fallback'
  public_ip   TEXT,
  enabled     INTEGER DEFAULT 1,
  last_seen_ts REAL
);

CREATE TABLE devices (
  node_id      TEXT NOT NULL,
  device_id    TEXT NOT NULL,        -- tailscale 稳定 ID
  name         TEXT,                 -- HostName（显示名）
  tailscale_ip TEXT,
  os           TEXT,
  online       INTEGER,
  relay        TEXT,                 -- 'direct' 或 DERP region code
  last_seen_ts REAL,
  rx_bytes     INTEGER,
  tx_bytes     INTEGER,
  updated_ts   REAL,
  PRIMARY KEY (node_id, device_id)
);

CREATE TABLE tunnels (
  node_id       TEXT NOT NULL,
  tunnel_id     TEXT NOT NULL,       -- frps proxy name
  type          TEXT,                -- tcp/udp/http/https
  remote_port   INTEGER,
  local_addr    TEXT,
  status        TEXT,                -- running/offline
  traffic_in    INTEGER,
  traffic_out   INTEGER,
  updated_ts    REAL,
  PRIMARY KEY (node_id, tunnel_id)
);

CREATE TABLE samples (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  node_id      TEXT NOT NULL,
  metric_group TEXT NOT NULL,        -- frp_traffic|frp_link|ts_latency|system|network|cert_days|headscale
  metric_name  TEXT NOT NULL,        -- 白名单枚举（constants.py 校验）
  value        REAL NOT NULL,
  ts           REAL NOT NULL
);
CREATE INDEX idx_samples_lookup ON samples(metric_group, metric_name, ts);

CREATE TABLE alerts (
  id       INTEGER PRIMARY KEY AUTOINCREMENT,
  ts       REAL NOT NULL,
  level    TEXT NOT NULL,            -- info|warn|crit
  source   TEXT NOT NULL,
  message  TEXT NOT NULL,
  resolved INTEGER DEFAULT 0
);
```

**v1.1 补充**：
- `metric_name` 走 constants.py 枚举白名单，insert 校验。
- frps 流量计数重启归零（E17）：samples 存原始值，aggregator 检测重置（当前值 < 上次值 → 标记 reset）；前端对骤降画虚线提示；后端 delta 计算二期。
- 8899 历史上限 14 天/500 点（E18）：**frp 链路质量长周期趋势由新面板自采**（F1 上线即自采 latency/packet_loss 入 samples），不依赖 8899 历史。

**清理策略**：samples 30 天（每小时删 + wal_checkpoint）；alerts 90 天；devices/tunnels 只留最新。

**阈值默认值**（config.py）：ts 延迟 >200ms warn / >500ms crit；丢包 >2%/5%；证书 <30d/<7d；磁盘 >85%/92%；frp 隧道离线即 warn；**ping 超时：在线但超时 → warn（连续 3 轮防抖），离线 → 展示不告警**。

## 异常与兼容

### 7. 多云兜底 / 双公网 IP 扩展设计（二期路径）

**场景**：接入 cloud-2（公网 IP 2.2.2.2），实现"cloud 挂了由 cloud-2 兜底""双公网 IP 互检"。

**节点接入三步**：
1. cloud-2 部署轻量 agent（同一仓库：collectors + `POST /api/ingest`，Bearer token）。
2. cloud 主面板 `monitor_nodes` 加 `('cloud-2','fallback','2.2.2.2')`；samples/devices/tunnels 按 node_id 自动分区。
3. `config.probes` 加探测对（cloud-1→2.2.2.2 与 cloud-2→124.221.190.237 对等互检）。

**`/api/ingest` 现行实现状态（原 E10 已闭环）**：
> - nginx 已配置单独 location：`location = /api/ingest`（`auth_basic off` + `limit_except POST { deny all; }`），proxy_pass 到 `127.0.0.1:8898`。
> - 应用层强制 Bearer token（`hmac.compare_digest`），`MONITOR_INGEST_ENABLED=1` 时若 `MONITOR_INGEST_TOKEN` 缺失则拒绝启动。
> - `MONITOR_INGEST_ENABLED=0` 时返回 404，仅用于未显式启用的环境防误暴露；已不再是“二期预留”。
> - 详细契约与运维步骤见 [0001-ops-ingest-and-ops.md](../runbook/0001-ops-ingest-and-ops.md)。

**双公网 IP 互检逻辑**：两节点对等探测彼此公网 IP，面板按"探测视角"并列展示；失联时一眼定位"对端挂了 vs 我方出口挂了"。兜底只做监控与告警，**不做自动 DNS 切换**（避免复杂性，二期再议）。

**tailscale 侧**：headscale 支持多 DERP region；cloud-2 可作额外 exit node/中继；面板 relay 字段天然支持多 DERP 展示。

### 8. 风险清单（v1.1，按严重度分级）

#### 🔴 高

| # | 风险 | 缓解（v1.1） |
|---|---|---|
| E1 | **证书签发被腾讯云 webblock 拦截**（HTTP-01 假设未验证） | **预检 8a + 双通道签发**（certbot HTTP-01 / acme.sh dns_ali 阿里云 AK DNS-01，NS 实测阿里云 hichina）+ 续期与签发一致 + 上线前闭环 ✓ |
| E2 | **8899 公网暴露 + 首页无鉴权**（既有，并列共存不修复） | **排期 M5 前置任务（需用户审批）**：改绑 127.0.0.1 + nginx Basic Auth + token 改 header；本期确认安全组限制并告知用户 |

#### 🟠 中

| # | 风险 | 缓解（v1.1） |
|---|---|---|
| E3 | tailscale ping 超时误报告警疲劳 | **超时语义明确**：在线+超时=warn（连续 3 轮防抖），离线=展示不告警；复用 8899 告警冷却模式（30min 去重） |
| E4 | ping/子进程泄漏 | `asyncio.wait_for` 超时后 **`proc.kill()` + await**；多节点 ping 用 **`asyncio.Semaphore(2)` 硬限并发**（v1.1 兜底） |
| E5 | `/api/proxy/all` 端点存疑 | 按 t1 实测 **per-type 端点**实现；先探测 `/api/proxy/all` 存在性二选一；dashboard 不可用降级到 8899 agent 数据 ✓ |
| E6 | 敏感信息落盘与脱敏 | frps 密码/8899 token **env 注入 + 文件 600 + 不入 git**；**统一 `sanitize()` 脱敏层**过滤公钥/密钥指纹（v1.1 落实） |
| E7 | root 运行放大爆破面 | **monitor 用户 + sudoers 白名单（推荐）**；root 为开发期临时妥协，M5 收敛 ✓ |
| E8 | 手动 ping 端点滥用 | `/api/devices/{id}/ping` 限流 5s/设备 + nginx Basic Auth 兜底 ✓ |
| E9 | 采集器阻塞拖慢 API（单 worker） | collector 强制 timeout；psutil 磁盘等同步调用 to_thread；独立 try/except（强制规范）✓ |
| E10 | `/api/ingest` 实际不可达 | ✅ 已闭环：nginx `location = /api/ingest` 豁免 Basic Auth + 应用层 Bearer token 强制校验；`MONITOR_INGEST_ENABLED=0` 时返回 404 |
| E11 | Basic Auth 未默认开启 | v1.1 改为**默认开启、可关** ✓ |

#### 🟡 低

| # | 风险 | 缓解 |
|---|---|---|
| E12 | SQLite 细节缺失 | `busy_timeout=5000` + `synchronous=NORMAL` + WAL ✓ |
| E13 | 调度器 drift/overrun | overrun 跳过不追跑 + jitter ±10% + 单调时钟 ✓ |
| E14 | 多 worker 隐患 | 单 worker 论证成立；**演进红线**：未来加 worker 必须外部化调度（单例锁/独立 scheduler），防二期改坏 |
| E15 | systemd 重启风暴 | `StartLimitIntervalSec=300` / `StartLimitBurst=5` ✓ |
| E16 | 证书扫描容错 | certs.py 对无效/不可读目录记日志跳过，不崩整轮 ✓ |
| E17 | frps 流量计数重启归零 | samples 存原始值 + aggregator 检测重置标记；前端骤降虚线提示；后端 delta 二期 |
| E18 | 8899 /api/history 14 天上限 | frp 链路质量长周期趋势**由新面板自采**（F1 上线即自采入 samples）✓ |

## 备选与取舍

### 2. 技术选型

#### 2.1 后端：Python FastAPI 单服务 + uvicorn 单 worker ✅

- 与 8899 同栈（FastAPI + uvicorn + SQLite + asyncio），运维心智统一。
- **单 worker 论证**：采集为 I/O 密集，asyncio 单进程足够；多 worker 会导致采集重复执行 + SQLite 写竞争 + 内存快照不一致。
- **单 worker 下的强制规范（评审 B 补充）**：
  - 所有 collector **必须 async**，且每步操作强制 timeout（`asyncio.wait_for`，默认 10s/步，可配）。
  - 同步阻塞调用（psutil 磁盘扫描等 >50ms 的）走 `asyncio.to_thread`，防拖慢全部 API 请求。

#### 2.2 调度：自研轻量 asyncio 调度器 ✅（vs APScheduler）

| 方案 | 结论 |
|---|---|
| asyncio 后台任务 + 最小调度器（~50 行：最小堆按 next_run 排序，`asyncio.sleep(next_deadline)` 驱动） | ✅ 采纳：全部"间隔执行"语义，零额外依赖，与 8899 风格一致 |
| APScheduler | ✗ 杀鸡用牛刀 |

**调度器健壮性（评审 E13）**：
- **overrun 跳过不追跑**：本轮未完成则跳过下一轮（记录 skipped 计数），不堆积。
- **jitter 防齐射**：每轮间隔加 ±10% 随机抖动，避免多采集器同拍齐射。
- **单调时钟**：调度用 `time.monotonic()`，不受系统时间跳变影响。
- 每个 collector 独立 try/except（强制规范），单个失败不影响其他。

#### 2.3 前端：TypeScript + esbuild 轻量构建 + ASCII 图形渲染层（v1.2 修订）✅

> **v1.2 修订说明**：v1.1 原选「单 HTML + 原生 JS（免构建链）」，在扩展为多视图应用（总览/设备/隧道/链路/探测/证书/告警/设置 8 视图 + 持续扩展能力）后不成立——无类型安全、无模块边界、无构建期语法/契约检查；`{ok,data,ts}` API 契约与视图注册表恰恰是 TS 收益最大的结构。改用 **TypeScript + esbuild**：成本仅一次 `npm run build`（约 1s），部署模型不变（产物为静态文件，FastAPI/nginx 挂载方式不变）。

- **构建链**：`esbuild web/src/main.ts --bundle --outfile=web/dist/app.js --minify` 产出单文件；`tsc --noEmit` 严格模式类型检查为质量门禁；`npm run watch` 开发热更。产物 `web/dist/` 入 git，cloud 部署免构建（deploy.sh rsync 直传）。
- **类型契约**：`web/src/types.ts` 定义与后端一致的 API 接口（OverviewResponse / DevicesResponse / FrpResponse / HistoryResponse / HealthzResponse…），与后端 `{ok, data, ts}` 信封一一对齐；接口漂移在编译期暴露而非运行时 404/undefined。
- **视图注册表**：`views: Record<ViewId, () => string>` + hash 路由（`#/overview`…`#/settings`）。**加能力 = 注册一个视图**（ViewId 为字面量联合类型，漏注册在编译期报错）；未注册 hash 落入 placeholder 视图。
- **图形渲染层**：设计定稿为终端 DNA（A1 精工终端）——ASCII 块字符 sparkline（8 级 ▁▂▃▄▅▆▇█）、水平条、多行字符画趋势图，实现为**纯函数模块** `ascii.ts`（无 DOM 依赖、可单测、深色主题零成本）。Chart.js vendored 保留为备用（深度趋势分析场景），LICENSE 已 commit。
- **实时刷新**：轮询 5–10s（匹配 30s 采集节奏，免 nginx 长连接配置）；SSE 列为可选增强，MVP 不做。
- **样式**：原生 CSS + 自定义属性 token（炭蓝黑/磷光青/琥珀/星芒蓝紫，全等宽字体栈），支持 `prefers-reduced-motion` 与移动端折叠。

#### 2.3.1 前端实现方式（视图/状态/渲染，v1.2 补充）

| 关注点 | 实现 |
|---|---|
| 路由 | hash 路由：`location.hash` → ViewId；切换仅重渲染 `#view` 容器，无整页刷新；`hashchange` 监听 |
| 数据流 | 轮询器（overview 5s / devices+frp+alerts 10s / certs+probes+healthz 30s）→ `state.ts` 缓存（`S.overview/devices/frp/…`）→ 触发当前视图重渲染；切换视图时立即拉取一次 |
| 渲染 | 视图函数返回 HTML 字符串，所有动态文本经 `esc()` 转义；DOM 事件在渲染后按视图绑定（`bindPing` / `bindAlertFilter` / `bindLinks`），重复渲染前先清理旧监听（事件委托优先） |
| 图形 | `ascii.ts` 纯函数：`sparkline(values)` 8 级块单行；`hbar(filled,total)` 水平条；`chart(pts,opts)` 多行字符画（Y 轴 3 档刻度 + 时间轴），数据来自 `/api/history` 降采样 |
| 空状态 | 数据未到时表格显示「等待采集…」、KPI 显示 —；API 失败静默降级（保留旧数据） |
| 部署衔接 | FastAPI `StaticFiles(directory=web, html=True)` 不变；`web/dist/` 随 rsync 上传；前端代码变更仅需重新 build + rsync（deploy.sh 已含 web/ 目录） |

#### 2.4 数据存储：SQLite（WAL）✅

- 与 8899 同栈；数据量小（30s × ~20 指标 ≈ 5.8 万行/天，30 天 ≈ 170 万行带索引无压力）。
- **连接 PRAGMA（评审 E12 补充）**：`journal_mode=WAL` + `synchronous=NORMAL` + `busy_timeout=5000`。
- **保留窗口与清理**：samples 30 天（可配）；每小时 `DELETE ... WHERE ts < cutoff` + `wal_checkpoint(TRUNCATE)`（低频低竞争）；alerts 90 天。
- 写入批量：每轮采集结果合并为一次事务。

#### 2.5 部署：nginx 反代 + **双通道证书签发** + systemd ✅（v1.1 核心修订）

**证书签发策略（🔴 评审 C1 阻塞项，v1.1 修订）**：

> 背景：腾讯云对**未 ICP 备案域名**的 80 端口投放 webblock 拦截页，ACME HTTP-01 挑战会被劫持 → 签发失败。headscale 部署时曾实测被拦，被迫改 DNS-01。monitor.dc-sy.cn 为新子域，**极可能同样被拦**——HTTP-01 假设不能默认成立。

- **双通道签发**：`setup_nginx_cert.sh --issuance http|dns`。
  - **HTTP 通道**：`certbot --nginx -d monitor.dc-sy.cn`（HTTP-01）。适用于已备案/未被 webblock 的场景，零额外凭据。
  - **DNS 通道**（推荐兜底）：**acme.sh `dns_ali` 插件 + 阿里云 RAM AccessKey**。理由：**dc-sy.cn NS 实测在阿里云 hichina**，DNS-01 需在阿里云 DNS 区域加 TXT 记录，阿里云 API 是唯一匹配通道；且 headscale 已有"阿里云 AK 走 DNS-01"的现成经验可复用。需用户提供阿里云 RAM 子账号 AK（**仅授权 DNS 解析记录读写**，如 `AliyunDNSFullAccess` 或更小自定义策略），配 `Ali_Key`/`Ali_Secret` 环境变量。备选 certbot-dns-aliyun（同凭据，二选一；推荐 acme.sh：无需 pip 插件、续期 cron 一条命令）。
  - ~~DNS-01 走 DNSPod dns_tencent/dns_dp~~：**不适用**——域名 NS 不在腾讯云/DNSPod，除非将子域 NS 单独委托（复杂度高，不推荐）。
- **预检 8a（部署步骤 8 之前强制）**：外部网络（无代理视角）执行 `curl -sI --max-time 10 http://monitor.dc-sy.cn/.well-known/acme-challenge/probe`：
  - 返回 404/200（nginx 正常响应）→ HTTP-01 可通行，走 http 通道；
  - 返回 302/30x 到 `webblock.tencentyun.com` / qcloud 拦截页 → 被拦截，走 dns 通道；
  - 同时**向用户确认 dc-sy.cn 是否已 ICP 备案**（已备案则 HTTP-01 基本可通行）。
- **续期 hook 与签发方式一致**（评审 C1 要求）：
  - http 通道：certbot 自带 systemd timer 自动续期（已有）。
  - dns 通道：acme.sh `--cron` 自动续期天然复用同一 Ali_Key/Ali_Secret；凭据文件权限 600 且不入 git。
- **Basic Auth 默认开启（评审 C2，v1.1）**：nginx 层 Basic Auth 从"可选"改为**默认开、可关**（个人面板防扫描，成本一行 htpasswd）。

### 4. 与现有 8899 frp 面板整合策略

**结论（维持 v1.0）：推荐「并列共存 + 只读消费」，可选「新面板反代旧面板入口」。**

| 方案 | 成本/风险 | 结论 |
|---|---|---|
| A. 迁移合并 | 高：agent 上报协议是在跑客户端契约，迁移须改所有客户端端点；电源控制不在新面板范围 | ✗ |
| **B. 并列共存 + 只读消费** | 零迁移；职责清晰（8899=设备 agent 链路+电源控制，新面板=基础设施+链路统一视图）；**双源冗余**（frps dashboard 权威隧道数据 + 8899 agent 链路质量，任一挂掉仍有另一半） | ✅ |
| C. 新面板反代旧面板 | 一个 nginx location（`monitor.dc-sy.cn/legacy/` → 8899） | 可选（二期） |

**v1.1 补充（评审 C3/E2）**：
- 消费 8899 `/api/status` 需其 **API_TOKEN 存入新面板 config**（env 注入 + 600 权限，见 §6 与 §8 E6）。
- **8899 既有公网暴露风险不在本方案内修复**：`0.0.0.0:8899` 公网可直连 + `GET /` 无鉴权（设备名/状态暴露面）。**排期 M5 前置任务（需用户审批）**：改绑 127.0.0.1 + nginx Basic Auth + token 改 header（与采集端契约无影响，风险低）；本期至少确认安全组对 8899 有访问限制并告知用户。

## 验证

### 附：评审修改点 → 落实位置对照表

| 评审项 | 严重度 | 落实位置 |
|---|---|---|
| C1 证书双通道 + 预检 8a + 续期一致 | 🔴 阻塞 | §2.5、§6 步骤 8/9/10、§8 E1、§9 M4 |
| F2 frps per-type 端点 | 🟠 | §1.1 F1、§3.2 frp.py、§8 E5 |
| F3 8899 latency/packet_loss 并入 samples | 🟠 | §1.1 F1、§3.4 /api/frp、§3.5 samples |
| F4 脱敏层 + env 注入 + 600 | 🟠 | §3.2 base.py/config、§6 步骤 2、§8 E6 |
| F5 ping 超时语义 + kill + Semaphore + 手动限流 | 🟠 | §3.3 aggregator、§3.4 /api/devices ping、§8 E3/E4/E8 |
| F6 monitor 用户 + sudoers 白名单 + ICMP 依赖 | 🟠 | §6 步骤 6、§3.2 deploy/sudoers、§8 E7 |
| F7 SQLite PRAGMA + 调度器 overrun/jitter | 🟠 | §2.4、§2.2、§8 E12/E13 |
| D1 安全组确认 | 运维 | §5、§6 步骤 0、checklist |
| D3 nginx/letsencrypt 快照 | 运维 | §6 步骤 4 |
| D4 日志轮转 | 运维 | §6 运维常态化 |
| D5 每日 db 备份 | 运维 | §6 运维常态化 |
| E10 ingest 可达性二期方案 | 🟠 | §7、§3.4 |
| E2 8899 加固排期 | 🔴(既有) | §4、§8 E2、§9 M5 |
| A 遗漏 1 device_map / 遗漏 2 metric 枚举 | 非阻塞 | §1.4、§3.2 constants.py |
| B 补充 timeout/to_thread/Chart.js LICENSE | 通过+补充 | §2.1、§2.3 |
| C2 Basic Auth 默认开 | 建议 | §2.5、§6 步骤 7 |

---

*本方案 v1.1 基于 2026-08-15 实测环境事实（含 NS=阿里云 hichina、letsencrypt 目录 700、tailscaled.sock 666、headscale 专用用户）与 t1 调研报告（frps per-type 端点、8899 latency/packet_loss 字段）撰写；数据源字段细节以 t1 报告为准，M2 阶段校准。*

- t3 评审与 v1.1 复审记录：[review-and-recheck-report.md](../../develop/review-and-recheck-report.md)
- 现行接口契约与回归验证命令：[0001-api-backend-contract.md](../spec/0001-api-backend-contract.md)
- 现行运维与备份恢复演练：[0001-ops-ingest-and-ops.md](../runbook/0001-ops-ingest-and-ops.md)

## 待确认

- **新版重设计替代范围**：结合 [arch-requirements-review-2026-10-20.md](../../develop/arch-requirements-review-2026-10-20.md) 与 Issue #16 止血收敛，后续新版设计需重新拍板数据模型统一、节点注册/多节点隔离与主动扫描存废边界；新设计定稿后本文将按冻结纪律标为 `superseded` 并双向互链。
- **原文遗留待确认项**：`dc-sy.cn` ICP 备案状态确认、既有 8899 面板加固排期（见「异常与兼容」E2 与「备选与取舍」§4）及现网实际续期通道核实（见 [0002-ops-terraform-reuse.md](../research/0002-ops-terraform-reuse.md) §9）。

---

*本方案 v1.1 基于 2026-08-15 实测环境事实（含 NS=阿里云 hichina、letsencrypt 目录 700、tailscaled.sock 666、headscale 专用用户）与 t1 调研报告（frps per-type 端点、8899 latency/packet_loss 字段）撰写；数据源字段细节以 t1 报告为准，M2 阶段校准。*
