"""Догрузка библиотеки: browser-загрузка + Firecrawl scrape, слияние с manifest.

Запуск: python scripts/topup.py
Лог: scripts/topup_log.txt
"""
from __future__ import annotations

import concurrent.futures as cf
import hashlib
import json
import os
import sys
from datetime import date
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
LIB = ROOT / "library"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from topup_items import RETRY, NEW  # noqa: E402

KEYS_PATH = Path(r"C:\Users\givi5\.zcode\cli\mcp\search-engines\keys.env")
FC_KEY = ""
for line in KEYS_PATH.read_text(encoding="utf-8").splitlines():
    if line.strip().startswith("FIRECRAWL_API_KEY="):
        FC_KEY = line.split("=", 1)[1].strip()

BROWSER_UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/pdf,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9,ru;q=0.8",
}


def scrape(url: str) -> str | None:
    """Firecrawl v1 scrape → markdown. Возвращает None при неудаче."""
    try:
        r = requests.post(
            "https://api.firecrawl.dev/v2/scrape",
            json={"url": url, "formats": ["markdown"]},
            headers={"Authorization": f"Bearer {FC_KEY}"},
            timeout=90,
        )
        if r.status_code != 200:
            return None
        data = r.json().get("data") or {}
        md = data.get("markdown") or ""
        return md or None
    except Exception:  # noqa: BLE001
        return None


def fetch_item(item) -> dict:
    cluster, fname, url, title, purposes, kind, lic, note, mode = item
    folder = LIB / cluster
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / fname
    if path.exists() and path.stat().st_size > 1000:
        blob = path.read_bytes()
        return _row(cluster, path.name, url, title, purposes, lic, note,
                    "cached", len(blob), hashlib.sha256(blob).hexdigest()[:16])

    if mode == "scrape":
        md = scrape(url)
        if md:
            path.write_text(md, encoding="utf-8")
            return _row(cluster, path.name, url, title, purposes, lic, note,
                        "ok (scrape)", len(md.encode()), "")
        return _row(cluster, fname, url, title, purposes, lic, note,
                    "scrape failed", 0, "")

    # browser mode
    try:
        r = requests.get(url, headers=BROWSER_UA, timeout=45, stream=True,
                         allow_redirects=True)
        if r.status_code != 200:
            # вторая попытка — через скрейп
            md = scrape(url)
            if md:
                path.write_text(md, encoding="utf-8")
                return _row(cluster, path.name, url, title, purposes, lic, note,
                            "ok (scrape after HTTP %d)" % r.status_code,
                            len(md.encode()), "")
            return _row(cluster, fname, url, title, purposes, lic, note,
                        f"HTTP {r.status_code}", 0, "")
        size = 0
        chunks = []
        for chunk in r.iter_content(chunk_size=65536):
            size += len(chunk)
            if size > 40 * 1024 * 1024:
                return _row(cluster, fname, url, title, purposes, lic, note,
                            "too large", size, "")
            chunks.append(chunk)
        blob = b"".join(chunks)
        if kind == "pdf" and not blob[:5].startswith(b"%PDF"):
            path = folder / (fname.rsplit(".", 1)[0] + ".html")
        path.write_bytes(blob)
        return _row(cluster, path.name, url, title, purposes, lic, note,
                    "ok", len(blob), hashlib.sha256(blob).hexdigest()[:16])
    except Exception as exc:  # noqa: BLE001
        md = scrape(url)
        if md:
            path.write_text(md, encoding="utf-8")
            return _row(cluster, path.name, url, title, purposes, lic, note,
                        "ok (scrape after error)", len(md.encode()), "")
        return _row(cluster, fname, url, title, purposes, lic, note,
                    f"ERROR {type(exc).__name__}: {str(exc)[:80]}", 0, "")


def _row(cluster, file, url, title, purposes, lic, note, status, size, sha):
    return {"cluster": cluster, "file": file, "url": url, "title": title,
            "purposes": purposes, "license": lic, "note": note,
            "status": status, "bytes": size, "sha256": sha}


def merge_manifest(rows: list[dict]) -> None:
    mf = LIB / "manifest.json"
    data = json.loads(mf.read_text(encoding="utf-8"))
    items = data.get("items", [])
    by_url = {i["url"]: i for i in items}
    for row in rows:
        by_url[row["url"]] = row  # add или обновить статус
    data["items"] = list(by_url.values())
    data["count"] = len(data["items"])
    data["ok"] = sum(1 for i in data["items"] if i["status"].startswith(("ok", "cached")))
    data["generated"] = str(date.today())
    mf.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    rebuild_index(data)


def rebuild_index(data: dict) -> None:
    legend = data.get("purposes_legend", {})
    clusters = data.get("clusters", {})
    lines = ["# Библиотека материалов — указатель", "",
             f"Обновлено: {date.today()} · Всего позиций: {data['count']} · "
             f"Успешно: {data['ok']}", "",
             "## Коды продуктовых направлений", ""]
    for code, desc in legend.items():
        lines.append(f"- **{code}** — {desc}")
    lines.append("")
    for cluster, desc in clusters.items():
        rows = [i for i in data["items"] if i["cluster"] == cluster]
        if not rows:
            continue
        lines += [f"## {cluster} — {desc}", "",
                  "| Файл | Материал | Коды | Статус |", "|---|---|---|---|"]
        for r in sorted(rows, key=lambda x: x["file"]):
            lines.append(f"| {r['file']} | [{r['title']}]({r['url']}) | "
                         f"{r['purposes']} | {r['status']} |")
        lines.append("")
    (LIB / "index.md").write_text("\n".join(lines), encoding="utf-8")


def main():
    log = []
    rows = []
    with cf.ThreadPoolExecutor(max_workers=5) as pool:
        for row in pool.map(fetch_item, RETRY + NEW):
            rows.append(row)
            log.append(f"[{row['status']:>28}] {row['cluster']}/{row['file']}")
            print(log[-1], flush=True)

    merge_manifest(rows)
    mf = json.loads((LIB / "manifest.json").read_text(encoding="utf-8"))
    log.append(f"\nTOTAL in manifest: {mf['count']}, ok: {mf['ok']}")
    (Path(__file__).resolve().parent / "topup_log.txt").write_text(
        "\n".join(log), encoding="utf-8")
    print("\nsaved topup_log.txt; manifest + index rebuilt")


if __name__ == "__main__":
    main()
