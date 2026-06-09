from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

from ..config.retrieval import load_retrieval_settings
from ..retrieval import QdrantRetriever


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Evaluate VBPL retrieval with simple expected-string checks.")
    parser.add_argument(
        "--retrieval-config",
        default="config/retrieval.yaml",
        help="Path to retrieval YAML config. Default: config/retrieval.yaml",
    )
    parser.add_argument(
        "--eval-config",
        default="config/retrieval_eval.yaml",
        help="Path to eval YAML config. Default: config/retrieval_eval.yaml",
    )
    return parser


def main() -> None:
    load_dotenv()
    args = build_parser().parse_args()
    retrieval_settings = load_retrieval_settings(Path(args.retrieval_config))
    eval_config = load_eval_config(Path(args.eval_config))
    top_k = int(eval_config.get("top_k", retrieval_settings.top_k))
    retrieval_settings.top_k = top_k

    retriever = QdrantRetriever(retrieval_settings)
    cases = eval_config.get("cases", [])
    passed = 0

    for case in cases:
        query = str(case["query"])
        expected_any = [str(item) for item in case.get("expected_any", [])]
        results = retriever.search(query, top_k=top_k)
        haystack = "\n".join(str(result.payload) for result in results)
        ok = not expected_any or any(expected in haystack for expected in expected_any)
        passed += int(ok)

        status = "PASS" if ok else "FAIL"
        print(f"\n[{status}] {case.get('name', query)}")
        print(f"query: {query}")
        if expected_any:
            print(f"expected_any: {expected_any}")
        for index, result in enumerate(results[:3], start=1):
            payload = result.payload
            print(
                f"  {index}. score={result.score:.4f} "
                f"doc={payload.get('document_title', '')} "
                f"article={payload.get('article', '')}"
            )

    total = len(cases)
    print(f"\nResult: {passed}/{total} passed")
    if passed != total:
        raise SystemExit(1)


def load_eval_config(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as file:
        return yaml.safe_load(file) or {}


if __name__ == "__main__":
    main()
