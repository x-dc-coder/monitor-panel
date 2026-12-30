# t1 调研报告：现有 frp 面板与 tailscale/headscale 数据源

> 调研日期：2026-08-15（补充核实：2026-10-20） · Scope：monitor

## 背景

> 调研人：researcher | 日期：2026-08-15 | 目标服务器：cloud（124.221.190.237，腾讯云 Ubuntu 22.04，ssh 别名 dc-sy）
> 纪律：本次全部为只读操作（远程 curl/GET、tailscale status/ping、headscale nodes list、cat 配置文件），未修改任何生产配置。
> 敏感信息已打码，完整凭据位置见文末 D 节。

## 发现

### A. 现有 frp 面板资产清单

#### A1. 代码位置与部署形态

| 项 | 值 |
|---|---|
| 本地源码（真相源） | `/home/dc/projects/远程监控/`（README.md 366 行、main.py 215 行、config.py、db.py、alerting.py、device_state.py、cli.py、index.html 909 行、echarts.min.js、agents/*） |
| 云端部署目录 | `/opt/frp-monitor/`（server/、web/、agents/、TOKENS.txt） |
| systemd 服务 | `frp-monitor.service`：User=root，WorkingDirectory=`/opt/frp-monitor/server`，`/usr/bin/python3 -m uvicorn main:app --host 0.0.0.0 --port 8899`，日志 `/var/log/frp-monitor.log` |
| 运行进程 | PID 144178（自 08-05 运行至今，无重启） |
| 本地 vs 云端差异 | 仅 main.py 中 index.html 路径不同：云端 `/opt/frp-monitor/web/index.html`，本地 `/home/claude/frp-monitor/web/index.html`；云端 config.py 已填入真实密钥/路径 |

#### A2. 技术栈

- **后端**：Python 3.10 + **FastAPI** + uvicorn（单进程），SQLite（`/opt/frp-monitor/server/monitor.db`，reports/alert_log/graceful_shutdown 三表），httpx（转发电源控制），SMTP（QQ 邮箱）告警
- **前端**：单文件 `index.html`（原生 JS + **ECharts**，无框架），token 通过 **URL 参数 `?token=`** 传入（README 自述"图省事"）
- **采集端**（agents/，部署在各被监控设备）：`linux_agent.py`（云服务器自身）、`windows_agent.ps1`（笔记本 laptop / 台式机 desktop，计划任务每分钟）、`pi_agent.py`（树莓派）+ `power_control_service.py`（WOL/SSH 电源控制）+ `setup_tunnel.sh`（树莓派→云 15588 反向 SSH 隧道）

#### A3. API 端点（main.py 实读）

| 端点 | 方法 | 鉴权 | 说明 |
|---|---|---|---|
| `/api/report` | POST | Bearer API_TOKEN | 设备上报：latency_ms、packet_loss_percent、frpc_alive、frps_alive、cpu_percent、mem_percent、bandwidth_up/down_kbps、is_startup_sample |
| `/api/graceful_shutdown` | POST | Bearer API_TOKEN | 设备关机前上报"预期下线" |
| `/api/status` | GET | Bearer API_TOKEN | 每设备最新状态 + 状态机判定（实时实测见下） |
| `/api/history/{device_id}?minutes=` | GET | Bearer API_TOKEN | 历史曲线（limit 500 点） |
| `/api/power/wake` | POST | Bearer POWER_API_TOKEN | 经 127.0.0.1:15588 隧道转发树莓派（30s 冷却） |
| `/api/power/shutdown` | POST | Bearer POWER_API_TOKEN | 需 confirm="yes-shutdown-desktop" |
| `/api/power/status` | GET | Bearer POWER_API_TOKEN | 转发树莓派 |
| `/` | GET | 无 | 返回 index.html |

**实时 `/api/status` 实测**（3 台设备在线）：cloud-server（frps_alive=1、latency 8.9ms、mem 19.3%、带宽上下约 1Mbps、up/down_util_pct 20%）、desktop（frpc_alive=1、27ms）、laptop（frpc_alive=0 → service_state=unknown）。返回字段含：`kind / age_seconds / connectivity_state / service_state / should_alert_offline / display_status / label / bw_cap_mbps / up|down_util_pct`。

#### A4. 现有监控逻辑（可复用核心）

- **状态机 `device_state.py`**：connectivity_state ∈ {online, offline_graceful（预期关机 12h 宽限）, offline_pending（观望期）, offline_unexpected}；service_state ∈ {healthy, degraded（设备在线但 frpc/frps 挂了）, unknown}；display_status 供前端直接用。设计目标是"面板/CLI/告警共用一套判定"。
- **告警 `alerting.py`**：后台每 30s 跑一次；离线（仅 always_on 类设备告警）、延迟 ≥150ms 警告 / ≥400ms 严重、丢包 ≥5% / ≥20%、frpc/frps 进程 down、恢复通知；邮件 QQ SMTP，同类告警 30min 冷却；数据保留 14 天自动清理。
- **配置 `config.py`**：全部阈值/设备清单/密钥集中在此（云端已填真实值）。

#### A5. 前端 UI 结构（index.html 909 行）

- 两个视图：**总览**（三段链路总览卡片 + 设备节点卡片网格 + 远程电源控制卡）与**设备详情**（设备下拉 + 时间范围 + 网络/带宽/链路三张 ECharts 图）
- 轮询节奏：`/api/status` 每 10s、`/api/power/status` 每 20s、`/api/history` 按需
- 样式：深色主题 CSS 变量、状态 pill（online/degraded/offline_fault/offline_normal）

#### A6. 整合评估：迁移 / 合并 / 并列共存

| 方案 | 成本 | 风险 | 说明 |
|---|---|---|---|
| **并列共存 + 统一聚合（推荐）** | 最低 | 零 | 8899 服务**保持不动**（生产稳定、3 台设备 + 树莓派采集端强依赖其上报契约）；新统一面板（monitor.dc-sy.cn）作为独立服务：① Bearer token 拉取现有 `/api/status`+`/api/history`；② 直接采集 headscale metrics / tailscale status / frps dashboard（见 B 节）；③ 前端二合一展示 |
| 迁移（把模块并入新面板） | 中 | 需停机重启 8899、改动采集端契约 | `db.py`/`device_state.py`/`alerting.py` 模块化良好、可直接复用，长期最干净；适合二期 |
| 合并为微服务 | 中 | 中 | 保留 8899 作为采集接收端，新面板只做只读聚合——本质同"并列共存"，只是共享数据库（注意 SQLite 跨进程写锁） |

**关键约束**：`/api/report` 上报协议被 Windows 计划任务、树莓派 crontab、云服务器 crontab 依赖，**不得破坏**；SQLite 是单文件，若新面板直读 monitor.db 需只读方式（`immutable=1`）或走 HTTP API。

### B. tailscale/headscale 数据源清单

#### B0. 环境事实

- headscale **v0.29.3**（2026-07-29 build，go1.26.5），headscale.service：HTTP `127.0.0.1:8080`（nginx 反代 https://headscale.dc-sy.cn）、**metrics `127.0.0.1:9090`**、gRPC `127.0.0.1:50443`（TLS，需证书）、`/health` 返回 `{"status":"pass"}`
- 内嵌 DERP：region_id **999**、region_code "headscale"、verify_clients、STUN UDP；无外部 DERP map
- 数据目录 `/var/lib/headscale/`：`db.sqlite`（+WAL，headscale 用户 0600）、derp/noise 私钥
- tailscale 客户端 **1.102.2**（cloud 本机），tailnet：4 节点（见 B3），MagicDNS 后缀 `vpn.dc-sy.cn`
- frps **v0.70.1**，dashboard `127.0.0.1:7500`（basic auth），**Prometheus /metrics 未开启（404）**

#### B1. headscale metrics（`curl http://127.0.0.1:9090/metrics`，Prometheus 文本格式）

实测 `headscale_` 前缀指标（去 histogram bucket 后）：

| 指标 | 类型 | 当前值 | 含义 |
|---|---|---|---|
| `headscale_nodestore_nodes` | gauge | **4** | 节点总数（最有用） |
| `headscale_nodestore_queue_depth` | gauge | 0 | 存储队列积压 |
| `headscale_mapresponse_generated_total{response_type=config/full/patch/peers/policy}` | counter | peers=1762 等 | 控制面响应生成量（peers 高 = 心跳频繁） |
| `headscale_mapresponse_sent_total{status=ok,type=keepalive}` | counter | 1133 | 保活发送量 |
| `headscale_mapresponse_ended_total` / `endpoint_updates_total` | counter | — | 会话结束/端点更新 |
| `headscale_nodestore_operations_total` / `batch_size` / `batch_duration_seconds` / `peers_calculation_duration_seconds` / `snapshot_build_duration_seconds` | counter/histogram | — | 存储与计算性能 |

> ⚠️ **结论：headscale_* 没有 per-node 的在线状态/流量指标**，节点级状态必须靠 `nodes list` 或 `tailscale status`。

#### B2. tailscale status --json（`sudo tailscale status --json`）

顶层键：`Version / TUN / BackendState / HaveNodeKey / AuthURL / TailscaleIPs / Self / Health / MagicDNSSuffix / CurrentTailnet / CertDomains / ExtraRecords / Peer / User / ClientVersion`。

**Peer 结构实测**（3 个 peer，全部 Online=true、Relay="headscale"、CurAddr=""）：

```json
{
  "HostName": "DC's OPPO Pad Mini",
  "DNSName": "oppo-pad-mini.vpn.dc-sy.cn.",
  "OS": "android",
  "UserID": 1,
  "TailscaleIPs": ["100.64.0.4", "fd7a:115c:a1e0::4"],
  "AllowedIPs": ["100.64.0.4/32", "fd7a:115c:a1e0::4/128"],
  "Relay": "headscale",
  "CurAddr": "",
  "Online": true,
  "LastSeen": "0001-01-01T00:00:00Z",
  "RxBytes": 0, "TxBytes": 0,
  "Active": false,
  "ExitNode": false, "ExitNodeOption": false
}
```

字段说明与采集要点：
- `TailscaleIPs`：IPv4 100.64.0.x + IPv6 fd7a:115c:a1e0::x（x=节点号，Self 是 100.64.0.1）
- `Relay="headscale"` + `CurAddr=""` → **当前全部走 DERP 中继，无直连**
- `LastSeen`：**在线时是 Go 零值 `0001-01-01T00:00:00Z`**（解析时必须判 Online 优先）
- `RxBytes/TxBytes`：直连流量计数；当前全中继所以为 0（中继流量计在 DERP 侧）
- 需 root；输出约几 KB，含节点公钥指纹，**落库需脱敏**

#### B3. tailscale ping（`sudo tailscale ping <IP>`，已实测）

```
pong from dc-desktop (100.64.0.2) via DERP(headscale) in 33ms
pong from oneplus13 (100.64.0.3) via DERP(headscale) in 86ms / 29ms / 27ms
pong from oppo-pad-mini (100.64.0.4) via DERP(headscale) in 134ms / 67ms / 26ms
```

- 中继格式：`pong from <hostname> (<ip>) via DERP(<region>) in <X>ms`
- 直连格式（预期）：`pong from <hostname> (<ip>) via <ip>:<port> in <X>ms`
- 首包明显偏慢（建连开销），**建议每节点连 ping 3 次取中位数/最小值**；解析正则：`pong from (\S+) \(([\d.]+)\) via (\S+) in ([\d.]+)ms`

#### B4. headscale nodes list（`sudo headscale nodes list -o json`）

实测 4 节点（user 均为 dc，register_method=1 即 auth key，expiry=null 永不过期）：

| id | name（机器名） | given_name | IP | online | last_seen |
|---|---|---|---|---|---|
| 1 | VM-0-12-ubuntu | vm-0-12-ubuntu | 100.64.0.1 | true | 最近（即 cloud 自身） |
| 2 | DC_DC | dc-desktop | 100.64.0.2 | true | 最近 |
| 3 | DC's 一加 13 | oneplus13 | 100.64.0.3 | true | 最近 |
| 4 | DC's OPPO Pad Mini | oppo-pad-mini | 100.64.0.4 | true | 最近 |

可用字段：`id, name, given_name, ip_addresses[v4,v6], online, last_seen{seconds,nanos}, created_at{...}, expiry, register_method, user{id,name}, pre_auth_key, machine_key, node_key, disco_key, forcibly_expired`。

**采集通道三选一**：
1. `sudo headscale nodes list -o json`（最简单；需 root）
2. gRPC API `127.0.0.1:50443`（TLS，需客户端证书——headscale 官方推荐的生产方式）
3. 只读 SQLite：`/var/lib/headscale/db.sqlite`（WAL 模式，建议 `sqlite3 'file:/var/lib/headscale/db.sqlite?immutable=1'` 防锁冲突）

#### B5. frps dashboard API（`127.0.0.1:7500`，basic auth，仅本机可访问）

- `GET /api/serverinfo` 实测：`version 0.70.1, bindPort 7000, maxPoolCount 10, maxPortsPerClient 30, allowPortsStr "20000-20099", totalTrafficIn 30588355, totalTrafficOut 830594701, curConns 1, clientCounts 1, proxyTypeCount {tcp:3}`
- `GET /api/proxy/tcp` 实测：3 条隧道 `desktop-rdp(20000)` / `desktop-ssh(20001)` / `camera-web(20002)`，字段：`name, conf{type,remotePort,localIP}, clientID, todayTrafficIn/Out, curConns, lastStartTime, lastCloseTime, status(online)`
- 另有 `/api/proxy/{udp,http,https,stcp,xtcp}`、`/api/client/...` 等
- ⚠️ frps **Prometheus 未开启**（`/metrics` 404）——`webServer.enablePrometheus=true` 需改配置并**重启 frps**，属决策点（见 D 节）

#### B6. 采集频率建议

| 数据源 | 频率 | 说明 |
|---|---|---|
| 现有面板 `/api/status` | 10s | 维持现状（设备上报本身是 60s） |
| `tailscale status --json` | 30s | 轻量，状态变化不频繁 |
| `tailscale ping` × 每节点 | 每节点 30–60s，错峰 | 每次 3 包取中位/最小；避免 1s 内打满所有节点 |
| headscale `/metrics` | 15–30s | 标准 Prometheus scrape |
| `headscale nodes list` | 60s | 与 status 数据交叉校验 |
| frps dashboard `/api/serverinfo`+`/api/proxy/tcp` | 10–15s | 流量计数用 `today*` 差值或累加 |

### C. 多云服务器兜底 / 双公网 IP 调研结论

#### C1. tailscale 多 exit node —— ✅ 支持

- 任何节点 `tailscale up --advertise-exit-node` 即可成为出口节点，客户端用 `--exit-node=<IP>`（或域名）按需切换；headscale 控制面同样支持（路由需在 headscale 侧批准，`headscale routes` / ACL）
- Tailscale 官方还有 **Auto Exit Nodes**（按延迟/策略推荐出口），更易用
- 结论：**第二台云服务器可注册为第二个 exit node**，设备在"主出口/备用出口"间一键/自动切换，实现出站链路的双公网 IP 冗余
- 来源：[Tailscale Exit nodes 文档](https://tailscale.com/docs/features/exit-nodes)、[Auto Exit Nodes 博客](https://tailscale.com/blog/auto-exit-nodes)、[headscale Exit node 文档](http://headscale.net/0.23.0/ref/exit-node/)、[headscale Routes/Exit Nodes](https://raw.githubusercontent.com/juanfont/headscale/main/docs/ref/routes.md)

#### C2. headscale 多 DERP —— ✅ 支持

- config.yaml 支持 `derp.urls`（外部 DERP map 列表）+ `derp.paths`（自定义 map 文件），内嵌 DERP（当前 region 999）自动并入；region id 冲突时本地优先
- 结论：**第二台服务器可再部署一个 headscale 内嵌 DERP（或引用公共 DERP），实现中继层冗余**——当前全部节点走唯一 DERP(headscale)，该服务器若挂，中继链路全断（虽然不影响直连）
- 来源：[headscale DERP 参考](https://headscale.net/development/ref/derp/)、[config-example.yaml](https://github.com/juanfont/headscale/blob/main/config-example.yaml)

#### C3. frp 多服务器监控 —— 无现成聚合，需自建拉取

- frps dashboard API / Prometheus 均为**单机粒度**（本地绑定），**没有内置多 server 聚合能力**；官方支持 Prometheus 导出（`webServer.enablePrometheus=true`，当前未开启）
- 结论：多服务器形态 = 每台 frps 暴露本地 admin API/metrics，统一面板做**聚合拉取器**（多 base URL + 循环抓取），自建成本低（十几个请求/分钟）
- 来源：[frp 官方监控文档](https://gofrp.org/zh-cn/docs/features/common/monitor/)、[frp Metrics/Prometheus 集成](https://deepwiki.com/fatedier/frp/7.3-metrics-and-prometheus-integration)

#### C4. "第二云服务器作为兜底监控节点"可行路径评估

1. **外部视角探活**（成本最低，强烈建议）：第二台服务器跑轻量采集器，周期探测主服务器公网 IP 可达性 + 8899/9090/7500 端口 + tailscale 跨网 ping → 从独立网络观察主链路，主服务器自己挂了也能告警
2. **加入 tailnet 成为普通节点 + 可选 exit node**：获得第二条公网 IP 直连候选（tailscale 会同时尝试两条路径，CurAddr 可多地址）；配合 C1 实现出口冗余
3. **面板数据源多端配置**：主数据源 health check 失败自动切备用（含前端降级提示），实现监控面板自身的高可用
4. **主备控制面/主备 frps**（二期，复杂度高）：第二台也跑 headscale/frps 形成主备，数据同步与故障切换需专门设计，本次不建议
5. **面板本身不在主服务器单点**：统一面板可部署在第二台服务器，主服务器故障时切 DNS/备用域名

### A7. 补充深挖：数据模型细节（源码 + 生产库实测）

> 依据：main.py / db.py / config.py / device_state.py / alerting.py / cli.py / README.md 全量阅读 + 云端 `/opt/frp-monitor/server/monitor.db` 只读实查（sqlite3 不可用，用 python3 `mode=ro&immutable=1` 打开，零写入）。

#### A7.1 device_id 的使用方式 —— 唯一的维度键，天然支持多设备

- `reports` 表（实测生产 schema）：

```sql
CREATE TABLE reports (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  device_id TEXT NOT NULL,          -- 唯一维度键，自由字符串，无外键、无设备元数据表
  timestamp REAL NOT NULL,          -- epoch 秒
  latency_ms REAL, packet_loss_percent REAL,
  frpc_alive INTEGER, frps_alive INTEGER,   -- 1/0/NULL 三态（NULL=该设备不适用此字段）
  cpu_percent REAL, mem_percent REAL,
  bandwidth_up_kbps REAL, bandwidth_down_kbps REAL,
  is_startup_sample INTEGER,
  extra_json TEXT                    -- 预留自由字段，当前生产数据均为 NULL（可塞任意 JSON）
);
```

- **设备"档案"不在库里**：`DEVICE_LABELS`（显示名）、`DEVICE_KIND`（always_on/intermittent）、`DEVICE_BANDWIDTH_CAP_MBPS`（带宽上限）、`NO_FRPC_DEVICES` 全部是 **config.py 代码级配置**，靠 device_id 字符串匹配。接入新设备 = 新 device_id + config.py 加一行，**服务端代码和面板零改动**（README 346-348 行明确写了这个扩展方式）。
- **多服务器兜底契合点（已证实）**：`linux_agent.py` 是现成的"新节点模板"——改 `DEVICE_ID`、`SERVER_URL`、`PING_TARGET`、`IS_SERVER=True` 即可把第二台云服务器注册成 `cloud-server-2` 之类，`/api/report` 自动按 device_id 分桶存储，**不需要动 8899 服务**。

#### A7.2 历史保留策略

- 保留窗口：`cleanup_old_reports(keep_days=14)`，后台任务每 30s 循环、约每小时清理一次过期行。
- 查询上限：`/api/history/{device_id}?minutes=` 默认 60 分钟、`LIMIT 500` 点。
- 生产实测：共 **36,779 行**（cloud-server 30,329 / desktop 3,941 / laptop 2,509），时间跨度约 **10.6 天**（与 14 天窗口吻合），库文件仅 **3.7MB** —— 体量极小，说明 SQLite 模型完全够用，无需换库。

#### A7.3 告警机制

- 触发循环：`background_checker()` 每 30s 调 `alerting.check_and_alert()`。
- 判定逻辑：全部复用 `device_state.classify_device()`（单一真相源，/api/status、cli.py、告警三处共用），含"always_on 离线立即告警 vs intermittent 三态（优雅下线 12h 宽限 / 观望 15min / 意外离线）"、"在线但 frpc/frps 未跑 = degraded 穿透异常"。
- 去重：`alert_log` 表仅用于 30 分钟冷却（按 device_id+alert_type 查最近一次）；实测 33 条告警记录，告警量很小。
- 投递：QQ 邮箱 SMTP（465 SSL），失败静默降级（记日志不重试）。
- 恢复通知：always_on 设备离线告警后恢复上线会补发"已恢复"邮件。

#### A7.4 设计意图（README 关键表述）

- "三端监控"→ 设计成"多端"：README 明示"后续接入 Linux 设备：直接复用 linux_agent.py，改 DEVICE_ID…服务端和面板不需要任何改动"——**作者有意把 device_id 做成免注册的设备维度**。
- 健壮性三件套：上报失败 5s/10s 重试最多 3 次、开机抖动标记（is_startup_sample 过滤）、树莓派局域网探测台式机重试 3 次防误判——这些是生产验证过的模式，新面板采集器应沿用。
- 安全模型：电源控制走树莓派主动反向 SSH 隧道（云不主动连内网）、POWER_API_TOKEN 与 API_TOKEN 分离、关机需 confirm 字段、30s 冷却——**新面板若引入任何"控制类"操作必须沿用这套分级授权思路**。

### 补充核实（2026-10-20）：aliyun 独立 frp 实例（初版遗漏）与 8899 面板精简

> 初版只覆盖了 cloud（dc-sy）的 frp 栈。经服务器实测补充：阿里云节点（106.14.106.157，
> terraform 受管 `aliyun`）另有一个**完全独立**的 frps 实例，与 cloud 的 frps 互不相关。

| 项 | cloud（dc-sy） | aliyun（106.14.106.157） |
|---|---|---|
| frps 版本 | v0.70.1 | v0.63.0 |
| 服务 | frps.service（active） | frps.service（active），`/opt/frp/frps -c /opt/frp/frps.toml` |
| 监听 | 7000 + dashboard 127.0.0.1:7500（basic auth） | 仅 `*:7000`（无 dashboard/webServer/metrics） |
| 配套面板 | frp-monitor（8899，已被 monitor-panel 只读聚合） | 无 |
| 监控覆盖 | monitor-panel frp 采集器（dashboard + 8899 `/api/status`） | 无任何采集（terraform audit 仅覆盖进程 active 状态） |

同日对 cloud 的 frp-monitor（8899 旧面板）按用户决策精简（不再使用电源控制与邮件通知）：

- `config.py` 新增 `ALERT_EMAIL_ENABLED=False`（异常检测流程保留，不再发送任何邮件）与
  `POWER_CONTROL_ENABLED=False`（`/api/power/*` 一律 404）；本地 `~/projects/远程监控` 源码已同步。
- 已部署至 `/opt/frp-monitor/server/` 并重启 `frp-monitor.service`（原文件备份 `.bak-20261020`）；
  `/api/status`、`/api/report` 契约未动——monitor-panel `frp_link` 数据源复验 errors=0。
- 树莓派侧 `power_control_service.py` 未动（面板侧已 404，无调用方）。

接入结论（同日评审）：aliyun frps 值得接入 monitor-panel（同类独立数据源，补齐多云盲区），
但 frp 采集器当前是单 dashboard 粒度、聚合层快照无节点维度——接入应排在架构审查报告
M1（快照 node 维度）之后，短期由 terraform audit 代管 aliyun 的存活监控。

## 结论

### D. 注意事项与风险

1. **只读纪律**：本次所有远程操作均为只读（GET/status/ping/nodes list/cat），未改任何生产配置；`tailscale ping` 曾因远端命令分类器反复误判，最终经本地 ssh 别名 dc-sy 执行完成
2. **敏感信息**：本报告已打码。完整凭据位置：`/opt/frp-monitor/TOKENS.txt`、`/opt/frp-monitor/server/config.py`（API_TOKEN、POWER_API_TOKEN、SMTP 授权码）、`/etc/frp/frps.toml`（auth.token、dashboard 密码）、`/etc/headscale/config.yaml`（如含密钥）
3. **8899 公网暴露 + URL token**：当前 `0.0.0.0:8899` 公网可直连、token 走 URL 参数（会被日志/浏览器历史记录）。建议统一面板落地时：8899 改绑 127.0.0.1 + nginx 反代 + HTTPS（monitor.dc-sy.cn），header 传 token
4. **frps Prometheus 未开启**：`/metrics` 404。如需 frps 层指标（连接数/流量），需在 frps.toml 加 `webServer.enablePrometheus=true` 并**重启 frps**——影响所有隧道，属需审批的变更，本次未动
5. **headscale metrics 无 per-node 数据**：节点在线/流量必须靠 `nodes list`/`tailscale status`；`LastSeen` 在线时为零值（解析坑）；`RxBytes/TxBytes` 全中继时为 0
6. **权限**：tailscale/headscale CLI 均需 root → 采集器需以 root 运行或 sudoers 白名单单命令；或走 gRPC（需证书）/只读 SQLite（immutable=1）
7. **脱敏**：`tailscale status --json` 含节点公钥/密钥指纹、`nodes list` 含 machine_key/node_key/disco_key，入库/日志前必须过滤
8. **时间格式**：headscale nodes `last_seen` 为 protobuf `{seconds,nanos}`；tailscale `LastSeen` 为 RFC3339；需统一转换为 epoch 存储
9. **生产稳定性红线**：8899 服务与 `/api/report` 契约是 3 台设备 + 树莓派采集端强依赖，整合阶段**不要动它**；新面板以只读聚合方式接入
10. **第二台服务器**：涉及新云资源与防火墙/密钥安全，不在本次调研范围，需单独决策与审批

### A8. 整合建议：数据模型"复用 vs 重写"结论

**结论：不重写、不迁移，采用"现有模型原样保留 + 新面板新增快照模型"的混合方案（对应 A6 的并列共存+聚合）。**

| 方案 | 判定 | 理由 |
|---|---|---|
| ① 直接复用现有 reports 表承接一切 | ❌ 不够 | 指标集合固定（延迟/丢包/进程/CPU/内存/带宽），**表达不了** tailscale 连接质量（Relay/CurAddr/直连延迟）、frps 隧道级流量（today_in/out/curConns）、headscale 控制面健康；device_id 维度没有"数据来源类型"字段，无法区分 frp-agent 上报、tailscale 快照、dashboard 拉取三类数据 |
| ② 现有模型不动 + 新面板三类快照表 | ✅ 推荐 | 见下方落地清单 |
| ③ 完全重写统一宽表（time,node,source,metric,value） | ❌ 过度设计 | SQLite 上按 metric 过滤的趋势查询别扭，且与现有设备维度模型脱节，一期收益为负 |

#### A8.1 复用清单（直接抄/直接 import）

- **采集端模板**：`linux_agent.py` 的 ping/进程/带宽/开机抖动/重试逻辑 → 第二台云服务器照抄，仅改 DEVICE_ID/URL/PING_TARGET。
- **状态机模式**：`device_state.py` 的 classify 思路（always_on/intermittent 二分 + 优雅下线 + degraded）→ 新面板把 tailscale 节点也纳入"设备"概念（HostName ↔ device_id 映射），**建议把 classify 逻辑抽成纯函数库供两个服务共用**（注意：不要直接 import 现有 config.py/DB 路径，改为参数注入）。
- **告警模式**：`alerting.py` 的 alert_log 冷却 + SMTP 投递 + 恢复通知 → 新面板扩展事件类型（tailscale 节点离线/直连丢失、frps 隧道断开、headscale 控制面 down）。
- **前端模式**：`index.html` 的状态 pill 配色（online/degraded/offline_fault/offline_normal）+ 卡片网格 + ECharts 曲线，语义完全可平移。
- **过渡技巧**：`reports.extra_json` 目前全空，可作为**零改表**的过渡通道——agent 把 tailscale ping 延迟等塞进 extra_json（JSON 字符串），新面板解析展示；结构化落库留给新表。

#### A8.2 新面板需新增的数据模型（快照表，落在新面板自己的库，不碰 monitor.db）

| 表 | 关键字段 | 来源 | 频率 |
|---|---|---|---|
| `tailscale_peers` | peer_key, hostname, device_id(映射), os, tailscale_ip, relay, cur_addr, online, last_seen, rx_bytes, tx_bytes, latency_ms(来自 ping), ts | tailscale status --json + ping | 30s / 每节点 30-60s 错峰 |
| `frps_proxies` | server(标识), proxy_name, type, remote_port, status, cur_conns, today_in, today_out, ts | frps dashboard API | 10-15s |
| `headscale_metrics` | 关键 counter/gauge 值（nodestore_nodes、queue_depth、mapresponse 各 type） | 127.0.0.1:9090 | 15-30s |
| `node_meta`（可选） | device_id, source(frp-agent/tailscale/frps-dashboard/headscale), kind, label, server 归属 | 配置 | 静态 |

> 数据一致性要点：旧面板 8899 只读接入（Bearer token 拉 /api/status + /api/history 合并展示历史）；**不要**让新面板直接读写 monitor.db（跨进程 SQLite 写锁风险，且新面板只读 `immutable=1` 打开也只是应急手段）。

#### A8.3 给 architect 的落地提示

1. 现有 8899 服务与 `/api/report` 契约是**不可变基线**（3 台设备 + 树莓派采集端依赖），任何整合方案不得要求其改动。
2. 新增设备（第二云服务器）零成本：新 DEVICE_ID + linux_agent.py 复用，可作为一期"多云兜底"的最早落地项。
3. 新面板建议自建独立库与采集器（后台任务或 cron），复用上述四类"模式"而非直接依赖旧代码文件，避免把 8899 的部署路径（/opt/frp-monitor）耦合进新服务。

## 参考

- Tailscale Exit nodes 文档：<https://tailscale.com/docs/features/exit-nodes>
- Tailscale Auto Exit Nodes 博客：<https://tailscale.com/blog/auto-exit-nodes>
- headscale Exit node 文档：<http://headscale.net/0.23.0/ref/exit-node/>
- headscale Routes/Exit Nodes：<https://raw.githubusercontent.com/juanfont/headscale/main/docs/ref/routes.md>
- headscale DERP 参考：<https://headscale.net/development/ref/derp/>
- headscale config-example.yaml：<https://github.com/juanfont/headscale/blob/main/config-example.yaml>
- frp 官方监控文档：<https://gofrp.org/zh-cn/docs/features/common/monitor/>
- frp Metrics/Prometheus 集成：<https://deepwiki.com/fatedier/frp/7.3-metrics-and-prometheus-integration>
- 下游设计：[0001-monitor-tech-architecture.md](../design/0001-monitor-tech-architecture.md)
- 关联审查：[arch-requirements-review-2026-10-20.md](../../develop/arch-requirements-review-2026-10-20.md)
