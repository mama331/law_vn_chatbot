"""Run in the Airflow Python environment to inspect the actual deployed DAG."""
import json
import runpy

dag = runpy.run_path("/opt/airflow/dags/vbpl_business_ingestion.py")["dag"]
report = {"dag_id": dag.dag_id, "schedule": dag.schedule, "catchup": dag.catchup,
          "max_active_runs": dag.max_active_runs, "timezone": str(dag.timezone),
          "tasks": [{"task_id": task.task_id, "upstream": sorted(task.upstream_task_ids),
                     "trigger_rule": str(task.trigger_rule), "retries": task.retries,
                     "retry_delay_seconds": task.retry_delay.total_seconds(),
                     "exponential_backoff": task.retry_exponential_backoff,
                     "execution_timeout_seconds": task.execution_timeout.total_seconds()}
                    for task in dag.tasks]}
assert report["schedule"] is None
assert report["max_active_runs"] == 1
assert len(report["tasks"]) == 8
assert len(next(task for task in report["tasks"] if task["task_id"] == "finalize_run")["upstream"]) == 7
print(json.dumps(report, ensure_ascii=False))
