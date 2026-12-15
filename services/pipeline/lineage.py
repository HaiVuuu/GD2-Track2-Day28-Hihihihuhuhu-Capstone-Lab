"""OpenLineage RunEvent (START/COMPLETE/FAIL) ghi vào lake bucket: lineage/YYYYMMDD/*.json"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

import lake

PRODUCER = "https://vin-day28/pipeline"
SCHEMA_URL = "https://openlineage.io/spec/1-0-5/OpenLineage.json#/definitions/RunEvent"


def emit(step: str, state: str, run_id: str, *, inputs: list[str] | None = None,
         outputs: list[str] | None = None, row_count: int | None = None, error: str | None = None) -> dict:
    now = datetime.now(timezone.utc)
    out_ds = []
    for name in outputs or []:
        d: dict = {"namespace": "vin-day28", "name": name}
        if row_count is not None:
            d["outputFacets"] = {"outputStatistics": {"_producer": PRODUCER, "_schemaURL": SCHEMA_URL, "rowCount": row_count}}
        out_ds.append(d)
    event = {
        "eventType": state,
        "eventTime": now.isoformat(),
        "producer": PRODUCER,
        "schemaURL": SCHEMA_URL,
        "run": {"runId": str(uuid.uuid4()), "facets": {"airflow": {"airflow_run_id": run_id}}},
        "job": {"namespace": "vin-day28", "name": f"pipeline.{step}"},
        "inputs": [{"namespace": "vin-day28", "name": n} for n in inputs or []],
        "outputs": out_ds,
    }
    if error:
        event["run"]["facets"]["errorMessage"] = {"message": error}
    key = f"lineage/{now.strftime('%Y%m%d')}/{now.strftime('%H%M%S%f')}-{step}-{state}.json"
    lake.put_json(key, event)
    return event


def latest(limit: int) -> list[dict]:
    keys: list[str] = []
    # lấy các ngày mới nhất trước
    days = sorted({k.split("/")[1] for k in lake.list_keys("lineage/")}, reverse=True)
    for day in days:
        keys = keys + lake.list_keys(f"lineage/{day}/")[::-1]
        if len(keys) >= limit:
            break
    events = []
    for k in keys[:limit]:
        e = lake.get_json(k)
        if e:
            events.append(e)
    return events
