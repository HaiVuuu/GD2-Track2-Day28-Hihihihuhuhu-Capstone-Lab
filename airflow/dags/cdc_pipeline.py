"""DAG CDC: mỗi phút. bronze -> short_circuit -> silver -> contract (retries=0) -> gold -> publish."""
from datetime import datetime, timedelta

from airflow import DAG
from airflow.operators.python import PythonOperator, ShortCircuitOperator

from _common import call_step

with DAG(
    dag_id="cdc_pipeline",
    start_date=datetime(2026, 11, 1),
    schedule="* * * * *",
    catchup=False,
    max_active_runs=1,
    default_args={"retries": 2, "retry_delay": timedelta(seconds=10)},
    tags=["day28", "cdc"],
) as dag:
    cdc_to_bronze = PythonOperator(task_id="cdc_to_bronze", python_callable=call_step, op_args=["bronze"])
    changed = ShortCircuitOperator(
        task_id="has_changes",
        python_callable=lambda ti, **_: bool((ti.xcom_pull(task_ids="cdc_to_bronze") or {}).get("changed")),
    )
    bronze_to_silver = PythonOperator(task_id="bronze_to_silver", python_callable=call_step, op_args=["silver"])
    contract_check = PythonOperator(task_id="contract_check", python_callable=call_step, op_args=["contract"], retries=0)
    silver_to_gold = PythonOperator(task_id="silver_to_gold", python_callable=call_step, op_args=["gold"])
    publish = PythonOperator(task_id="publish", python_callable=call_step, op_args=["publish"])

    cdc_to_bronze >> changed >> bronze_to_silver >> contract_check >> silver_to_gold >> publish
