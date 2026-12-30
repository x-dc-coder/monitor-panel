"""issue #16 回归测试：TaiShan 退役、主动扫描止血、告警四态与统一事件契约。"""
from __future__ import annotations

import asyncio
import json
import sqlite3
import time

from app import config, constants, db
from app.collectors.base import CollectorResult
from app.collectors.services import ServicesCollector
from app.services.aggregator import Aggregator


def _run(coro):
    return asyncio.run(coro)


# ================= 1. TaiShan 退役与老库残留清理 =================

def test_taishan_removed_from_constants_and_api(client):
    assert not hasattr(constants, "GROUP_TAISHAN")
    assert "taishan" not in constants.METRIC_GROUPS
    assert not hasattr(config, "TAISHAN_STALE_S")
    assert not hasattr(config, "TAISHAN_WATCHDOG_INTERVAL_S")
    assert client.get("/api/taishan").status_code == 404

    ov = client.get("/api/overview").json()["data"]
    assert "taishan" not in ov


def test_legacy_db_migration_backfills_and_resolves_taishan(tmp_path):
    """老库只有旧 6 列 alerts + 旧 taishan_snapshot：迁移零破坏且自动清理残留告警。"""
    db_file = tmp_path / "legacy.db"
    raw = sqlite3.connect(str(db_file))
    raw.executescript("""
        CREATE TABLE alerts (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          ts REAL NOT NULL,
          level TEXT NOT NULL,
          source TEXT NOT NULL,
          message TEXT NOT NULL,
          resolved INTEGER DEFAULT 0
        );
        CREATE TABLE taishan_snapshot (
          node_id TEXT PRIMARY KEY,
          payload TEXT NOT NULL,
          updated_ts REAL NOT NULL
        );
        INSERT INTO taishan_snapshot VALUES ('dc-pi', '{"state":"all_failed"}', 1000.0);
        INSERT INTO alerts(ts, level, source, message, resolved) VALUES
          (1000.0, 'warn', 'taishan:stale', 'dc-pi 停报', 0),
          (1001.0, 'crit', 'taishan:proxy', '节点失效', 0),
          (1002.0, 'warn', 'disk:/', '磁盘高', 0),
          (1003.0, 'info', 'cert:a', '已恢复', 1);
    """)
    raw.commit()
    raw.close()

    db.close()
    db.init_db(db_file)

    rows = {r["source"]: r for r in db.get_alerts(limit=20)}
    # 残留 TaiShan 告警自动 resolved
    assert rows["taishan:stale"]["state"] == "resolved"
    assert rows["taishan:stale"]["resolved"] == 1
    assert rows["taishan:proxy"]["state"] == "resolved"
    assert rows["taishan:proxy"]["resolved"] == 1
    # 非 TaiShan 历史行正确回填 state 与 dedup_key
    assert rows["disk:/"]["state"] == "active"
    assert rows["disk:/"]["resolved"] == 0
    assert rows["disk:/"]["dedup_key"] == "disk:/"
    assert rows["disk:/"]["schema_version"] == 1
    assert rows["cert:a"]["state"] == "resolved"
    assert rows["cert:a"]["resolved"] == 1
    assert rows["cert:a"]["dedup_key"] == "cert:a"

    # 不强制 DROP 旧表
    conn = db._cursor()
    tbl = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='taishan_snapshot'"
    ).fetchone()
    assert tbl is not None

    # 幂等重跑
    db.init_db(db_file)
    assert db.count_unresolved_alerts() == 1
    db.close()


# ================= 2. 主动扫描开关默认关闭止血 =================

def test_services_active_and_lan_scan_disabled_by_default():
    assert config.SERVICES_ACTIVE_SCAN_ENABLED is False
    assert config.SERVICES_SCAN_LAN_DEVICES is False


def test_services_default_no_range_scan_and_no_lan_devices(tmp_path, monkeypatch):
    db.close()
    db.init_db(tmp_path / "svc.db")
    db.upsert_devices("cloud-1", [
        {"device_id": "ts-lan", "name": "dc-pi", "tailscale_ip": "100.64.0.2",
         "online": True},
        {"device_id": "ts-pub", "name": "cloud-2", "tailscale_ip": "124.221.190.237",
         "online": True},
    ])
    scope_file = tmp_path / "scope.json"
    scope_file.write_text(json.dumps({
        "servers": {
            "ext": {"host": "1.2.3.4", "public_tcp": ["443", "8443"]},
            "lan": {"host": "100.64.0.2", "public_tcp": ["22"]},
        }
    }), encoding="utf-8")

    monkeypatch.setattr(config, "SERVICES_ACTIVE_SCAN_ENABLED", False)
    monkeypatch.setattr(config, "SERVICES_SCAN_LAN_DEVICES", False)
    monkeypatch.setattr(config, "SERVICES_EXTRA_PORTS", {
        "local": [8000, 5432],
        "124.221.190.237": [22, 443],
    })
    monkeypatch.setattr(config, "SERVICES_SCOPE_FILE", str(scope_file))

    col = ServicesCollector(mock=False)
    targets = col._targets()
    target_ips = {t["tailscale_ip"] for t in targets}
    assert "127.0.0.1" in target_ips
    assert "124.221.190.237" in target_ips
    assert "1.2.3.4" in target_ips
    assert "100.64.0.2" not in target_ips  # Tailscale LAN 默认不扫

    registered = {
        ("local", 12345): {"source": "manual", "enabled": 1},
        ("local", 12346): {"source": "manual", "enabled": 0},
        ("local", 15555): {"source": "auto", "enabled": 1},
    }
    local_ports = col._ports_for(
        {"device_id": "local", "device_name": "localhost", "tailscale_ip": "127.0.0.1"},
        registered,
    )
    assert set(local_ports) == {8000, 5432, 12345}
    assert not any(10000 <= p <= 19999 and p not in (12345,) for p in local_ports)
    assert col._ports_for(
        {"device_id": "public:1.2.3.4", "device_name": "1.2.3.4", "tailscale_ip": "1.2.3.4"},
        {},
    ) == [443, 8443]
    db.close()


def test_services_scan_switches_can_be_reenabled(tmp_path, monkeypatch):
    db.close()
    db.init_db(tmp_path / "svc2.db")
    db.upsert_devices("cloud-1", [
        {"device_id": "ts-lan", "name": "dc-pi", "tailscale_ip": "100.64.0.2",
         "online": True},
    ])
    monkeypatch.setattr(config, "SERVICES_ACTIVE_SCAN_ENABLED", True)
    monkeypatch.setattr(config, "SERVICES_SCAN_LAN_DEVICES", True)
    monkeypatch.setattr(config, "SERVICES_EXTRA_PORTS", {})
    monkeypatch.setattr(config, "SERVICES_SCAN_BATCH", 4)

    col = ServicesCollector(mock=False)
    target_ips = {t["tailscale_ip"] for t in col._targets()}
    assert "100.64.0.2" in target_ips
    ports = col._ports_for(
        {"device_id": "local", "device_name": "localhost", "tailscale_ip": "127.0.0.1"},
        {},
    )
    assert ports == [10000, 10001, 10002, 10003]
    db.close()


def test_permanent_closed_auto_service_does_not_reinsert_alert(tmp_path):
    db.close()
    db.init_db(tmp_path / "svc3.db")
    agg = Aggregator()
    now = time.time()
    stale = now - config.SERVICES_PRUNE_CLOSED_S - 120
    r = CollectorResult(node_id="cloud-1", group=constants.GROUP_SERVICES)
    r.payload = {"services": [{
        "device_id": "dev-a", "device_name": "a", "tailscale_ip": "100.64.0.9",
        "port": 10088, "protocol": "tcp", "auto_name": "ghost",
        "status": "closed", "missing_rounds": 10, "source": "auto",
        "first_seen_ts": stale - 3600, "last_seen_ts": stale, "updated_ts": now,
    }]}
    _run(agg.ingest(r))
    assert db.get_alerts(limit=10) == []
    assert db.get_services() == []
    db.close()


# ================= 3. 告警四态生命周期与 TTL 过期 =================

def test_alert_four_states_dedup_and_ttl_expiry(tmp_path):
    db.close()
    db.init_db(tmp_path / "alerts.db")
    now = 1_700_000_000.0

    # firing 首次创建 active
    assert db.apply_alert_event(
        source="log_sentinel", node_id="dc-pi", rule_id="r7-fw",
        state="firing", level="crit", summary="[dc-pi] 防火墙拒绝",
        ts=now, ttl_sec=60, evidence="UFW BLOCK 1",
    ) is True
    # 重复 firing：同 dedup_key 刷新字段不插新行
    assert db.apply_alert_event(
        source="log_sentinel", node_id="dc-pi", rule_id="r7-fw",
        state="firing", level="warn", summary="[dc-pi] 防火墙拒绝更新",
        ts=now + 10, ttl_sec=120, evidence="UFW BLOCK 2",
    ) is False
    # suppressed：不新建、不清除
    assert db.apply_alert_event(
        source="log_sentinel", node_id="dc-pi", rule_id="r7-fw",
        state="suppressed", ts=now + 20,
    ) is False
    assert db.apply_alert_event(
        source="log_sentinel", node_id="dc-pi", rule_id="r8-new",
        state="suppressed", summary="[dc-pi] 维护中", ts=now + 20,
    ) is False

    rows = db.get_alerts(limit=10)
    assert len(rows) == 1
    row = rows[0]
    assert row["dedup_key"] == "log_sentinel:dc-pi:r7-fw"
    assert row["state"] == "active"
    assert row["resolved"] == 0
    assert row["level"] == "warn"
    assert row["message"] == "[dc-pi] 防火墙拒绝更新"
    assert row["evidence"] == "UFW BLOCK 2"
    assert row["expires_at"] == now + 130

    # cleanup：TTL 到期后流转为 expired 且 resolved=1
    res = db.cleanup(now=now + 200)
    assert res["expired"] == 1
    assert db.count_unresolved_alerts() == 0
    after = db.get_alerts(limit=10)[0]
    assert after["state"] == "expired"
    assert after["resolved"] == 1

    # ok 只关闭同 dedup_key 的 active 告警
    db.apply_alert_event(
        source="log_sentinel", node_id="dc-pi", rule_id="r9-ok",
        state="firing", level="crit", summary="[dc-pi] 测试恢复", ts=now + 300,
    )
    assert db.apply_alert_event(
        source="log_sentinel", node_id="dc-pi", rule_id="r9-ok",
        state="ok", ts=now + 310,
    ) is True
    r9 = [r for r in db.get_alerts(limit=10) if r["rule_id"] == "r9-ok"][0]
    assert r9["state"] == "resolved"
    assert r9["resolved"] == 1
    db.close()


# ================= 4. /api/ingest 统一事件契约与旧 results 兼容 =================

def test_ingest_top_level_events_contract(client, monkeypatch):
    monkeypatch.setattr(config, "INGEST_ENABLED", True)
    monkeypatch.setattr(config, "INGEST_TOKEN", "evt-token")
    db.upsert_devices("cloud-1", [
        {"device_id": "ts-pi", "name": "dc-pi", "tailscale_ip": "100.64.0.9",
         "online": True},
    ])
    headers = {"Authorization": "Bearer evt-token"}

    # firing
    r = client.post("/api/ingest", headers=headers, json={
        "schema_version": 1,
        "events": [{
            "schema_version": 1,
            "event_id": "evt-1",
            "source": "log_sentinel",
            "node_id": "dc-pi",
            "rule_id": "r7-firewall-deny",
            "observed_at": "2026-12-30T03:00:00Z",
            "severity": "crit",
            "state": "firing",
            "summary": "防火墙连续拒绝",
            "ttl_sec": 900,
            "labels": {"iface": "eth0"},
            "evidence": "UFW BLOCK SRC=10.0.0.5",
        }],
    })
    assert r.status_code == 200, r.text
    assert r.json()["data"] == {"accepted": 1, "schema_version": 1}

    # 节点自动注册并刷新心跳
    nodes = {n["id"]: n for n in db.get_nodes()}
    assert "dc-pi" in nodes and nodes["dc-pi"]["last_seen_ts"] is not None

    # 同规则再次 firing 仅刷新不插新行
    r2 = client.post("/api/ingest", headers=headers, json={
        "schema_version": 1,
        "events": [{
            "schema_version": 1,
            "event_id": "evt-2",
            "source": "log_sentinel",
            "node_id": "dc-pi",
            "rule_id": "r7-firewall-deny",
            "observed_at": "2026-12-30T03:05:00Z",
            "severity": "crit",
            "state": "firing",
            "summary": "防火墙持续拒绝",
            "ttl_sec": 900,
            "labels": {},
            "evidence": "UFW BLOCK SRC=10.0.0.6",
        }],
    })
    assert r2.status_code == 200
    active = [a for a in db.get_alerts(limit=20, unresolved_only=True)
              if a["dedup_key"] == "log_sentinel:dc-pi:r7-firewall-deny"]
    assert len(active) == 1
    assert active[0]["evidence"] == "UFW BLOCK SRC=10.0.0.6"

    # 错误 schema_version / 非法 state / 未注册节点 -> 400
    assert client.post("/api/ingest", headers=headers, json={
        "schema_version": 2, "events": [],
    }).status_code == 400
    assert client.post("/api/ingest", headers=headers, json={
        "schema_version": 1,
        "events": [{
            "schema_version": 1, "source": "log_sentinel", "node_id": "dc-pi",
            "rule_id": "r1", "state": "unknown",
        }],
    }).status_code == 400
    assert client.post("/api/ingest", headers=headers, json={
        "schema_version": 1,
        "events": [{
            "schema_version": 1, "source": "log_sentinel", "node_id": "unregistered-x",
            "rule_id": "r1", "state": "firing",
        }],
    }).status_code == 400

    # ok 恢复
    r3 = client.post("/api/ingest", headers=headers, json={
        "schema_version": 1,
        "events": [{
            "schema_version": 1,
            "source": "log_sentinel",
            "node_id": "dc-pi",
            "rule_id": "r7-firewall-deny",
            "state": "ok",
            "summary": "已恢复",
        }],
    })
    assert r3.status_code == 200
    left = [a for a in db.get_alerts(limit=20, unresolved_only=True)
            if a["dedup_key"] == "log_sentinel:dc-pi:r7-firewall-deny"]
    assert left == []


def test_ingest_log_sentinel_events_and_rules_dedup_compat(client, monkeypatch):
    """results 中 log_sentinel 优先消费 payload.events，并与旧 payload.rules 共享去重键。"""
    monkeypatch.setattr(config, "INGEST_ENABLED", True)
    monkeypatch.setattr(config, "INGEST_TOKEN", "compat-token")
    db.seed_nodes([{"id": "dc-pi", "name": "dc-pi", "role": "secondary"}])
    headers = {"Authorization": "Bearer compat-token"}

    # 先以旧 rules 上报 firing
    r1 = client.post("/api/ingest", headers=headers, json={
        "results": [{
            "node_id": "dc-pi",
            "group": "log_sentinel",
            "metrics": [{"name": "firing_count", "value": 1}],
            "payload": {
                "rules": [{"id": "r7-fw", "state": "firing", "level": "warn",
                           "summary": "旧格式告警"}],
            },
        }],
    })
    assert r1.status_code == 200

    # 再以 results 内 payload.events 上报同一 rule（且同时携带 rules，应优先消费 events）
    r2 = client.post("/api/ingest", headers=headers, json={
        "results": [{
            "node_id": "dc-pi",
            "group": "log_sentinel",
            "metrics": [{"name": "firing_count", "value": 1}],
            "payload": {
                "events": [{
                    "schema_version": 1,
                    "source": "log_sentinel",
                    "node_id": "spoofed-node",  # 必须被强制覆盖为 result.node_id
                    "rule_id": "r7-fw",
                    "severity": "crit",
                    "state": "firing",
                    "summary": "新格式告警",
                    "evidence": "new-ev",
                }],
                "rules": [{"id": "r7-fw", "state": "ok"}],  # 有 events 时忽略 rules
            },
        }],
    })
    assert r2.status_code == 200

    active = [a for a in db.get_alerts(limit=20, unresolved_only=True)
              if a["dedup_key"] == "log_sentinel:dc-pi:r7-fw"]
    assert len(active) == 1
    assert active[0]["level"] == "crit"
    assert active[0]["evidence"] == "new-ev"
    assert active[0]["message"] == "[dc-pi] 新格式告警"
    # 确保没有伪造节点写入
    assert not any(a.get("node_id") == "spoofed-node" for a in db.get_alerts(limit=20))
