# monitor-panel 设备接入手册（扩展性指南）

> 状态：active · 日期：2026-08-16 · Scope：ops · 承接 [0001](../design/0001-monitor-tech-architecture.md)

## 触发条件与现象

> 日期：2026-08-16 ｜ 配套：《monitor-panel 技术方案 v1.1》（[0001-monitor-tech-architecture.md](../design/0001-monitor-tech-architecture.md)）；原外部引用《Headscale 设备管理手册》当前无法在本仓库内定位。
> 本文记录如何便捷接入新设备（阿里云/树莓派/其他），以及架构预留的扩展位。

### 1. 接入方式总览（按便捷度排序）

| 设备类型 | 接入方式 | 需要改动 | 便捷度 |
|---|---|---|---|
| 任意设备（手机/平板/树莓派） | 仅 tailscale 入网 | 零代码（面板自动发现） | ⭐⭐⭐ |
| 局域网无 tailscale 设备（NAS/打印机） | 子网路由（subnet router） | 入网设备加 --advertise-routes | ⭐⭐⭐ |
| 第二台云服务器（阿里云 cloud-2） | tailscale 入网 + 探测对 | config 加一行 | ⭐⭐⭐ |
| 需要上报详细指标/事件的设备 | agent 上报模式（POST /api/ingest） | 已上线（见 [0001-ops-ingest-and-ops.md](./0001-ops-ingest-and-ops.md)） | ⭐⭐ |

## 前置检查

### 3. 架构预留（一期即生效）

| 预留点 | 说明 |
|---|---|
| **node_id 字段** | `devices`/`tunnels`/`samples` 全带 `node_id`；`alerts.node_id` 为 Issue #16 新增可空列，仅统一事件契约填充（历史行与旧采集器侧 `insert_alert` 为 `NULL`） |
| **探测对配置化** | config.probes 数组，加一行即新探测（含多节点互检） |
| **agent 上报模式** | `POST /api/ingest` 已上线（Bearer token 鉴权，支持统一事件契约与旧 `results` 批量契约） |
| **DEVICE_MAP** | tailscale HostName ↔ 8899 device_id 对照，config 加键即关联 |
| **数据库固定** | /opt/monitor-panel/data（MONITOR_DB_PATH），release 切换不丢数据 |

### 5. 注意事项

- 密钥一次性 + 1h 过期（原外部引用 `headscale-tailscale.md` 雷区 2，该文件不在本仓库内）
- 设备离线时不 ping 不告警（防休眠误报）
- tailscale ping 需 sudoers 白名单（deploy/sudoers.monitor）
- 阿里云接入涉及新云资源与防火墙，需单独决策与审批

## 执行步骤

### 2. 快速接入步骤

#### 2.1 任意设备（树莓派/新手机）
```bash
# ① 服务端生成密钥（cloud 上）
sudo headscale preauthkeys create -u 1

# ② 设备上安装并入网
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up --login-server https://headscale.dc-sy.cn --authkey <KEY>

# ③ hosts（若 DNS 异常；原外部引用 headscale-tailscale.md 雷区 1 不在本仓库内）
echo "124.221.190.237 headscale.dc-sy.cn" | sudo tee -a /etc/hosts

# ④ 面板自动显示（tailscale status 采集 30s 内）
```
**树莓派提示**：可同时 `--advertise-routes=192.168.0.0/24` 把家里局域网带进尾网。

#### 2.2 阿里云云服务器（cloud-2，双公网 IP 兜底）
```yaml
# ① tailscale 入网（同上，成为第二个节点）
# ② 面板加探测对（生产改 /opt/monitor-panel/env 的 MONITOR_PROBES；本地开发改 .env）
{"name":"cloud2-443","kind":"tcp","target":"<cloud2公网IP>","port":443},
{"name":"cloud2-ping","kind":"icmp","target":"<cloud2公网IP>"}
# 注意用真实公网 IP——占位 IP（如 2.2.2.2）每轮必超时，拖慢 network 采集并恒显 1 fail

# ③ cloud-2 跑 agent → POST /api/ingest 上报（nginx 豁免与应用层 token 均已就绪）
# ④ monitor_nodes 表加一行（或首次经 /api/ingest 上报后自动登记）
```

> 启用步骤与统一事件上报契约详见 [0001-ops-ingest-and-ops.md](./0001-ops-ingest-and-ops.md)。

#### 2.3 无需入网设备（子网路由）
```bash
# 入网设备（如树莓派）宣告子网
sudo tailscale up --advertise-routes=192.168.0.0/24
# headscale 批准
sudo headscale routes list && sudo headscale routes approve -r <ID>
```

## 止血与回滚

- 原手册未单独定义设备下线/回滚命令；若新接入设备的 agent 上报异常或令牌泄露，按 [0001-ops-ingest-and-ops.md](./0001-ops-ingest-and-ops.md) 应急关闭 `MONITOR_INGEST_ENABLED=0` 或轮换 `MONITOR_INGEST_TOKEN`。
- 若子网路由或 Tailscale 入网异常，在 headscale 侧核查并撤销对应路由批准或设备密钥。

## 恢复验证

### 4. 接入 checklist

- [ ] tailscale 入网成功（headscale nodes list 可见）
- [ ] 面板 devices 页出现该设备（30s 内）
- [ ] ping 轮巡正常（延迟/路径显示）
- [ ] （云服务器）探测对配置 + 公网 IP 可达
- [ ] （可选）DEVICE_MAP 关联 8899 设备
