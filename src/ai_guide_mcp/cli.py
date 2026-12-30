from __future__ import annotations

import argparse
import json

from .config import get_settings
from .store import LibraryStore, build_database


def main() -> None:
    parser = argparse.ArgumentParser(description="Build and inspect the AI guide vector library")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("build", help="rebuild the vector database atomically")
    subparsers.add_parser("status", help="show index health and freshness")
    search = subparsers.add_parser("search", help="run a local search")
    search.add_argument("query")
    search.add_argument("--mode", choices=["hybrid", "vector", "lexical"], default="hybrid")
    search.add_argument("--limit", type=int, default=5)
    search.add_argument("--corpus", action="append", dest="corpora")
    search.add_argument("--book", action="append", dest="book_ids")
    search.add_argument("--no-rerank", action="store_false", dest="rerank")
    args = parser.parse_args()

    settings = get_settings()
    if args.command == "build":
        result = build_database(settings)
    else:
        store = LibraryStore(settings)
        if args.command == "status":
            result = store.status()
        else:
            result = store.search(args.query, args.limit, args.mode, args.corpora, args.book_ids, args.rerank)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

