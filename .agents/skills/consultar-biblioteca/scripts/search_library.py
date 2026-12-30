#!/usr/bin/env python3
"""Search extracted library sections and return inspectable snippets."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("terms", nargs="+", help="words or quoted phrases")
    parser.add_argument("--all", action="store_true", help="require every term")
    parser.add_argument("--limit", type=int, default=12)
    parser.add_argument("--context", type=int, default=150, help="characters around the first match")
    args = parser.parse_args()

    root = Path(__file__).resolve().parents[4]
    catalog_path = root / "knowledge" / "catalogo.json"
    if not catalog_path.exists():
        raise SystemExit("knowledge/catalogo.json is missing; run scripts/build_library.py")
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))["books"]
    terms = [term.casefold() for term in args.terms]
    results = []
    for book in catalog:
        for section in book["sections"]:
            path = root / "knowledge" / section["path"]
            text = path.read_text(encoding="utf-8", errors="replace")
            folded = text.casefold()
            counts = [folded.count(term) for term in terms]
            matches = all(counts) if args.all else any(counts)
            if not matches:
                continue
            first_positions = [folded.find(term) for term in terms if term in folded]
            first = min(first_positions) if first_positions else 0
            start = max(0, first - args.context)
            end = min(len(text), first + max(map(len, terms)) + args.context)
            snippet = re.sub(r"\s+", " ", text[start:end]).strip()
            results.append({
                "score": sum(counts),
                "book": book["title"],
                "section": section["title"],
                "section_id": section["id"],
                "path": str(path),
                "counts": dict(zip(args.terms, counts)),
                "snippet": snippet,
            })
    results.sort(key=lambda item: (-item["score"], item["book"], item["section_id"]))
    print(json.dumps(results[: args.limit], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
