"""Các bước pipeline. Mọi bước idempotent; trạng thái chỉ nằm trong Delta/MinIO (+ serving ở Postgres)."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import duckdb
import httpx
import psycopg
import pyarrow as pa
import yaml
from confluent_kafka import Consumer, KafkaException, TopicPartition

import config
import lake

CONTRACT = yaml.safe_load((Path(__file__).parent / "contract.yaml").read_text(encoding="utf-8"))

T_BRONZE = "bronze/cdc"
T_QUAR_CDC = "quarantine/cdc"
T_QUAR_CONTRACT = "quarantine/contract"
T_DOCS_BRONZE = "bronze/documents"
T_SILVER = {n: f"silver/{n}" for n in ("accounts", "orders", "credit_requests", "documents")}
T_FACTS, T_REGION = "gold/account_facts", "gold/region_summary"
VALID_OPS = {"c", "u", "d", "r"}

BRONZE_SCHEMA = pa.schema([
    ("topic", pa.string()), ("partition", pa.int32()), ("offset_id", pa.int64()), ("key_id", pa.string()),
    ("op", pa.string()), ("after_json", pa.string()), ("source_ms", pa.int64()), ("ingested_ms", pa.int64()),
])
QUAR_CDC_SCHEMA = pa.schema([
    ("topic", pa.string()), ("offset_id", pa.int64()), ("reason", pa.string()), ("raw", pa.string()), ("ingested_ms", pa.int64()),
])
QUAR_CONTRACT_SCHEMA = pa.schema([
    ("run_id", pa.string()), ("dataset", pa.string()), ("check_name", pa.string()), ("row_id", pa.string()), ("quarantined_ms", pa.int64()),
])
DOCS_BRONZE_SCHEMA = pa.schema([
    ("seq", pa.int64()), ("doc_id", pa.string()), ("rev_hash", pa.string()), ("doc_json", pa.string()), ("ingested_ms", pa.int64()),
])


class ContractViolation(Exception):
    def __init__(self, failed: list[dict], report_key: str):
        super().__init__(f"{len(failed)} kiểm tra hợp đồng dữ liệu bị vi phạm")
        self.failed, self.report_key = failed, report_key


class StepError(Exception):
    """Lỗi điều kiện (vd. thiếu bảng đầu vào) -> HTTP 409."""


def _con() -> duckdb.DuckDBPyConnection:
    return duckdb.connect(":memory:")


# ============================================================ BRONZE
def _stored_offsets() -> dict[str, int]:
    out: dict[str, int] = {}
    for tbl in (T_BRONZE, T_QUAR_CDC):
        t = lake.read(tbl)
        if t is None or t.num_rows == 0:
            continue
        con = _con()
        con.register("t", t)
        for topic, mx in con.execute("SELECT topic, max(offset_id) FROM t GROUP BY topic").fetchall():
            out[topic] = max(out.get(topic, -1), int(mx))
    return out


def bronze(run_id: str) -> dict:
    stored = _stored_offsets()
    consumer = Consumer({"bootstrap.servers": config.KAFKA_BOOTSTRAP, "group.id": "pipeline-bronze",
                         "enable.auto.commit": False, "session.timeout.ms": 10000})
    good: list[dict] = []
    bad: list[dict] = []
    now = lake.now_ms()
    try:
        md = consumer.list_topics(timeout=10)
        for table, topic in config.TOPICS.items():
            if topic not in md.topics or md.topics[topic].error is not None:
                continue
            tp = TopicPartition(topic, 0)
            low, high = consumer.get_watermark_offsets(tp, timeout=10)
            start = max(stored.get(topic, -1) + 1, low)
            if start >= high:
                continue
            consumer.assign([TopicPartition(topic, 0, start)])
            n = 0
            deadline = datetime.now().timestamp() + config.KAFKA_TIMEOUT_S
            while n < config.KAFKA_MAX_MESSAGES and datetime.now().timestamp() < deadline:
                msg = consumer.poll(1.0)
                if msg is None:
                    continue
                if msg.error():
                    raise KafkaException(msg.error())
                n += 1
                _classify(msg, table, topic, now, good, bad)
                if msg.offset() >= high - 1:
                    break
    finally:
        consumer.close()

    if bad:
        lake.write(T_QUAR_CDC, pa.Table.from_pylist(bad, schema=QUAR_CDC_SCHEMA), mode="append")
    if not good:
        return {"changed": False, "rows": 0, "quarantined": len(bad)}
    good.sort(key=lambda r: (r["topic"], r["offset_id"]))
    lake.write(T_BRONZE, pa.Table.from_pylist(good, schema=BRONZE_SCHEMA), mode="append")
    return {"changed": True, "rows": len(good), "quarantined": len(bad)}


def _classify(msg: Any, table: str, topic: str, now: int, good: list[dict], bad: list[dict]) -> None:
    raw_val = msg.value()
    if raw_val is None:  # tombstone: bỏ qua (không ghi bronze, không phải lỗi)
        return
    raw = raw_val.decode("utf-8", "replace")
    off = msg.offset()

    def reject(reason: str) -> None:
        bad.append({"topic": topic, "offset_id": off, "reason": reason, "raw": raw[:2000], "ingested_ms": now})

    try:
        key = json.loads(msg.key().decode("utf-8")) if msg.key() else {}
        env = json.loads(raw)
    except Exception:  # noqa: BLE001
        return reject("json_invalid")
    key_id = key.get("id") if isinstance(key, dict) else None
    if not isinstance(key_id, str) or not re.fullmatch(rf"{config.ID_PREFIX[table]}-\d+", key_id):
        return reject("key_invalid")
    op = env.get("op") if isinstance(env, dict) else None
    if op not in VALID_OPS:
        return reject("op_invalid")
    after = env.get("after")
    if op != "d" and not isinstance(after, dict):
        return reject("after_missing")
    src = env.get("source") or {}
    good.append({
        "topic": topic, "partition": 0, "offset_id": off, "key_id": key_id, "op": op,
        "after_json": json.dumps(after, ensure_ascii=False) if after else None,
        "source_ms": int(src.get("ts_ms") or env.get("ts_ms") or now), "ingested_ms": now,
    })


# ============================================================ SILVER
_SILVER_SQL = {
    "accounts": """
        SELECT key_id AS id,
               json_extract_string(after_json,'$.display_name') AS display_name,
               json_extract_string(after_json,'$.region') AS region,
               json_extract_string(after_json,'$.segment') AS segment,
               json_extract_string(after_json,'$.status') AS status,
               CAST(json_extract_string(after_json,'$.credit_vnd') AS BIGINT) AS credit_vnd,
               json_extract_string(after_json,'$.updated_at') AS updated_at
        FROM latest ORDER BY id""",
    "orders": """
        SELECT key_id AS id,
               json_extract_string(after_json,'$.account_id') AS account_id,
               CAST(json_extract_string(after_json,'$.amount_vnd') AS BIGINT) AS amount_vnd,
               json_extract_string(after_json,'$.status') AS status,
               json_extract_string(after_json,'$.updated_at') AS updated_at
        FROM latest ORDER BY id""",
    "credit_requests": """
        SELECT key_id AS id,
               json_extract_string(after_json,'$.account_id') AS account_id,
               CAST(json_extract_string(after_json,'$.requested_vnd') AS BIGINT) AS requested_vnd,
               json_extract_string(after_json,'$.reason') AS reason,
               json_extract_string(after_json,'$.status') AS status,
               json_extract_string(after_json,'$.idempotency_key') AS idempotency_key,
               json_extract_string(after_json,'$.updated_at') AS updated_at
        FROM latest ORDER BY id""",
}


def silver(run_id: str) -> dict:
    b = lake.read(T_BRONZE)
    if b is None:
        raise StepError("bronze/cdc chưa có dữ liệu")
    con = _con()
    con.register("bronze_t", b)
    counts: dict[str, int] = {}
    for table, topic in config.TOPICS.items():
        con.execute(f"""
            CREATE OR REPLACE TEMP VIEW latest AS
            SELECT * FROM (
              SELECT key_id, op, after_json,
                     row_number() OVER (PARTITION BY key_id ORDER BY offset_id DESC) AS rn
              FROM bronze_t WHERE topic = '{topic}')
            WHERE rn = 1 AND op <> 'd'""")
        res = con.execute(_SILVER_SQL[table]).fetch_arrow_table()
        lake.write(T_SILVER[table], res)
        counts[table] = res.num_rows
    return {"changed": True, "rows": counts}


# ============================================================ CONTRACT
def _run_contract(datasets: list[str], run_id: str, loaders: dict[str, pa.Table]) -> dict:
    con = _con()
    for name, tbl in loaders.items():
        con.register(f"silver_{name}", tbl)
    failed: list[dict] = []
    total = 0
    quarantine_rows: list[dict] = []
    now = lake.now_ms()
    for ds in datasets:
        for chk in CONTRACT["datasets"][ds]["checks"]:
            total += 1
            rows = con.execute(chk["sql"]).fetchall()
            if rows:
                ids = [str(r[0]) for r in rows]
                failed.append({"dataset": ds, "check": chk["name"], "violations": len(rows), "sample": ids[:10]})
                for rid in ids[:50]:
                    quarantine_rows.append({"run_id": run_id, "dataset": ds, "check_name": chk["name"],
                                            "row_id": rid, "quarantined_ms": now})
    day = datetime.now(timezone.utc).strftime("%Y%m%d")
    report_key = f"contracts/{day}/{datetime.now(timezone.utc).strftime('%H%M%S%f')}-{'-'.join(datasets)}.json"
    lake.put_json(report_key, {"run_id": run_id, "datasets": datasets, "checks": total, "failed": failed,
                               "ok": not failed, "at": datetime.now(timezone.utc).isoformat()})
    if failed:
        lake.write(T_QUAR_CONTRACT, pa.Table.from_pylist(quarantine_rows, schema=QUAR_CONTRACT_SCHEMA), mode="append")
        raise ContractViolation(failed, report_key)
    return {"ok": True, "checks": total, "report": report_key, "changed": True}


def contract(run_id: str) -> dict:
    tables = {}
    for n in ("accounts", "orders", "credit_requests"):
        t = lake.read(T_SILVER[n])
        if t is None:
            raise StepError(f"{T_SILVER[n]} chưa có")
        tables[n] = t
    return _run_contract(["accounts", "orders", "credit_requests"], run_id, tables)


# ============================================================ GOLD
_FACTS_SQL = f"""
    SELECT a.id AS account_id, a.display_name, a.region, a.segment, a.credit_vnd,
           CAST(COALESCE(o.n, 0) AS BIGINT) AS confirmed_orders,
           CAST(COALESCE(o.total, 0) AS BIGINT) AS confirmed_total_vnd,
           CAST(COALESCE(r.n, 0) AS BIGINT) AS open_requests
    FROM silver_accounts a
    LEFT JOIN (SELECT account_id, count(*) AS n, sum(amount_vnd) AS total FROM silver_orders
               WHERE status IN {config.CONFIRMED_STATUSES} GROUP BY account_id) o ON o.account_id = a.id
    LEFT JOIN (SELECT account_id, count(*) AS n FROM silver_credit_requests
               WHERE status = 'submitted' GROUP BY account_id) r ON r.account_id = a.id
    ORDER BY a.id"""
_REGION_SQL = """
    SELECT region, CAST(count(*) AS BIGINT) AS account_count,
           CAST(sum(confirmed_total_vnd) AS BIGINT) AS confirmed_total_vnd,
           CAST(sum(credit_vnd) AS BIGINT) AS total_credit_vnd
    FROM facts GROUP BY region ORDER BY region"""


def gold(run_id: str) -> dict:
    con = _con()
    for n in ("accounts", "orders", "credit_requests"):
        t = lake.read(T_SILVER[n])
        if t is None:
            raise StepError(f"{T_SILVER[n]} chưa có")
        con.register(f"silver_{n}", t)
    facts = con.execute(_FACTS_SQL).fetch_arrow_table()
    con.register("facts", facts)
    region = con.execute(_REGION_SQL).fetch_arrow_table()

    old = lake.read(T_FACTS)
    unchanged = old is not None and old.to_pylist() == facts.to_pylist()
    if not unchanged:  # chỉ tạo version mới khi nội dung thật sự đổi
        lake.write(T_FACTS, facts)
        lake.write(T_REGION, region)
    return {"changed": not unchanged, "gold_version": lake.version(T_FACTS), "rows": facts.num_rows}


# ============================================================ PUBLISH
def _cdc_delay_seconds() -> float:
    b = lake.read(T_BRONZE)
    if b is None or b.num_rows == 0:
        return 0.0
    con = _con()
    con.register("b", b)
    row = con.execute("SELECT ingested_ms - source_ms FROM b ORDER BY ingested_ms DESC, offset_id DESC LIMIT 1").fetchone()
    return max(0.0, (row[0] or 0) / 1000.0)


def publish(run_id: str) -> dict:
    v = lake.version(T_FACTS)
    if v is None:
        raise StepError("gold/account_facts chưa có")
    facts = lake.read(T_FACTS, v).to_pylist()
    ids = [r["account_id"] for r in facts]
    with psycopg.connect(config.SERVING_DB_URL) as conn:  # một transaction
        with conn.cursor() as cur:
            cur.executemany(
                """INSERT INTO serving.account_features
                   (account_id, display_name, region, segment, credit_vnd, confirmed_orders,
                    confirmed_total_vnd, open_requests, gold_version, published_at)
                   VALUES (%(account_id)s,%(display_name)s,%(region)s,%(segment)s,%(credit_vnd)s,%(confirmed_orders)s,
                           %(confirmed_total_vnd)s,%(open_requests)s,%(v)s, now())
                   ON CONFLICT (account_id) DO UPDATE SET
                     display_name=EXCLUDED.display_name, region=EXCLUDED.region, segment=EXCLUDED.segment,
                     credit_vnd=EXCLUDED.credit_vnd, confirmed_orders=EXCLUDED.confirmed_orders,
                     confirmed_total_vnd=EXCLUDED.confirmed_total_vnd, open_requests=EXCLUDED.open_requests,
                     gold_version=EXCLUDED.gold_version, published_at=now()""",
                [{**r, "v": v} for r in facts])
            cur.execute("DELETE FROM serving.account_features WHERE NOT (account_id = ANY(%s))", (ids,))
    delay = _cdc_delay_seconds()
    manifest = {"gold_version": v, "published_at": datetime.now(timezone.utc).isoformat(),
                "published_ts": datetime.now(timezone.utc).timestamp(), "cdc_delay_seconds": delay, "accounts": len(ids)}
    lake.put_json("manifests/latest.json", manifest)
    return {"changed": True, **manifest}


# ============================================================ TÀI LIỆU -> QDRANT
def docs_bronze(run_id: str) -> dict:
    src = json.loads(Path(config.DOCS_PATH).read_text(encoding="utf-8"))
    existing = lake.read(T_DOCS_BRONZE)
    seen: set[tuple[str, str]] = set()
    seq = 0
    if existing is not None and existing.num_rows:
        seen = {(r["doc_id"], r["rev_hash"]) for r in existing.to_pylist()}
        seq = max(r["seq"] for r in existing.to_pylist())
    new, now = [], lake.now_ms()
    for d in sorted(src, key=lambda x: x.get("id", "")):
        raw = json.dumps(d, ensure_ascii=False, sort_keys=True)
        h = hashlib.sha256(raw.encode()).hexdigest()
        did = str(d.get("id", ""))
        if (did, h) not in seen:
            seq += 1
            new.append({"seq": seq, "doc_id": did, "rev_hash": h, "doc_json": raw, "ingested_ms": now})
    if not new:
        return {"changed": False, "rows": 0}
    lake.write(T_DOCS_BRONZE, pa.Table.from_pylist(new, schema=DOCS_BRONZE_SCHEMA), mode="append")
    return {"changed": True, "rows": len(new)}


def docs_silver(run_id: str) -> dict:
    b = lake.read(T_DOCS_BRONZE)
    if b is None:
        raise StepError("bronze/documents chưa có")
    con = _con()
    con.register("b", b)
    res = con.execute("""
        SELECT doc_id AS id, json_extract_string(doc_json,'$.title') AS title,
               json_extract_string(doc_json,'$.category') AS category,
               json_extract_string(doc_json,'$.min_role') AS min_role,
               json_extract_string(doc_json,'$.content') AS content, rev_hash
        FROM (SELECT *, row_number() OVER (PARTITION BY doc_id ORDER BY seq DESC) rn FROM b) WHERE rn = 1
        ORDER BY id""").fetch_arrow_table()
    lake.write(T_SILVER["documents"], res)
    return {"changed": True, "rows": res.num_rows}


def docs_contract(run_id: str) -> dict:
    t = lake.read(T_SILVER["documents"])
    if t is None:
        raise StepError("silver/documents chưa có")
    return _run_contract(["documents"], run_id, {"documents": t})


def _qh() -> dict[str, str]:
    return {"api-key": config.QDRANT_API_KEY, "Content-Type": "application/json"}


def _point_id(doc_id: str) -> int:
    return int.from_bytes(hashlib.sha1(doc_id.encode()).digest()[:8], "big") & 0x7FFFFFFFFFFFFFFF


def _ensure_collection(c: httpx.Client) -> None:
    r = c.get(f"{config.QDRANT_URL}/collections/{config.QDRANT_COLLECTION}", headers=_qh())
    if r.status_code == 404:
        c.put(f"{config.QDRANT_URL}/collections/{config.QDRANT_COLLECTION}", headers=_qh(),
              json={"vectors": {"size": config.EMBED_DIM, "distance": "Cosine"}}).raise_for_status()
    else:
        r.raise_for_status()
    for field in ("doc_id", "category", "min_role"):
        c.put(f"{config.QDRANT_URL}/collections/{config.QDRANT_COLLECTION}/index?wait=true", headers=_qh(),
              json={"field_name": field, "field_schema": "keyword"}).raise_for_status()


def _embed(c: httpx.Client, texts: list[str]) -> list[list[float]]:
    r = c.post(f"{config.LITELLM_URL}/v1/embeddings", headers={"Authorization": f"Bearer {config.LITELLM_KEY}"},
               json={"model": "embed", "input": texts})
    r.raise_for_status()
    vecs = [d["embedding"] for d in sorted(r.json()["data"], key=lambda d: d["index"])]
    for v in vecs:
        if len(v) != config.EMBED_DIM:
            raise StepError(f"embedding {len(v)} chiều, cần {config.EMBED_DIM}")
    return vecs


def docs_embed(run_id: str) -> dict:
    t = lake.read(T_SILVER["documents"])
    if t is None:
        raise StepError("silver/documents chưa có")
    docs = t.to_pylist()
    base = f"{config.QDRANT_URL}/collections/{config.QDRANT_COLLECTION}"
    with httpx.Client(timeout=120) as c:
        _ensure_collection(c)
        existing: dict[int, str] = {}
        offset: Any = None
        while True:  # lấy các point hiện có (id + rev_hash)
            body: dict[str, Any] = {"limit": 256, "with_payload": ["rev_hash"], "with_vector": False}
            if offset is not None:
                body["offset"] = offset
            res = c.post(f"{base}/points/scroll", headers=_qh(), json=body)
            res.raise_for_status()
            data = res.json()["result"]
            for p in data["points"]:
                existing[p["id"]] = (p.get("payload") or {}).get("rev_hash", "")
            offset = data.get("next_page_offset")
            if offset is None:
                break
        todo = [d for d in docs if existing.get(_point_id(d["id"])) != d["rev_hash"]]
        for i in range(0, len(todo), 16):
            batch = todo[i:i + 16]
            vecs = _embed(c, [f"{d['title']}\n{d['content']}" for d in batch])
            points = [{"id": _point_id(d["id"]), "vector": v,
                       "payload": {"doc_id": d["id"], "title": d["title"], "category": d["category"],
                                   "min_role": d["min_role"], "content": d["content"], "rev_hash": d["rev_hash"]}}
                      for d, v in zip(batch, vecs)]
            c.put(f"{base}/points?wait=true", headers=_qh(), json={"points": points}).raise_for_status()
        keep = {_point_id(d["id"]) for d in docs}
        stale = [pid for pid in existing if pid not in keep]
        if stale:
            c.post(f"{base}/points/delete?wait=true", headers=_qh(), json={"points": stale}).raise_for_status()
    return {"changed": bool(todo or stale), "embedded": len(todo), "deleted": len(stale), "total": len(docs)}
