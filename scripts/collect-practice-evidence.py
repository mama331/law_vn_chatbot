"""Collect safe, reproducible evidence without printing credentials or full environment."""
import argparse
import json
import subprocess
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen
from zoneinfo import ZoneInfo


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--docker", default="docker")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]

    def command(*arguments):
        result = subprocess.run([args.docker, *arguments], cwd=root, text=True,
                                encoding="utf-8", errors="replace", capture_output=True, timeout=60)
        return {"exit_code": result.returncode, "stdout": result.stdout.strip()}

    evidence = {"collected_at": datetime.now(ZoneInfo("Asia/Bangkok")).isoformat(),
                "docker": command("version", "--format", "{{.Server.Version}}"),
                "services": command("compose", "ps", "-a", "--format", "json"),
                "migration": command("compose", "exec", "-T", "api", "alembic", "check"),
                "dag_import_errors": command("compose", "exec", "-T", "airflow-scheduler",
                                             "airflow", "dags", "list-import-errors", "-o", "json"),
                "dag_tasks": command("compose", "exec", "-T", "airflow-scheduler", "airflow", "tasks",
                                     "states-for-dag-run", "vbpl_business_ingestion",
                                     "practice-bootstrap-20261127", "-o", "json"),
                "dag_runs": command("compose", "exec", "-T", "airflow-scheduler", "airflow", "dags",
                                    "list-runs", "vbpl_business_ingestion", "-o", "json"),
                "ingestion": command("compose", "exec", "-T", "api", "python", "-c",
                    "import json; from sqlalchemy import select; "
                    "from be_chatbot_core.corpus.database import CorpusDB,ingestion_runs; "
                    "db=CorpusDB(); c=db.engine.connect(); "
                    "print(json.dumps([dict(r) for r in c.execute(select(ingestion_runs.c.airflow_run_id,"
                    "ingestion_runs.c.status,ingestion_runs.c.error)).mappings()])); c.close()"),
                "http": {}}
    for endpoint in ("/health", "/ready", "/corpus/status"):
        try:
            with urlopen(f"http://127.0.0.1:8000{endpoint}", timeout=10) as response:
                evidence["http"][endpoint] = {"status": response.status, "body": json.load(response)}
        except HTTPError as exc:
            evidence["http"][endpoint] = {"status": exc.code, "body": json.loads(exc.read())}
    path = root / "reports/practice-evidence.json"
    path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print(path)


if __name__ == "__main__":
    main()
