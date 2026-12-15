"""Gọi pipeline qua HTTP. 422 (vi phạm contract) -> AirflowFailException = fail KHÔNG retry."""
import os

import requests
from airflow.exceptions import AirflowFailException

PIPELINE_URL = os.environ.get("PIPELINE_URL", "http://pipeline:8000")
TOKEN = os.environ.get("PIPELINE_TOKEN", "")


def call_step(step: str, **context) -> dict:
    run_id = context.get("run_id", "manual")
    r = requests.post(f"{PIPELINE_URL}/steps/{step}", json={"airflow_run_id": run_id},
                      headers={"Authorization": f"Bearer {TOKEN}"}, timeout=600)
    if r.status_code == 422:
        raise AirflowFailException(f"contract vi phạm ở bước {step}: {r.text[:1500]}")
    r.raise_for_status()
    return r.json()
