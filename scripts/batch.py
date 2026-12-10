"""Пакетный сбор выдачи по спецификации JSON: спецификации → JSON-файлы + краткий текст.

Использует провайдеров funnel (per-engine правила уже внутри них):
  {"name": ..., "query": ..., "engines": ["tinyfish", ...], "max_results": 6}
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, r"C:\Users\givi5\.zcode\cli\mcp\funnel-src")

from funnel.config import load_keys  # noqa: E402
from funnel.providers.ddgs import DdgsProvider  # noqa: E402
from funnel.providers.firecrawl import FirecrawlProvider  # noqa: E402
from funnel.providers.keenable import KeenableProvider  # noqa: E402
from funnel.providers.langsearch import LangSearchProvider  # noqa: E402
from funnel.providers.serper import make_serper  # noqa: E402
from funnel.providers.tinyfish import TinyFishProvider  # noqa: E402

KEYS = load_keys(r"C:\Users\givi5\.zcode\cli\mcp\search-engines\keys.env")

MAKERS = {
    "serper": lambda: make_serper(KEYS.get("SERPER_API_KEY", "")),
    "langsearch": lambda: LangSearchProvider(KEYS.get("LANGSEARCH_API_KEY", "")),
    "tinyfish": lambda: TinyFishProvider(KEYS.get("TINYFISH_API_KEY", "")),
    "firecrawl": lambda: FirecrawlProvider(KEYS.get("FIRECRAWL_API_KEY", "")),
    "keenable": lambda: KeenableProvider(KEYS.get("KEENABLE_API_KEY", "")),
    "keenable-public": lambda: KeenableProvider(""),
    "ddgs": lambda: DdgsProvider(),
}


def to_dict(hit):
    return {
        "url": hit.url,
        "title": hit.title,
        "snippet": (hit.snippet or "")[:600],
    }


def collect(spec_path: str, out_json: str):
    spec = json.loads(Path(spec_path).read_text(encoding="utf-8"))
    collected = []
    for item in spec:
        name = item.get("name") or item["query"]
        engines = item.get("engines") or ["tinyfish", "keenable"]
        limit = int(item.get("max_results", 6))
        block = {"name": name, "query": item["query"], "engines": {}}
        for engine in engines:
            try:
                prov = MAKERS[engine]()
                hits = prov.search(item["query"], count=limit)
                block["engines"][engine] = {
                    "count": len(hits),
                    "results": [to_dict(h) for h in hits],
                }
            except Exception as exc:  # noqa: BLE001
                block["engines"][engine] = {"count": 0, "error": f"{type(exc).__name__}: {exc}"}
        collected.append(block)
        # краткий вывод по ходу
        print("=" * 4, name)
        for engine, data in block["engines"].items():
            print(f"  [{engine}] count={data.get('count')} err={data.get('error', '')[:60]}")
            for row in data.get("results", [])[:6]:
                print(f"    - {(row.get('title') or '')[:90]} | {row.get('url')}")
        sys.stdout.flush()

    Path(out_json).write_text(json.dumps(collected, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    collect(sys.argv[1], sys.argv[2])
    print("saved:", sys.argv[2])
