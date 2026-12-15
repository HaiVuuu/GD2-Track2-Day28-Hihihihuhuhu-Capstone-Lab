"""pipeline service (28116): Bronze -> Silver -> Contract -> Gold -> Publish + luồng tài liệu -> Qdrant."""
from __future__ import annotations

import hmac
import threading
import time
from typing import Any, Callable

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, generate_latest
from pydantic import BaseModel

import config
import lake
import lineage
import steps

app = FastAPI(title="vin-day28 pipeline")
_lock = threading.Lock()  # một writer duy nhất cho Delta

STEPS_TOTAL = Counter("day28_pipeline_steps_total", "Số lần chạy bước", ["step", "outcome"])
GOLD_VERSION = Gauge("day28_pipeline_gold_version", "Phiên bản Gold đã công bố")
CDC_DELAY = Gauge("day28_pipeline_cdc_delay_seconds", "Độ trễ CDC (giây) của sự kiện mới nhất")
PUBLISHED = Gauge("day28_pipeline_published_seconds", "Số giây kể từ lần công bố Gold gần nhất")
BRONZE_HEARTBEAT = Gauge("day28_pipeline_bronze_heartbeat_seconds", "Số giây kể từ lần gọi bước bronze gần nhất")
_state = {"published_ts": 0.0, "bronze_ts": time.time()}
PUBLISHED.set_function(lambda: time.time() - _state["published_ts"] if _state["published_ts"] else float("nan"))
BRONZE_HEARTBEAT.set_function(lambda: time.time() - _state["bronze_ts"])


class StepBody(BaseModel):
    airflow_run_id: str = "manual"


def auth(request: Request) -> None:
    h = request.headers.get("authorization", "")
    tok = h[7:] if h.lower().startswith("bearer ") else ""
    if not config.PIPELINE_TOKEN or not hmac.compare_digest(tok, config.PIPELINE_TOKEN):
        raise HTTPException(401, "invalid token")


STEP_FUNCS: dict[str, tuple[Callable[[str], dict], list[str], list[str]]] = {
    # tên: (hàm, đầu vào lineage, đầu ra lineage)
    "bronze": (steps.bronze, ["kafka:vin.*"], [steps.T_BRONZE]),
    "silver": (steps.silver, [steps.T_BRONZE], [steps.T_SILVER[n] for n in ("accounts", "orders", "credit_requests")]),
    "contract": (steps.contract, [steps.T_SILVER["accounts"], steps.T_SILVER["orders"], steps.T_SILVER["credit_requests"]], ["contracts"]),
    "gold": (steps.gold, [steps.T_SILVER["accounts"], steps.T_SILVER["orders"], steps.T_SILVER["credit_requests"]], [steps.T_FACTS, steps.T_REGION]),
    "publish": (steps.publish, [steps.T_FACTS], ["postgres:serving.account_features", "manifests/latest.json"]),
    "docs_bronze": (steps.docs_bronze, ["file:docs.json"], [steps.T_DOCS_BRONZE]),
    "docs_silver": (steps.docs_silver, [steps.T_DOCS_BRONZE], [steps.T_SILVER["documents"]]),
    "docs_contract": (steps.docs_contract, [steps.T_SILVER["documents"]], ["contracts"]),
    "docs_embed": (steps.docs_embed, [steps.T_SILVER["documents"]], ["qdrant:docs"]),
}


def _row_count(step: str, res: dict) -> int | None:
    r = res.get("rows", res.get("total", res.get("checks")))
    return sum(r.values()) if isinstance(r, dict) else r


@app.on_event("startup")
def startup() -> None:
    try:
        lake.ensure_bucket()
        m = lake.get_json("manifests/latest.json")
        if m:
            GOLD_VERSION.set(m["gold_version"])
            CDC_DELAY.set(m.get("cdc_delay_seconds", 0))
            _state["published_ts"] = m.get("published_ts", 0.0)
    except Exception:  # noqa: BLE001 - MinIO chưa sẵn sàng: /health vẫn trả ok, bước sẽ báo lỗi rõ
        pass


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.post("/steps/{step}", dependencies=[Depends(auth)])
def run_step(step: str, body: StepBody | None = None) -> Any:
    if step not in STEP_FUNCS:
        raise HTTPException(404, f"bước lạ: {step}")
    run_id = (body.airflow_run_id if body else "manual")
    fn, ins, outs = STEP_FUNCS[step]
    if step == "bronze":
        _state["bronze_ts"] = time.time()
    with _lock:
        lineage.emit(step, "START", run_id, inputs=ins, outputs=outs)
        try:
            res = fn(run_id)
        except steps.ContractViolation as e:
            lineage.emit(step, "FAIL", run_id, inputs=ins, outputs=outs, error=str(e))
            STEPS_TOTAL.labels(step, "contract_violation").inc()
            return JSONResponse(status_code=422, content={"message": str(e), "failed": e.failed, "report": e.report_key})
        except steps.StepError as e:
            lineage.emit(step, "FAIL", run_id, inputs=ins, outputs=outs, error=str(e))
            STEPS_TOTAL.labels(step, "precondition").inc()
            raise HTTPException(409, str(e))
        except Exception as e:  # noqa: BLE001
            lineage.emit(step, "FAIL", run_id, inputs=ins, outputs=outs, error=repr(e)[:500])
            STEPS_TOTAL.labels(step, "error").inc()
            raise HTTPException(500, f"{type(e).__name__}: {e}")
        lineage.emit(step, "COMPLETE", run_id, inputs=ins, outputs=outs, row_count=_row_count(step, res))
        STEPS_TOTAL.labels(step, "ok").inc()
        if step == "publish":
            GOLD_VERSION.set(res["gold_version"])
            CDC_DELAY.set(res["cdc_delay_seconds"])
            _state["published_ts"] = res["published_ts"]
        return res


def _published_version() -> int:
    m = lake.get_json("manifests/latest.json")
    if not m:
        raise HTTPException(404, "chưa có phiên bản Gold nào được công bố")
    return int(m["gold_version"])


@app.get("/publication", dependencies=[Depends(auth)])
def publication() -> dict:
    m = lake.get_json("manifests/latest.json")
    if not m:
        raise HTTPException(404, "chưa có phiên bản Gold nào được công bố")
    return m


@app.get("/facts/{account_id}", dependencies=[Depends(auth)])
def facts(account_id: str) -> dict:
    v = _published_version()
    t = lake.read(steps.T_FACTS, v)
    for r in (t.to_pylist() if t else []):
        if r["account_id"] == account_id:
            return {**r, "gold_version": v}
    raise HTTPException(404, f"không có {account_id} trong Gold v{v}")


@app.get("/gold/region_summary", dependencies=[Depends(auth)])
def region_summary() -> dict:
    v = _published_version()
    t = lake.read(steps.T_REGION, v)
    return {"gold_version": v, "rows": t.to_pylist() if t else []}


@app.get("/tables", dependencies=[Depends(auth)])
def tables() -> dict:
    names = [steps.T_BRONZE, steps.T_QUAR_CDC, steps.T_QUAR_CONTRACT, steps.T_DOCS_BRONZE, *steps.T_SILVER.values(),
             steps.T_FACTS, steps.T_REGION]
    out = {}
    for n in names:
        v = lake.version(n)
        out[n] = {"version": v, "rows": lake.rows(n) if v is not None else 0}
    return out


@app.get("/lineage/events", dependencies=[Depends(auth)])
def lineage_events(limit: int = 20) -> dict:
    ev = lineage.latest(max(1, min(limit, 200)))
    return {"count": len(ev), "events": ev}


@app.get("/metrics")
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
