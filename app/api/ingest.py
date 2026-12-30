"""POST /api/ingest：远端 agent 上报（已上线，nginx 豁免 Basic Auth + Bearer token 鉴权）。

- nginx 对 `location = /api/ingest` 已 `auth_basic off`（浏览器 Basic Auth 豁免），
  防护全部落在本接口的应用层 Bearer token
- agent 调用方式：`Authorization: Bearer $MONITOR_INGEST_TOKEN`，
  token 与启用开关均配置于 /opt/monitor-panel/env（见 .env.example ingest 节）
- token 比较用 hmac.compare_digest（常量时间，抗时序侧信道）
- 支持双契约（向后兼容）：
  (a) 统一事件契约：`{"schema_version": 1, "events": [...]}`
  (b) 旧指标批量契约：`{"results": [...]}`（其中 `group == "log_sentinel"`
      优先消费 `payload.events`，无则回退 `payload.rules`）
- INGEST_ENABLED=0 时返回 404（未显式启用时保持不可发现），启用后无/错 token 返回 401
"""
from __future__ import annotations

import hmac
import logging

from fastapi import APIRouter, Depends, Header, HTTPException

from app import config, db
from app.api import get_aggregator, ok

log = logging.getLogger(__name__)
router = APIRouter()


def _bearer(authorization: str | None = Header(None)) -> None:
    """应用层 token 校验（nginx Basic Auth 豁免后的唯一防线）。"""
    if not config.INGEST_ENABLED:
        return
    # 空 token 会使 expected="Bearer " 匹配空 Bearer 头，必须先拒绝
    if not config.INGEST_TOKEN:
        raise HTTPException(
            status_code=401,
            detail="ingest token not configured",
            headers={"WWW-Authenticate": "Bearer"})
    expected = f"Bearer {config.INGEST_TOKEN}"
    if not hmac.compare_digest(authorization or "", expected):
        raise HTTPException(
            status_code=401,
            detail="invalid token",
            headers={"WWW-Authenticate": "Bearer"})


def _validate_node_ids(node_ids: list[str], known_ids: set[str],
                       known_names: set[str]) -> None:
    """批前校验：注册语义 = "入 tailnet 即注册"（monitor_nodes 或 devices 表任一命中）。"""
    unknown_nodes = sorted({nid for nid in node_ids
                            if nid not in known_ids and nid not in known_names})
    if unknown_nodes:
        raise HTTPException(
            status_code=400,
            detail=(f"unknown node_id: {', '.join(unknown_nodes)}"
                    "（加入 tailnet 或登记 MONITOR_NODES）；"
                    f"registered: {', '.join(sorted(known_ids))}"),
        )


@router.post("/ingest", dependencies=[Depends(_bearer)],
             include_in_schema=False)
async def ingest(body: dict):
    if not config.INGEST_ENABLED:
        raise HTTPException(status_code=404, detail="ingest not enabled")
    if not isinstance(body, dict):
        raise HTTPException(
            status_code=400,
            detail="expected {schema_version: 1, events: [...]} or {results: [...]}")

    agg = get_aggregator()
    known_ids = {n["id"] for n in db.get_nodes()}
    known_names = {d["name"] for d in db.get_devices() if d.get("name")}

    # (a) 新顶层统一事件契约：{schema_version: 1, events: [...]}
    if "events" in body:
        ver = body.get("schema_version")
        if isinstance(ver, bool) or ver != 1:
            raise HTTPException(
                status_code=400,
                detail="unsupported schema_version (expected 1)")
        raw_events = body.get("events")
        if not isinstance(raw_events, list):
            raise HTTPException(status_code=400, detail="expected events list")

        from app.services.aggregator import normalize_alert_event
        valid_events: list[dict] = []
        for idx, raw in enumerate(raw_events):
            ev = normalize_alert_event(raw)
            if ev is None:
                raise HTTPException(
                    status_code=400,
                    detail=f"invalid event at index {idx} "
                           "(require schema_version=1, source, node_id, rule_id, "
                           "state in firing|ok|suppressed)")
            valid_events.append(ev)

        _validate_node_ids([ev["node_id"] for ev in valid_events],
                           known_ids, known_names)
        touched_nodes = sorted({ev["node_id"] for ev in valid_events})
        for nid in touched_nodes:
            if nid not in known_ids:
                db.auto_register_node(nid)
        accepted = await agg.ingest_events(valid_events)
        for nid in touched_nodes:
            db.touch_node(nid)
        log.info("ingest: %d event(s) accepted", accepted)
        return ok({"accepted": accepted, "schema_version": 1})

    # (b) 旧批量指标契约：{results: [...]}
    results = body.get("results")
    if not isinstance(results, list):
        raise HTTPException(
            status_code=400,
            detail="expected {schema_version: 1, events: [...]} or {results: [...]}")

    valid_items: list[dict] = []
    for item in results:
        if not isinstance(item, dict) or "node_id" not in item or "group" not in item:
            continue
        valid_items.append(item)

    _validate_node_ids([str(item["node_id"]) for item in valid_items],
                       known_ids, known_names)

    n = 0
    for item in valid_items:
        from app.collectors.base import CollectorResult
        node_id = str(item["node_id"])
        if node_id not in known_ids:
            # tailnet 成员首次上报 → 自动登记（下次轮询 foot-node 即可见）
            db.auto_register_node(node_id)
        r = CollectorResult(node_id=node_id, group=item["group"])
        for m in item.get("metrics", []):
            r.add(m["name"], m["value"], m.get("ts"))
        if item.get("payload"):
            r.payload = item["payload"]
        await agg.ingest(r)
        # 聚合成功后刷新心跳：失败不得谎报节点在线
        db.touch_node(node_id)
        n += 1
    log.info("ingest: %d result(s) from remote node", n)
    return ok({"accepted": n})
