# 现行运维与 `/api/ingest` 统一事件契约手册

> 状态：active · 日期：2026-12-30 · Scope：ops · 承接 [0001](../design/0001-monitor-tech-architecture.md)

## 触发条件与现象

> 更新：2026-12-30（issue #16 阶段 A 止血 + 阶段 B 单契约收敛）。
> 本文是 `/api/ingest` 统一事件契约、云端只读观测边界、主动扫描止血开关及备份恢复演练的现行权威手册。
> 历史“二期预留 / 默认 404”描述已作废：接口与 nginx 豁免块均已上线，开关仅由 `MONITOR_INGEST_ENABLED` 控制。

### 1. 云端只读观测边界与主动扫描止血

1. **只读观测边界**：
   - 面板服务仅监听 `127.0.0.1:8898`，通过 nginx 反代对外提供只读展示与查询 API（`/api/devices/{id}/ping` 仅限流触发诊断探针，无远端写操作/控制执行能力）。
   - 远端异常与日志哨兵一律由边缘节点本地判定后经 `POST /api/ingest` 推送结构化事件，云端不主动反向登录、不拉取边缘节点敏感日志。
2. **默认关闭主动扫描（issue #16 止血）**：
   - `MONITOR_SERVICES_ACTIVE_SCAN_ENABLED=0`（默认）：关闭 `10000-19999` 约定区端口分片扫描，仅探测显式配置的 `MONITOR_SERVICES_EXTRA_PORTS`、已启用的 `manual` 登记和 `MONITOR_SERVICES_SCOPE_FILE` 声明的公网端口。
   - `MONITOR_SERVICES_SCAN_LAN_DEVICES=0`（默认）：`_targets()` 仅包含本机 `local`（`127.0.0.1`）及显式声明的非回环公网目标 IP，不再对全量 Tailscale 局域网节点主动发起端口探测。
   - `MONITOR_SERVICES_SCOPE_FILE`（`probe_scope.json`）：由外部仓库 `Agent-Terraform/infra-terraform/probe_scope.tf` 从腾讯云 Lighthouse 防火墙规则导出的公网视角 TCP 声明集（不导出 LAN 设备端口；文件缺失或解析失败时静默跳过）。其 JSON 结构示例为：
     ```json
     {
       "note": "由 terraform 生成；公网视角声明集。",
       "servers": {
         "cloud": {
           "host": "<public_ip>",
           "role": "production",
           "public_tcp": ["22", "80", "443", "20000-20099"],
           "public_udp": ["3478"]
         }
       }
     }
     ```
     `ServicesCollector._scope_ports()` 仅读取 `servers.*.host` 与 `public_tcp`（支持 `"20000-20099"` 区间展开），按文件 mtime 缓存；`public_udp` 与 `note` 仅作声明保留，当前不参与 TCP 探测。
   - 如确需临时排查某台设备端口，可在 `/opt/monitor-panel/env` 显式置 `1` 并在排查完成后恢复为 `0`。
3. **TaiShan 退役**：
   - 已移除 `taishan` 路由、采集组、看门狗任务、前端视图与 KPI 卡片；老库启动迁移时幂等将残留未解决 `taishan:stale` / `taishan:proxy` 告警置为 `resolved`（保留历史 `taishan_snapshot` 表不强制 `DROP`）。

### 2. 通道现状（已上线）

```
远端 agent / 边缘哨兵 ──HTTPS POST──▶ https://monitor.dc-sy.cn/api/ingest
                                       │ nginx location = /api/ingest：
                                       │   auth_basic off（防御性豁免；现网 443 由 Casdoor SSO 作唯一门禁）
                                       │   limit_except POST { deny all; }
                                       ▼
                                  FastAPI 应用层：Bearer token（hmac.compare_digest）
                                       ▼
                                  Aggregator：统一事件契约 / 旧 results 兼容
                                       ▼
                                  SQLite (alerts 四态表 / samples / monitor_nodes)
```

- nginx 配置：`/etc/nginx/sites-enabled/monitor`（仓库权威源 `scripts/setup_nginx_cert.sh`）。
- 开关语义：`MONITOR_INGEST_ENABLED=0` 时返回 `404`（未显式启用的环境防误暴露）；`MONITOR_INGEST_ENABLED=1` 时强制要求配置 `MONITOR_INGEST_TOKEN`（live 模式启动校验 fail-fast），无/错 token 返回 `401`（带 `WWW-Authenticate: Bearer`）。
- 节点注册语义：`node_id` 命中 `monitor_nodes`（env 种子/历史登记）或 `devices` 表（tailscale 在线/历史主机名）任一即放行，首次上报自动登记 `monitor_nodes`。

## 前置检查

- 确认生产配置文件 `/opt/monitor-panel/env` 权限为 `600`（单一权威源，不在 release 目录内放副本）。
- 若启用 `MONITOR_INGEST_ENABLED=1`，确认已配置非空 `MONITOR_INGEST_TOKEN`（live 模式启动校验 fail-fast，缺失将拒启）。
- 确认目标 `node_id` 已存在于 `monitor_nodes` 或 `devices` 表（未注册节点整批返回 `400`）。
- 涉及 nginx 变更前确认 `/etc/nginx/sites-enabled/monitor` 中的 `location = /api/ingest` 豁免块与仓库权威源一致。

## 执行步骤

### 3. 启用与验证（cloud 侧）

1. 生成随机 token：`openssl rand -hex 32`
2. 在 `/opt/monitor-panel/env`（权限 `600`，单一权威源）中配置：

   ```ini
   MONITOR_INGEST_ENABLED=1
   MONITOR_INGEST_TOKEN=<生成的随机 hex>
   ```

3. 重启服务：`sudo systemctl restart monitor-panel`
4. 连通性验证（新契约空批）：

   ```bash
   curl -s -X POST \
     -H "Authorization: Bearer <token>" \
     -H "Content-Type: application/json" \
     -d '{"schema_version":1,"events":[]}' \
     https://monitor.dc-sy.cn/api/ingest
   ```

   期望返回：`{"ok":true,"data":{"accepted":0,"schema_version":1},"ts":...}`。

### 4. `/api/ingest` 双契约与告警四态生命周期

#### 4.1 新顶层统一事件契约（推荐）

```json
POST /api/ingest
Authorization: Bearer <token>
Content-Type: application/json

{
  "schema_version": 1,
  "events": [
    {
      "schema_version": 1,
      "event_id": "evt-20261230-001",
      "source": "log_sentinel",
      "node_id": "dc-pi",
      "rule_id": "r7-firewall-deny",
      "observed_at": "2026-12-30T03:00:00Z",
      "severity": "crit",
      "state": "firing",
      "summary": "防火墙连续拒绝异常来源连接",
      "ttl_sec": 900,
      "labels": {"iface": "eth0"},
      "evidence": "UFW BLOCK SRC=..."
    }
  ]
}
```

字段校验约束：
- 顶层 `schema_version` 必须为整数 `1`，`events` 必须为数组。
- 单条事件必填：`schema_version=1`、`source`、`node_id`、`rule_id`、`state`（枚举：`firing` | `ok` | `suppressed`）。
- 可选字段：`event_id`、`observed_at`（ISO 8601 或 epoch 秒，异常回退接收时刻）、`severity`（`info` | `warn` | `crit`，默认 `warn`）、`summary`（截断至 300 字符）、`ttl_sec`（正整数秒）、`labels`、`evidence`（截断至 2000 字符）。
- **`event_id` 与 `labels` 持久化边界**：当前 `normalize_alert_event()` 仅接收校验这两个可选字段，不会保留或落库持久化（`alerts` 表无对应列，`event_id` 当前亦不承担幂等去重职责）。
- 任一事件非法或 `node_id` 未注册时整批返回 `400`；校验通过后交由聚合层逐条处理并刷新对应节点 `last_seen_ts`。
- **`accepted` 计数口径**：响应中的 `data.accepted` 表示通过校验并被聚合层处理的事件条数（`app/services/aggregator.py` `_ingest_events_blocking`）；受冷却窗口、`active` 去重及 `suppressed` 直接返回 `False` 影响，`accepted` 不等于实际新增写入的告警行数量。

#### 4.2 告警四态生命周期与去重键

`alerts` 表采用四态 `state` 列并同步维护兼容列 `resolved`：

| 入参 `state` / 触发 | 落库 `state` | 兼容列 `resolved` | 语义 |
|---|---|---|---|
| `firing` | `active` | `0` | 若同 `dedup_key` 已有 `active` 行，仅刷新 `ts`/`message`/`level`/`expires_at`/`ttl_sec`/`evidence`/`schema_version`，不插新行（返回 `False`） |
| `ok` | `resolved` | `1` | 仅关闭同 `dedup_key` 的 `active` 告警 |
| `suppressed` | 不变（不触库） | 不变（不触库） | `app/db.py` `apply_alert_event()` 对 `suppressed` 直接返回 `False`、不触库，不新建也不清除既存 `active` 告警；当前无服务端主动静默既存活跃告警的抑制机制（如需真抑制将在重设计阶段单独立项） |
| TTL 到期（`cleanup`） | `expired` | `1` | `state='active' AND expires_at IS NOT NULL AND expires_at < now` 自动流转 |

- 统一事件契约去重键固定为 `f"{source}:{node_id}:{rule_id}"`。
- 采集器侧旧 `db.insert_alert` 路径内部映射到 `dedup_key=source`，其 `source` 与 `dedup_key` 暂不含 `node_id` 维度（例如 `frp_tunnel:{tid}`、`frp_link:{dev}`）；多节点同名资源场景需在重设计阶段补齐节点隔离。
- 历史库升级时通过幂等 `ALTER TABLE` 补齐 `state`/`dedup_key`/`schema_version`/`node_id`/`rule_id`/`ttl_sec`/`expires_at`/`evidence` 列，并按 `resolved` 与 `source` 自动回填。

#### 4.3 旧 `results` 批量契约（向后兼容）

```json
{
  "results": [
    {
      "node_id": "cloud-2",
      "group": "system",
      "metrics": [
        {"name": "cpu_percent", "value": 12.5, "ts": 1700000000.0}
      ],
      "payload": {"cpu_percent": 12.5}
    }
  ]
}
```

- `group` 须在 `app/constants.py GROUP_METRICS` 白名单内。
- 当 `group == "log_sentinel"` 时，聚合层优先消费 `payload.events`（统一事件列表，强制绑定已校验的 `result.node_id`）；无 `events` 时回退消费旧 `payload.rules`。
- 过渡期兼容防双写：旧 `payload.rules` 的 `source` 保持 `log:<node>:<rule_id>`，而 `dedup_key` 统一映射为 `log_sentinel:<node>:<rule_id>`，与新契约共享同一去重键。

### 7. aliyun frps 接入（历史上线记录）

aliyun 节点通过 `scripts/ingest_agent.py` 经 `POST /api/ingest` 的 `results` 契约上报 `frp_traffic`：
- `INGEST_URL` 为 base URL（不含 `/api/ingest` 后缀），脚本自动拼接路径。
- Tailscale 主机名与 `NODE_ID` 一致即自动放行并登记 `monitor_nodes`。
- 验证：`tail /var/log/frp-ingest-agent.log` 见「上报成功 (HTTP 200)」，`/api/frp?node=aliyun` 有数据。

## 止血与回滚

### 6. 密钥轮换与应急关闭

- 临时关闭上报：`/opt/monitor-panel/env` 置 `MONITOR_INGEST_ENABLED=0` 并重启（接口回到 `404`）。
- token 轮换：更新 `MONITOR_INGEST_TOKEN` → 重启主面板 → 更新各远端 agent 环境文件。
- 彻底收回公网通道：移除 nginx `location = /api/ingest` 块并执行 `nginx -t && sudo systemctl reload nginx`（同步更新 `scripts/setup_nginx_cert.sh`）。

- **生产库备份回滚**：若 `monitor.db` 受损需回滚，先 `sudo systemctl stop monitor-panel`，备份当前 `monitor.db`（及 `-wal`/`-shm`），再用临时路径演练校验通过的备份文件覆盖 `/opt/monitor-panel/data/monitor.db`，确认属主 `monitor:monitor` 后启动服务并核查 `/api/healthz`（详见「恢复验证」§5.2）。

## 恢复验证

### 5. 备份核验与恢复演练步骤

仓库内备份实现：`deploy/backup-db.sh`（使用 Python 标准库 `sqlite3.Connection.backup()` 执行 WAL 安全热备，保留 14 天）、`deploy/backup-db.service`、`deploy/backup-db.timer`（每日 03:15）。

#### 5.1 线上状态核验（人工执行）

```bash
# 1. 检查定时器与最近一次执行日志
systemctl status backup-db.timer --no-pager
systemctl list-timers backup-db.timer --no-pager
journalctl -u backup-db.service -n 20 --no-pager

# 2. 检查备份目录与最新文件大小
ls -lh /opt/monitor-panel/backups/monitor-*.db | tail -n 10
```

#### 5.2 临时路径恢复演练（不覆盖生产库）

```bash
LATEST=$(ls -1t /opt/monitor-panel/backups/monitor-*.db | head -n 1)
python3 - "$LATEST" <<'EOF'
import shutil, sqlite3, sys, tempfile
from pathlib import Path

src = Path(sys.argv[1])
with tempfile.TemporaryDirectory() as tmp:
    dst = Path(tmp) / "restore-test.db"
    shutil.copy2(src, dst)
    conn = sqlite3.connect(dst)
    print("integrity_check:", conn.execute("PRAGMA integrity_check").fetchone()[0])
    print("alerts_total:", conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0])
    print("samples_total:", conn.execute("SELECT COUNT(*) FROM samples").fetchone()[0])
    print("tables:", [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()])
    conn.close()
EOF
```

- 预期输出：`integrity_check: ok` 且 `alerts_total` / `samples_total` 合理非空。
- 若需真正回滚生产库：先 `sudo systemctl stop monitor-panel`，备份当前 `monitor.db`（及 `-wal`/`-shm`），将校验通过的备份文件覆盖到 `/opt/monitor-panel/data/monitor.db` 并确认属主 `monitor:monitor`，再 `sudo systemctl start monitor-panel` 并检查 `/api/healthz`。
