"""DAG tài liệu: mỗi 10 phút. docs_bronze -> short_circuit -> docs_silver -> docs_contract (retries=0) -> docs_embed."""
from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.python import PythonOperator, ShortCircuitOperator

from _common import call_step

with DAG(
    dag_id="docs_pipeline",
    start_date=datetime(2026, 11, 1),
    schedule="*/10 * * * *",
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 2, "retry_delay": timedelta(seconds=15)},
    tags=["day28", "docs"],
) as dag:
    docs_bronze = PythonOperator(task_id="docs_bronze", python_callable=call_step, op_args=["docs_bronze"])
    changed = ShortCircuitOperator(
        task_id="has_changes",
        python_callable=lambda ti, **_: bool((ti.xcom_pull(task_ids="docs_bronze") or {}).get("changed")),
    )
    docs_silver = PythonOperator(task_id="docs_silver", python_callable=call_step, op_args=["docs_silver"])
    docs_contract = PythonOperator(task_id="docs_contract", python_callable=call_step, op_args=["docs_contract"], retries=0)
    docs_embed = PythonOperator(task_id="docs_embed", python_callable=call_step, op_args=["docs_embed"])

    docs_bronze >> changed >> docs_silver >> docs_contract >> docs_embed
