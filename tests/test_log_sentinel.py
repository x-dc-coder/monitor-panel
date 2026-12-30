"""日志哨兵 ingest 契约：独立分组、亮灯、恢复、维护窗口不清除。"""
from app import constants, db
from app.collectors.base import CollectorResult
from app.services.aggregator import Aggregator

_TS = 1_700_000_000.0


def _ingest(agg: Aggregator, node_id: str, rules: list[dict], firing: int) -> None:
    result = CollectorResult(node_id=node_id, group=constants.GROUP_LOG_SENTINEL)
    result.add("firing_count", firing, _TS)
    result.payload = {"rules": rules}
    agg._ingest_blocking(result, _TS)


def test_log_sentinel_whitelist():
    assert constants.is_valid_metric(constants.GROUP_LOG_SENTINEL, "firing_count") is True
    assert constants.is_valid_metric(constants.GROUP_LOG_SENTINEL, "cpu_percent") is False
    assert constants.GROUP_LOG_SENTINEL in constants.METRIC_GROUPS


def test_firing_then_ok_then_suppressed(client):
    agg = Aggregator()
    _ingest(agg, "dc-pi", [
        {"id": "r1-model-gateway", "state": "firing", "level": "crit",
         "summary": "服务 model-gateway 近期出现错误日志"},
        {"id": "r6-sshd-auth", "state": "ok", "summary": "SSH 认证失败 0 次"},
    ], firing=1)

    rows = db.get_alerts(limit=20, unresolved_only=True)
    matched = [r for r in rows if r["source"] == "log:dc-pi:r1-model-gateway"]
    assert len(matched) == 1
    assert matched[0]["level"] == "crit"
    assert matched[0]["message"].startswith("[dc-pi] ")
    assert not any(r["source"] == "log:dc-pi:r6-sshd-auth" for r in rows)

    conn = db._cursor()
    with db._lock:
        sample = conn.execute(
            "SELECT metric_group, metric_name, value FROM samples WHERE node_id=?",
            ("dc-pi",),
        ).fetchall()
    assert any(r["metric_group"] == "log_sentinel" and r["metric_name"] == "firing_count" for r in sample)
    assert not any(r["metric_name"] == "cpu_percent" and r["metric_group"] == "log_sentinel" for r in sample)

    _ingest(agg, "dc-pi", [
        {"id": "r1-model-gateway", "state": "ok"},
    ], firing=0)
    left = db.get_alerts(limit=20, unresolved_only=True)
    assert not any(r["source"] == "log:dc-pi:r1-model-gateway" for r in left)

    _ingest(agg, "dc-pi", [
        {"id": "r1-model-gateway", "state": "firing", "level": "crit",
         "summary": "再次出错"},
    ], firing=1)
    _ingest(agg, "dc-pi", [
        {"id": "r1-model-gateway", "state": "suppressed"},
    ], firing=0)
    held = db.get_alerts(limit=20, unresolved_only=True)
    assert any(r["source"] == "log:dc-pi:r1-model-gateway" for r in held)
