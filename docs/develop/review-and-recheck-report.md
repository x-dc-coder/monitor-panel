# t3 评审报告：monitor.dc-sy.cn 统一链路监控面板 — 技术方案可行性审查

> 更新日期：2026-08-15 · 关联模块：monitor（评审对象：[0001-monitor-tech-architecture.md](../engineering/design/0001-monitor-tech-architecture.md) 与 [0001-monitor-data-sources.md](../engineering/research/0001-monitor-data-sources.md)）

> 评审人：reviewer ｜ 日期：2026-08-15
> 评审对象：`design-tech.md`（架构师 t2 输出，396 行）+ `report-research.md`（研究员 t1 输出，含 A7/A8 补充，298 行，作为事实基准交叉核对）
> 评审维度：A 需求匹配度 / B 技术选型 / C 安全与运维 / D 可实施性 / E 风险清单

---

## 结论：**需修改（有条件通过）**

核心架构整体成立、可实施，与 t1 实测事实基本一致：

- ✅ FastAPI 单服务 + uvicorn 单 worker（采集互斥/SQLite 锁论证正确）
- ✅ 自研 asyncio 调度器（vs APScheduler 判断正确）
- ✅ Chart.js vendored + 前端轮询（vs SSE/WS 判断正确）
- ✅ SQLite WAL + 30 天保留（量级估算成立）
- ✅ 8898 绑 127.0.0.1 + nginx 反代；8899 并列共存 + 只读消费；node_id 多云扩展抽象；部署原子切换/回滚

但有 **1 项阻塞级风险（证书签发策略，C1）** 与 **7 项必须修正项**（F2 修改点汇总）。修正后可通过。

---

## A. 需求匹配度

| 用户核心诉求 | 设计覆盖 | 评审 |
|---|---|---|
| ① frp+tailscale 链路质量统一监控 | F1（frp 隧道状态/流量）+ F2（tailscale 状态/延迟/路径）+ F3（云健康） | ⚠️ **基本覆盖但有缺口**：F1 只消费 `frpc_alive/frps_alive/带宽`，**漏掉 8899 `/api/status` 已实测提供的 `latency_ms / packet_loss_percent`**（t1 A3/A7.1 确认字段存在）——"链路质量"缺了 frp 侧延迟/丢包维度，只剩隧道状态。接入成本≈0（已有 Bearer token 拉取），建议 F1 补充并并入 samples |
| ② tailscale 设备查看 | F2 设备列表/在线/OS/IP/延迟/流量 | ✅ 覆盖，字段与 t1 B2/B3 实测一致 |
| ③ 多云兜底/双公网IP互检 | §1.3 node_id 抽象 + §7 探测对/agent 模式 + F4 单向探测 | ✅ 一期预留、二期落地，范围控制得当（不做自动切换、不做主备控制面——正确）；t1 A7.1 另证实 cloud-2 可直接复用 `linux_agent.py` 注册进 8899，与设计 agent 模式互为补充 |
| ④ 部署 monitor.dc-sy.cn | §6 M4 | ⚠️ 步骤齐全，但**证书签发策略存疑**（见 C1，阻塞项） |

**过度设计评估**：F5 证书提醒 / F6 headscale 健康 / F7 出站延迟 / F8 趋势 / F9 告警 / F10 旧入口均与"链路监控"主题直接相关且成本低，不算过度；F9 webhook 推迟二期正确。node_id 全表分区成本≈0，接受。

**遗漏（非阻塞）**：
1. **设备身份两套体系无映射**：tailscale HostName（oppo-pad-mini 等）与 8899 device_id（cloud-server/desktop/laptop）是两套身份，设计未提供 `device_map` 关联配置，影响"frp 链路质量 ↔ tailscale 设备"对照展示。建议 config 加可选映射。
2. **数据模型分歧（记录不阻塞）**：t1 A8 明确否定"统一宽表（time,node,source,metric,value）"方案（判定为过度设计），而设计用 `samples` 通用指标表 + devices/tunnels 快照表——实为"快照表 + 指标宽表"混合，趋势查询靠 `(metric_group, metric_name, ts)` 复合索引成立，**可接受**；但须约束 `metric_name` 用枚举/常量规范化，避免脏指标名污染查询。

---

## B. 技术选型

| 决策 | 评审 | 结论 |
|---|---|---|
| FastAPI 单服务 + uvicorn 单 worker | ✅ 论证成立：采集为 I/O 密集，asyncio 单进程足够；单 worker 避免采集重复执行 + SQLite 写竞争 + 内存快照不一致。补充两点：① 所有 collector 必须 async + 每步强制 timeout；② psutil 磁盘扫描等同步调用若 >50ms 建议 `asyncio.to_thread`，防 API 延迟抖动（单 worker 下任何阻塞都会拖慢全部请求） | 通过 |
| 自研 asyncio 调度器 vs APScheduler | ✅ 合理：全部是"间隔执行"语义，无需 cron 表达式；~50 行成本可控。补充：需处理周期超时跳过（overrun 不追跑）、调度抖动（加 jitter 防齐射）、用单调时钟 | 通过 |
| Chart.js vendored | ✅ 200KB 本地化，出站异常时面板仍可用；不沿用 echarts 是刻意取舍（轻量优先），接受。补：附带 MIT LICENSE 文件 | 通过 |
| 轮询 vs SSE/WS | ✅ 5–10s 轮询匹配 30s 采集节奏，免 nginx 长连接特殊配置；SSE 列为可选增强判断正确 | 通过 |
| SQLite WAL + 30 天保留 | ✅ 估算 5.8 万行/天、30 天 ≈170 万行带索引无压力（t1 A7.2 实测 8899 库 3.7MB/3.7 万行佐证量级）；每小时 DELETE + `wal_checkpoint(TRUNCATE)` 低频低竞争。补充：设计未写 `PRAGMA busy_timeout`、`synchronous=NORMAL`，应补上 | 通过 |

**一处事实性错误（需修）**：F1 写 `GET /api/proxy/all`，但 t1 B5 实测 frp 0.70 dashboard 为 **per-type 端点**（`/api/proxy/tcp|udp|http|https|stcp|xtcp`），`/api/proxy/all` 是否存在**未验证**。应按 t1 实测实现（先探测 `/api/proxy/all`，不存在则聚合 per-type），并保留降级（dashboard 不可用 → 只用 8899 agent 数据）。

---

## C. 安全与运维纪律

### C1. certbot HTTP-01 vs DNS-01 —— 🔴 阻塞级风险（本次评审最关键项）

**冲突事实**：
- 队长给架构师的 t2 指令原文明确要求"certbot 签发 monitor.dc-sy.cn 证书（**参考 headscale 的 DNS-01 经验**）"——即团队已知 headscale 曾因**腾讯云 webblock 拦截 HTTP-01** 而走 DNS-01。
- 架构师方案 §2.5/§6 却改选 **HTTP-01 为唯一签发方式**，并断言"headscale 实际也是 HTTP-01，不需要 DNS-01"——**与队长指令直接矛盾，且未提供验证依据**。

**技术评估**：腾讯云对**未 ICP 备案域名**在 80 端口投放 webblock 拦截页，ACME HTTP-01 挑战请求会被拦截页劫持 → 签发失败。同服务器、同域名体系（dc-sy.cn 子域）下的 monitor.dc-sy.cn **完全可能同样被拦**。t1 报告"headscale 也是 HTTP-01"与"曾被拦"并不矛盾（可能备案补齐后成功，也可能 t1 只看了 nginx 配置残留的 acme-challenge location 未实测签发），但**对 monitor.dc-sy.cn 该假设未经验证，不能默认成立**。若被拦，M4 签发失败 → 上线阻塞，且此问题只能在部署期暴露、无法本地预演。

**要求（修改点 1，阻塞）**：
1. 部署步骤 8 前插入**预检 8a**：DNS 生效后从外部网络执行 `curl -sI http://monitor.dc-sy.cn`，检查返回 200/301 正常重定向还是腾讯云 webblock 拦截（`Location: https://webblock.tencentyun.com/...` 或 qcloud 拦截页）；同时向用户确认 dc-sy.cn 是否已 ICP 备案（已备案则 HTTP-01 基本可通行）。
2. `setup_nginx_cert.sh` 支持**双通道签发**：`--issuance http|dns` 参数。HTTP-01 走 certbot `--nginx`；DNS-01 走 acme.sh `dns_tencent`/`dns_dp`（DNSPod API token，需预先申请，注意 Tencent DNS 的 token 权限只需要"解析记录"读写即可）。DNS-01 无需 80 端口入站，完全绕开 webblock。
3. **续期必须与签发方式一致**：若走 DNS-01，续期 hook 同样要配 DNSPod 凭据（acme.sh 自动续期天然支持；certbot manual hook 需 deploy-hook 持久化），否则 90 天后续期失败。
4. 上线 checklist 增加一行："HTTP-01 预检通过 或 已用 DNS-01 签发"。

### C2. 8898 绑 127.0.0.1 + nginx 反代

✅ 得当。备选 8900 合理。建议 **nginx 层 Basic Auth 默认开启**（个人面板防扫描，成本一行），设计目前是"可选"，应改为"默认开、可关"。

### C3. 与 8899 并列共存 + 只读消费

✅ 正确：不动生产（采集端契约是不可变基线，t1 A8.3 认同）、双源对照（frps dashboard 权威 + 8899 agent 补充，任一挂掉仍有另一半数据）、未来 `ingest.py` 同构迁移路径清晰。注意消费 8899 `/api/status` 需其 API_TOKEN 存入新面板 config → 落盘保护见 E6。

### C4. systemd / 原子切换 / 回滚

✅ releases/current 符号链接 + deploy.sh 健康检查回滚段设计合理；`Restart=on-failure` 应补 `StartLimitIntervalSec` 防重启风暴；回滚"schema 向前兼容"论断成立（samples 追加式）。日志双份（journald + 文件）需配 logrotate，见 D4。

### C5. 数据源命令 root 权限处理（队长点名项）

设计 R2 采用"服务以 root 运行（与 8899 一致）"——**可行但非最佳**：面板是经 nginx 暴露的 Web 服务，root 运行把 Web 攻破面放大到整机（8899 是历史包袱，新服务不应复制该模式）。两个方向：

1. **推荐**：专用用户 `monitor` + **sudoers NOPASSWD 白名单**仅放行 3 条只读命令：
   - `tailscale status --json`
   - `tailscale ping <ip>`
   - `headscale nodes list -o json`
   证书目录 `/etc/letsencrypt/live/*` 只读放行。sudoers 条目形如 `monitor ALL=(root) NOPASSWD: /usr/bin/tailscale status --json, /usr/bin/tailscale ping *, /usr/bin/headscale nodes list -o json`（注意 tailscale ping 参数校验，防注入）。
2. 若坚持 root（开发期最快）：须在 README 记录权衡，并排期 M5 收敛为白名单。

权限连带影响（选非 root 时注意）：F7 的 ICMP ping 需 `cap_net_raw` 或 setuid ping；tailscale CLI 访问 `/var/run/tailscale/tailscaled.sock` 的 socket 权限；headscale CLI 读 `/var/lib/headscale` 配置。sudoers 白名单方案下这些都由 sudo 规避。

---

## D. 可实施性

步骤 1–10 整体完整可执行（本地 mock → git → 上传 → 备份 → 原子切换 → systemd → nginx → certbot → 健康检查 → 回滚）。DNS 前置 ✓、健康检查（/api/healthz + deploy.sh）✓、截图核验（vision 清单）✓。**缺失/需补的步骤**：

| # | 缺失项 | 影响 | 建议 |
|---|---|---|---|
| D1 | **防火墙/安全组确认**（队长点名项，当前方案完全没提） | 8898 虽只绑回环，但若安全组意外放行 8898/7500/9090，或 80/443 未放行，均会出问题 | checklist 增加：确认安全组仅放行 22/80/443；**8898/7500/9090 无公网入站规则**（回环监听 + 组规则双确认） |
| D2 | **HTTP-01 预检 + DNS-01 兜底**（C1） | 阻塞 M4 | 步骤 8 前插入 8a；脚本双通道 |
| D3 | **nginx/letsencrypt 快照** | certbot/nginx 变更若失误会影响现有两站点 | 动 nginx/certbot 前对 `/etc/nginx`、`/etc/letsencrypt` 做 tar 快照（linux-ops snapshot 工具） |
| D4 | **日志轮转** | journald + 文件双份中文件份无轮转会涨满磁盘（R8 磁盘告警是事后发现） | 加 logrotate 规则或 journald 容量上限 |
| D5 | **数据库定期备份** | 部署备份只覆盖变更时点，日常无备份 | 每日 `sqlite3 monitor.db ".backup"`（WAL 下安全）或纳入既有备份计划 |
| D6 | **敏感配置注入** | token/密码落盘 | config 支持 env 注入（`MONITOR_*`），本地 `.env` 不入 git，云端文件权限 600 |

---

## E. 风险清单（按严重度分级）

### 🔴 高

| # | 风险 | 说明与缓解 |
|---|---|---|
| E1 | **证书签发被腾讯云 webblock 拦截**（HTTP-01 假设未验证，且与队长"参考 DNS-01 经验"指令矛盾） | 见 C1。预检 + DNS-01 兜底（acme.sh `dns_tencent`/`dns_dp`），续期 hook 一并配置。**上线前必须闭环，属阻塞项** |
| E2 | **8899 公网暴露 + 首页无鉴权**（既有风险，并列共存不修复） | `0.0.0.0:8899` 公网可直连，`GET /` 返回面板无鉴权（设备名/状态/拓扑暴露面），token 走 URL 参数会被访问日志/浏览器历史记录（t1 A2/D3 已确认）。**建议**：排期（需用户审批，动生产 8899）改绑 127.0.0.1 + nginx Basic Auth + token 改 header；本期至少确认安全组对 8899 有访问限制并告知用户此风险 |

### 🟠 中

| # | 风险 | 说明与缓解 |
|---|---|---|
| E3 | tailscale ping 对休眠/后台设备超时 → 误报告警疲劳（队长点名项） | 设计 R2 有 2s 超时但未定义超时语义。必须区分：**设备在线但 ping 超时**（degraded/warn，可能是手机息屏后台、弱网）vs **设备离线**（offline 展示，不告警）；超时按次计数防抖（连续 N 次才告警），避免每轮刷 alert。t1 A7.3 的 8899 告警冷却模式（30min 去重）应复用 |
| E4 | ping/子进程泄漏（超时未 kill） | `asyncio.wait_for` 超时后必须 `proc.kill()` + await，否则僵尸/句柄累积；多节点 ping 用 `asyncio.Semaphore(2)` 硬限并发（设计说"错峰"，建议再加信号量兜底） |
| E5 | `/api/proxy/all` 端点存疑（事实性错误） | 见 B；按 t1 实测 per-type 端点实现 + 探测降级 |
| E6 | 敏感信息落盘与脱敏（队长点名项：frps dashboard 认证） | frps dashboard 密码（`/etc/frp/frps.toml`）、8899 API_TOKEN 集中 config.py：文件 600、env 注入、不入 git；**`tailscale status --json` 与 `headscale nodes list` 含节点公钥/密钥指纹，collectors 必须在日志/入库前过滤**（t1 D7 已提醒，设计 §3.2 **未落实脱敏层**——补统一 `sanitize()`） |
| E7 | root 运行放大爆破面 | 见 C5；优先 monitor 用户 + sudoers 白名单，或至少记录权衡并排期收敛 |
| E8 | 手动 ping 端点滥用 | `/api/devices/{id}/ping` 加限流（如 5s/设备），nginx Basic Auth 兜底 |
| E9 | 采集器阻塞拖慢 API（单 worker 固有） | 所有 collector 强制 timeout；同步调用（psutil 磁盘）走 `asyncio.to_thread`；每 collector 独立 try/except（设计已提，落实为强制规范） |
| E10 | `/api/ingest` 实际不可达（设计盲点） | 服务仅监听 127.0.0.1，远端 cloud-2 agent **无法直连 POST /api/ingest**——二期必须补 nginx location（如 `monitor.dc-sy.cn/api/ingest`）并考虑 Basic Auth + Bearer token 双重鉴权；本期标注为"待二期定义"，避免架构图误导 |

### 🟡 低

| # | 风险 | 说明与缓解 |
|---|---|---|
| E11 | Basic Auth 未默认开启 | 建议默认开（个人面板防扫描），C2 |
| E12 | SQLite 细节缺失 | 补 `busy_timeout`、`synchronous=NORMAL`；清理 DELETE 大表碎片靠已有 checkpoint |
| E13 | 调度器 drift/overrun | 周期超时跳过不追跑；加 jitter；单调时钟 |
| E14 | 多 worker 隐患（队长点名项） | 设计已正确规避（单 worker 论证成立）；如未来加 worker 必须外部化调度（单例锁/独立 scheduler 进程）——记录为演进红线，防止二期被无意改坏 |
| E15 | systemd 重启风暴 | 补 `StartLimitIntervalSec`；`/api/healthz` 已供健康检查 ✓ |
| E16 | 证书扫描容错 | certs.py 对无效/过期目录（read 失败）记日志跳过，不崩整轮采集 |
| E17 | frps 流量计数重启归零 | dashboard `totalTrafficIn/Out`、`today*` 在 frps 重启后重置 → 趋势图断崖；前端容忍重置或后端算 delta |
| E18 | 8899 `/api/history` 上限（14 天/500 点） | 新面板消费 8899 历史只回溯 14 天；frp 链路质量的长周期趋势靠新面板自采（F1 从上线起自采即可覆盖） |

---

## F. 修改点汇总（交付 architect）

**🔴 阻塞（M4 前必须闭环）**：
1. **证书签发策略改双通道**：新增部署步骤 8a（外部 `curl -sI http://monitor.dc-sy.cn` 查 webblock + 向用户确认 dc-sy.cn 备案状态）；`setup_nginx_cert.sh` 支持 `--issuance http|dns`；DNS-01 用 acme.sh `dns_tencent`/`dns_dp`（DNSPod token 预先申请），**续期 hook 与签发方式一致**。

**🟠 必须修正（M2/M3 内）**：
2. F1 数据端点改为 t1 实测 per-type（`/api/proxy/tcp|udp|http|https|stcp|xtcp`），先探测 `/api/proxy/all` 存在性二选一，保留降级。
3. F1 补充消费 8899 `/api/status` 的 `latency_ms / packet_loss_percent`（frp 链路质量维度），并入 samples。
4. collectors 增加统一脱敏层（公钥/密钥指纹过滤）与敏感配置 env 注入 + 600 权限。
5. ping 超时语义明确（在线+超时=warn 防抖，离线=展示不告警）+ 子进程 kill + `asyncio.Semaphore` 限并发；手动 ping 限流。
6. 权限模型决策：**monitor 用户 + sudoers 白名单（3 条只读命令）为推荐**，root 为临时妥协并排期收敛；写明 ICMP 权限依赖。
7. SQLite 补 `busy_timeout` / `synchronous=NORMAL`；调度器补 overrun 跳过与 jitter。

**运维步骤补齐（M4 checklist）**：D1 安全组确认、D3 nginx/letsencrypt 快照、D4 日志轮转、D5 每日 db 备份（D2 已并入阻塞项）。

**排期建议**：8899 加固（绑 127.0.0.1 + Basic Auth + token 改 header）列入 M5 前置任务，需用户审批（改动面 = 8899 systemd 启动参数 + nginx，与采集端契约无影响，风险低）；E10 ingest 可达性并入 M5 cloud-2 任务定义。

---

## 附：通过项（无需改动）

单服务/单 worker 论证、自研调度器、Chart.js vendored、轮询方案、SQLite WAL + 30 天、8898 端口与 127.0.0.1 绑定、8899 并列共存只读消费、node_id 多云扩展抽象（含 monitor_nodes 表/探测对配置/agent 上报预留）、部署原子切换/回滚、功能范围控制（F9 webhook 二期、不做自动 DNS 切换）。

---

*评审依据：design-tech.md 全文 + report-research.md 全文（含 A7/A8）+ 队长 t2 原始指令（certbot 参考 headscale DNS-01 经验）+ 队长 t3 评审要求。*

---

# 附 2：v1.1 复审结论（t5）

> 复审人：reviewer ｜ 日期：2026-08-15
> 复审对象：`design-tech.md` v1.1（514 行，t4 修订版）
> 方法：对照本报告 F 节修改点清单逐项核查 + DNS 插件事实修正核验 + 新增问题扫描

## 结论：**通过 ✅**（附 1 项一行补充修正 + 3 项实现期提示，均非阻塞）

v1.1 已完整闭环 t3 评审的全部阻塞项 / 必须修正项 / 运维补缺项；架构师实测补充的新环境事实（NS=阿里云 hichina、letsencrypt 目录 700、tailscaled.sock 666、headscale 专用用户）均准确并被正确消化进方案（sudoers 白名单、证书扫描提权、ICMP 权限依赖）。**DNS 插件修正成立**。技术方案定稿，可进入 M1 开发。

## 1. F 节修改点逐项闭环核查

| 评审项 | v1.1 落实位置 | 状态 |
|---|---|---|
| 🔴 C1 证书双通道 + 预检 8a + 续期与签发一致 | §2.5、§6 步骤 8/9/10、§8 E1、上线 checklist | ✅ 闭环 |
| 🟠 F2 frps per-type 端点 + `/api/proxy/all` 探测 + 降级 | §1.1 F1、§3.2 frp.py、§8 E5 | ✅ 闭环 |
| 🟠 F3 8899 latency/packet_loss 并入 samples（metric_group=frp_link） | §1.1 F1、§3.4 /api/frp、§3.5 | ✅ 闭环 |
| 🟠 F4 脱敏层 sanitize() + env 注入 + 600 + 不入 git | §3.2 base.py/config、§6 步骤 2、§8 E6 | ✅ 闭环 |
| 🟠 F5 ping 超时语义（在线+超时=warn 连续 3 轮防抖 / 离线不告警）+ proc.kill + Semaphore(2) + 手动限流 5s/设备 | §3.3 aggregator、§3.4、§8 E3/E4/E8 | ✅ 闭环 |
| 🟠 F6 monitor 用户 + sudoers 白名单（3 条只读命令 + ping + openssl 证书读）+ 参数校验 + ICMP 依赖说明 | §6 步骤 6、deploy/sudoers.monitor、§8 E7 | ✅ 闭环 |
| 🟠 F7 SQLite busy_timeout/synchronous + 调度器 overrun/jitter/单调时钟 | §2.4、§2.2、§8 E12/E13 | ✅ 闭环 |
| 运维 D1 安全组确认 | §5、§6 步骤 0、checklist | ✅ 闭环 |
| 运维 D3 nginx/letsencrypt 快照 | §6 步骤 4 | ✅ 闭环 |
| 运维 D4 日志轮转 | §6 运维常态化 | ✅ 闭环 |
| 运维 D5 每日 db 备份 | §6 backup-db.timer | ✅ 闭环 |
| E10 ingest 可达性二期方案（nginx location + Basic Auth + Bearer 双鉴权 + 本期默认 404） | §7、§3.4 | ✅ 闭环 |
| E2 8899 加固排期 M5 前置 + 用户审批 | §4、§8 E2、§9 M5 | ✅ 闭环 |
| A 遗漏 1 device_map / 遗漏 2 metric 枚举 | §1.4、§3.2 constants.py | ✅ 闭环 |
| B 补充 async 强制 timeout / to_thread / Chart.js LICENSE | §2.1、§2.3 | ✅ 闭环 |
| C2 Basic Auth 默认开、可关 | §2.5、§6 步骤 7 | ✅ 闭环 |

## 2. DNS-01 插件事实修正核验（队长点名项）——**修正成立 ✅**

架构师实测 **dc-sy.cn NS = dns31/32.hichina.com（阿里云万网 DNS）**，据此将 DNS-01 通道由我原建议的 `dns_tencent/dns_dp` 改为 **acme.sh `dns_ali` + 阿里云 RAM AK（Ali_Key/Ali_Secret，仅授权 DNS 解析记录读写）**，并保留 certbot-dns-aliyun 为备选。**判断：修正正确，接受。**

- 原理：DNS-01 的 TXT 记录（`_acme-challenge.monitor.dc-sy.cn`）必须写入**权威 NS 所在平台**（阿里云 DNS 控制台/API）。域名 NS 不在腾讯云/DNSPod 时，dns_tencent/dns_dp 插件无法操作该 zone——**确实不适用**（除非子域单独 NS 委托，复杂度高不划算）。
- `dns_ali` 插件的环境变量即 `Ali_Key`/`Ali_Secret`，与 headscale 既有"阿里云 AK 走 DNS-01"经验一致，可复用。
- 自我修正：我原建议基于"腾讯云服务器 → 腾讯云 DNS"的想当然假设，**未核实 NS 记录，属评审瑕疵**；架构师以实测数据纠正，本次复审确认采纳。
- 遗留确认项（非阻塞，方案已覆盖或属用户侧）：①RAM 子账号权限收敛（AliyunDNSFullAccess 或更小自定义 alidns:Describe/Add/DeleteDomainRecord 策略）；②acme.sh 凭据文件 600 + 不入 git（§6 步骤 9 已含）；③Ali_Key 归属账号须能管理 dc-sy.cn 解析（用户侧确认，已列入前置）。

## 3. 新增问题扫描（v1.1 引入或暴露）

| # | 问题 | 严重度 | 说明与建议 |
|---|---|---|---|
| N1 | **Basic Auth 默认开 × HTTP-01 通道冲突** | 🟠 中（仅影响 http 通道；走 dns 通道则无关） | v1.1 同时落地"Basic Auth 默认开启"与"HTTP-01 签发"，但 certbot 的 ACME 挑战请求**不带凭据**：若 `auth_basic` 作用域覆盖 `/.well-known/acme-challenge/`，Let's Encrypt 校验将 401 失败（签发与续期都会失败）。**一行补充修正**：monitor server block 增加 `location ^~ /.well-known/acme-challenge/ { auth_basic off; }`（或该目录置于 auth 作用域之外）；预检 8a 的判定应把 **401/403 视为"Basic Auth 干扰，先补豁免再判"**，而非误判为通过。走 dns 通道时不受影响，但仍建议保留豁免为将来 http 迁移留路 |
| N2 | deploy.sh 健康检查遇 Basic Auth 401 | 🟡 低 | 部署脚本/步骤 11 的 `curl -fsS https://monitor.dc-sy.cn/api/healthz` 在 Basic Auth 开启后返回 401 → 健康检查误判失败。建议：脚本内走本机 `curl 127.0.0.1:8898/api/healthz`（不经 nginx，绕开鉴权），或带 `-u` 凭据；页面人工核验仍走公网 HTTPS |
| N3 | 每日备份 timer 运行身份与目录权限 | 🟡 低 | `backup-db.timer` 若以 root 跑，与 monitor 用户属主不一致（db 属主 monitor），需保证 backups/ 目录可写、db 可读；或以 monitor 用户跑并确认 sqlite3 可执行。实现期明确即可 |
| N4 | sudoers openssl 通配允许任意 -in 路径 | 🟡 低（可选加固） | `openssl x509 -in /etc/letsencrypt/live/*/cert.pem` 的 `*` 匹配任意单参数路径，理论上允许 monitor 用户尝试解析任意文件；因 openssl 仅输出证书解析结果、非 PEM 即报错，实际泄露面≈0。可选加固：改为 root 属主的固定行为包装脚本（如 `/usr/local/bin/cert-enddate <domain>`）进白名单，M2 落地时顺手做 |

## 4. 终评

- 阻塞项、7 项必须修正、4 项运维补缺：**全部闭环**，且落实位置可追溯（§附对照表准确）。
- DNS 插件修正：**成立**（阿里云 NS → dns_ali，DNSPod 不适用），复审确认接受，并记录我原建议的假设瑕疵。
- 新增问题：仅 **N1** 需一行修正（acme-challenge 豁免 Basic Auth），且仅在 http 通道启用时生效——建议并入 M4 步骤 7/8 实现；N2–N4 为实现期提示，不阻塞。
- **v1.1 复审结论：通过 ✅**。技术方案定稿，可进入 M1（本地骨架）开发；M4 上线时按 checklist 执行，其中"N1 豁免 + 预检 8a 判定修正"作为上线前必做小项。
