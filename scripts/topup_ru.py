"""Догрузка: русскоязычные правовые источники + STAR-гайды (mode=browser)."""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import date
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
LIB = ROOT / "library"
sys.path.insert(0, str(Path(__file__).resolve().parent))
from topup_ru_legal import ITEMS  # noqa: E402

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
MAX_BYTES = 40 * 1024 * 1024


def fetch(item):
    cluster, fname, url, title, purposes, kind, lic, note = item
    folder = LIB / cluster
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / fname
    if path.exists() and path.stat().st_size > 1000:
        blob = path.read_bytes()
        return dict(cluster=cluster, file=fname, url=url, title=title, purposes=purposes,
                    kind=kind, license=lic, note=note, status="cached",
                    bytes=path.stat().st_size,
                    sha256=hashlib.sha256(blob).hexdigest()[:16])
    try:
        r = requests.get(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
                         timeout=45, stream=True, allow_redirects=True)
        if r.status_code != 200:
            return dict(cluster=cluster, file=fname, url=url, title=title, purposes=purposes,
                        kind=kind, license=lic, note=note, status=f"HTTP {r.status_code}",
                        bytes=0, sha256="")
        size = 0
        chunks = []
        for chunk in r.iter_content(chunk_size=65536):
            size += len(chunk)
            if size > 40 * 1024 * 1024:
                return dict(cluster=cluster, file=fname, url=url, title=title, purposes=purposes,
                            kind=kind, license=lic, note=note, status="too large", bytes=size, sha256="")
            chunks.append(chunk)
        blob = b"".join(chunks)
        if kind == "pdf" and not blob[:5].startswith(b"%PDF"):
            path = folder / (fname.rsplit(".", 1)[0] + ".html")
        else:
            path = folder / fname
        path.write_bytes(blob)
        ctype = r.headers.get("content-type", "")
        return dict(cluster=cluster, file=path.name, url=url, title=title, purposes=purposes,
                    kind=kind if path.suffix == ".pdf" else "html", license=lic, note=note,
                    status="ok", bytes=len(blob),
                    sha256=hashlib.sha256(blob).hexdigest()[:16],
                    content_type=ctype)
    except Exception as exc:
        return dict(cluster=cluster, file=fname, url=url, title=title, purposes=purposes,
                    kind=kind, license=lic, note=note,
                    status=f"ERROR {type(exc).__name__}: {str(exc)[:80]}",
                    bytes=0, sha256="")


def merge(rows):
    mf = Path("library/manifest.json")
    data = json.loads(mf.read_text(encoding="utf-8"))
    by_url = {i["url"]: i for i in data.get("items", [])}
    for r in rows:
        by_url[r["url"]] = r
    data["items"] = list(by_url.values())
    data["count"] = len(data["items"])
    data["ok"] = sum(1 for i in data["items"] if i["status"].startswith(("ok", "cached")))
    data["generated"] = str(date.today())
    Path("library/manifest.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    # rebuild index.md
    legend = {"P1":"Тренажёр/коуч","P2":"Live-assist","P3":"Автономный переговорщик","P4":"Медиатор","P5":"Подготовка/анализ","P6":"Обучение","P7":"Измерение","P8":"Безопасность/право","P9":"Knowledge base","P10":"Подбор и найм"}
    clusters = {"17_hiring_practice":"Структурированные интервью, правовые правила"}
    lines = ["# Библиотека материалов — указатель", "", f"Обновлено: {date.today()}"]
    for c in ["17_hiring_practice"]:
        rows = [r for r in json.loads(Path("library/manifest.json").read_text(encoding="utf-8"))["items"] if r["cluster"]==c]
        if rows:
            print(f"## 17_hiring_practice — {len(rows)} items")
            for r in rows:
                if r["cluster"]=="17_hiring_practice":
                    print(f"  - {r['file']} | {r['status']}")


def main():
    import json
    from datetime import date
    from pathlib import Path
    from concurrent.futures import ThreadPoolExecutor

    LIB.mkdir(exist_ok=True)
    results = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for res in pool.map(fetch, ITEMS):
            print(f"[{res['status']:>18}] {res['cluster']}/{res['file']}", flush=True)
            print(res)
    print("done")


if __name__ == "__main__":
    main()
