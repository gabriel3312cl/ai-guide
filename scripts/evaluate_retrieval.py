#!/usr/bin/env python3
"""Mide la recuperación del índice.

`retrieval_cases.json` comprueba que la sección esperada aparezca en el top 5.
`retrieval_cases_passages.json` es más exigente: preguntas en español cuya respuesta
está dentro de un fragmento en inglés; acierta solo el fragmento que contiene `expected_text`.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from ai_guide_mcp.config import get_settings
from ai_guide_mcp.store import LibraryStore


FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
# Umbral mínimo de recall@5 por conjunto; el conjunto de pasajes es difícil a propósito.
SUITES = {"retrieval_cases.json": 1.0, "retrieval_cases_passages.json": 0.7}


def evaluate(store: LibraryStore, cases: list[dict], mode: str | None) -> tuple[float, float]:
    reciprocal_ranks: list[float] = []
    for case in cases:
        response = store.search(
            case["query"],
            limit=5,
            mode=mode or case.get("mode", "hybrid"),
            corpora=case.get("corpora"),
            book_ids=case.get("book_ids"),
        )
        expected = set(case["expected_section_ids"])
        text = case.get("expected_text")
        rank = next(
            (
                index
                for index, result in enumerate(response["results"], start=1)
                if result["section_id"] in expected and (text is None or text in result["content"])
            ),
            None,
        )
        reciprocal_ranks.append(1 / rank if rank else 0.0)
        print(f"{'PASS' if rank else 'FAIL'} rank={rank or '-'} query={case['query']}")
    hits = sum(1 for value in reciprocal_ranks if value)
    return hits / len(cases), sum(reciprocal_ranks) / len(cases)


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else None
    store = LibraryStore(get_settings())
    failed = False
    summary = []
    for name, threshold in SUITES.items():
        cases = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
        recall, mrr = evaluate(store, cases, mode)
        summary.append(f"{name}: recall@5={recall:.3f} mrr={mrr:.3f} cases={len(cases)} (mínimo {threshold})")
        failed = failed or recall < threshold
    print("\n".join(summary))
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
