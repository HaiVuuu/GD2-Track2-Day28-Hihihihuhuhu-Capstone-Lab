"""Truy cập Delta trên MinIO (S3) + đối tượng JSON (manifest, lineage, contract)."""
from __future__ import annotations

import io
import json
from datetime import datetime, timezone
from typing import Any

import pyarrow as pa
from deltalake import DeltaTable, write_deltalake
from minio import Minio

import config

_client: Minio | None = None


def storage_options() -> dict[str, str]:
    return {
        "AWS_ENDPOINT_URL": f"http://{config.MINIO_ENDPOINT}",
        "AWS_ACCESS_KEY_ID": config.MINIO_ACCESS_KEY,
        "AWS_SECRET_ACCESS_KEY": config.MINIO_SECRET_KEY,
        "AWS_REGION": "us-east-1",
        "AWS_ALLOW_HTTP": "true",
        "AWS_S3_ALLOW_UNSAFE_RENAME": "true",  # một writer duy nhất (max_active_runs=1, khóa trong app)
    }


def uri(table: str) -> str:
    return f"s3://{config.BUCKET}/{table}"


def minio() -> Minio:
    global _client
    if _client is None:
        _client = Minio(config.MINIO_ENDPOINT, access_key=config.MINIO_ACCESS_KEY,
                        secret_key=config.MINIO_SECRET_KEY, secure=False)
    return _client


def ensure_bucket() -> None:
    c = minio()
    if not c.bucket_exists(config.BUCKET):
        c.make_bucket(config.BUCKET)


def table_exists(table: str) -> bool:
    return DeltaTable.is_deltatable(uri(table), storage_options=storage_options())


def open_table(table: str, version: int | None = None) -> DeltaTable | None:
    if not table_exists(table):
        return None
    return DeltaTable(uri(table), storage_options=storage_options(), version=version)


def read(table: str, version: int | None = None) -> pa.Table | None:
    dt = open_table(table, version)
    return dt.to_pyarrow_table() if dt else None


def write(table: str, data: pa.Table, mode: str = "overwrite") -> int:
    """Ghi Delta, trả về version mới nhất sau khi ghi."""
    kw: dict[str, Any] = {}
    if mode == "overwrite":
        kw["schema_mode"] = "overwrite"
    write_deltalake(uri(table), data, mode=mode, storage_options=storage_options(), **kw)
    return DeltaTable(uri(table), storage_options=storage_options()).version()


def version(table: str) -> int | None:
    dt = open_table(table)
    return dt.version() if dt else None


def rows(table: str) -> int:
    t = read(table)
    return t.num_rows if t is not None else 0


# ---- đối tượng JSON ----
def put_json(key: str, obj: Any) -> None:
    raw = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
    minio().put_object(config.BUCKET, key, io.BytesIO(raw), len(raw), content_type="application/json")


def get_json(key: str) -> Any | None:
    try:
        r = minio().get_object(config.BUCKET, key)
        try:
            return json.loads(r.read().decode("utf-8"))
        finally:
            r.close()
            r.release_conn()
    except Exception:  # noqa: BLE001 - không tồn tại
        return None


def list_keys(prefix: str) -> list[str]:
    return sorted(o.object_name for o in minio().list_objects(config.BUCKET, prefix=prefix, recursive=True))


def now_ms() -> int:
    return int(datetime.now(timezone.utc).timestamp() * 1000)
