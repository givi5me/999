# -*- coding: utf-8 -*-
"""Add recovered RU-legal/STAR files (from scripts/_ru_run.txt) to manifest.json and index.md.

Run from repo root: python scripts/sync_ru_to_manifest.py
Idempotent: skips entries already present in the manifest.
"""
import json, re, hashlib, os

ok_items = [
    dict(cluster="17_hiring_practice", file="tk-rf-art64.md",
         url="https://www.consultant.ru/document/cons_doc_LAW_61801/",
         title="ТК РФ ст. 64 — запрет дискриминации при заключении трудового договора (КонсультантПлюс)",
         purposes="P10,P8", kind="html", license="КонсультантПлюс, открытый текст",
         note="Запрет дискриминации при найме; что нельзя спрашивать кандидата по закону РФ", status="ok"),
    dict(cluster="17_hiring_practice", file="gosuslugi-hiring-rules.md",
         url="https://www.gosuslugi.ru/600055/1/form",
         title="Госуслуги: Приём на работу — пошаговая инструкция для работодателя",
         purposes="P10,P6,P8", kind="html", license="Госуслуги, открыто",
         note="Официальная пошаговая процедура оформления (РФ)", status="ok"),
    dict(cluster="17_hiring_practice", file="greenhouse-structured-hiring-blueprint.pdf",
         url="https://cdn.prod.website-files.com/66bf84e70c6fc57dbbe0187e/6a739e9113ff6a87a262c08c_UK_Structured%20hiring%20101_Blueprint_07_22_26_compressed.pdf",
         title="Greenhouse: Structured Hiring 101 Blueprint (PDF)",
         purposes="P10,P5,P6", kind="pdf", license="Greenhouse, открытый гайд",
         note="Полный блюпринт: от intake до scorecard", status="ok"),
    dict(cluster="17_hiring_practice", file="behavioral-anchor-rating-scales.md",
         url="https://www.ncbi.nlm.nih.gov/books/NBK99693/",
         title="NIH: Behaviorally Anchored Rating Scales (BARS) — методика",
         purposes="P10,P7,P9", kind="html", license="NCBI Bookshelf, открыто",
         note="Как строить поведенческие якоря для scorecard", status="ok"),
    dict(cluster="17_hiring_practice", file="structured-interview-scorecard-template.md",
         url="https://www.aihr.com/blog/interview-scorecard/",
         title="AIHR: Interview Scorecard Template + примеры",
         purposes="P10,P5,P9", kind="html", license="открытая статья",
         note="Шаблон скоркарда с поведенческими якорями", status="ok"),
    dict(cluster="17_hiring_practice", file="competency-based-interview-shb.md",
         url="https://www.scribd.com/document/382004478/Competency-Based-Interviewing-Guide",
         title="Competency-Based Interviewing Guide (Scribd, preview)",
         purposes="P10,P6", kind="html", license="preview доступен",
         note="Руководство по компетентностному интервью (превью)", status="ok"),
]

fail_items = [
    dict(cluster="17_hiring_practice", file="fz152-personal-data.md",
         url="https://www.consultant.ru/document/cons_doc_LAW_15230/",
         title="ФЗ-152 «О персональных данных» (обработка при найме)",
         purposes="P10,P8", kind="scrape", license="КонсультантПлюс",
         note="Согласие на обработку ПДн кандидата (РФ)", status="HTTP 404"),
    dict(cluster="17_hiring_practice", file="tk-rf-art25.md",
         url="https://www.consultant.ru/document/cons_doc_LAW_61801/",
         title="ТК РФ ст. 25 — основания и порядок заключения трудового договора",
         purposes="P10,P8", kind="scrape", license="КонсультантПлюс",
         note="Порядок заключения, обязательные условия (РФ)", status="HTTP 404"),
    dict(cluster="17_hiring_practice", file="tk-rf-art70.md",
         url="https://www.consultant.ru/document/cons_doc_LAW_61801/",
         title="ТК РФ ст. 70 — испытательный срок при приёме на работу",
         purposes="P10,P8", kind="scrape", license="КонсультантПлюс",
         note="Условия и сроки испытательного срока (РФ)", status="HTTP 404"),
    dict(cluster="17_hiring_practice", file="star-method-guide.md",
         url="https://www.indeed.com/career-advice/interviewing/star-method-interview",
         title="Indeed: STAR Method for Behavioral Interviewing",
         purposes="P10,P6,P9", kind="browser", license="открытая статья",
         note="Классика: Situation-Task-Action-Result для поведенческих вопросов", status="HTTP 403"),
    dict(cluster="17_hiring_practice", file="shrm-structured-interview-guide.md",
         url="https://www.shrm.org/resourcesandtools/tools-and-samples/interview-questions/pages/structuredinterviewguide.aspx",
         title="SHRM: Structured Interview Guide (шаблоны, шкалы оценки)",
         purposes="P10,P6,P8", kind="browser", license="SHRM, открыто",
         note="Профессиональный стандарт США: структура + шкалы", status="HTTP 404"),
    dict(cluster="17_hiring_practice", file="star-interview-questions-catalog.md",
         url="https://www.toggl.com/hire/resources/star-interview-questions",
         title="Toggl Hire: STAR Interview Questions Catalog (по компетенциям)",
         purposes="P10,P6", kind="browser", license="открытый каталог",
         note="Готовые STAR-вопросы по компетенциям: лидерство, конфликт, адаптивность", status="HTTP 404"),
    dict(cluster="17_hiring_practice", file="behavioral-event-interviewing.pdf",
         url="https://www.opm.gov/policy-data-oversight/assessment-and-selection/structured-interviews/behavioral-event-interviewing.pdf",
         title="OPM: Behavioral Event Interviewing (официальный гайд, PDF)",
         purposes="P10,P6,P8", kind="scrape", license="OPM.gov, открытый PDF",
         note="Федеральный стандарт США: BEI-методика", status="HTTP 404"),
    dict(cluster="17_hiring_practice", file="competency-framework-template.md",
         url="https://www.cipd.org/knowledge/fundamentals/people/development/competence-frameworks-factsheet",
         title="CIPD: Competence Frameworks Factsheet (UK профессиональный стандарт)",
         purposes="P10,P6,P9", kind="browser", license="CIPD, открыто",
         note="Как строить компетентностную модель под роль", status="HTTP 404"),
]


def main():
    m_path = "library/manifest.json"
    with open(m_path, encoding="utf-8") as f:
        m = json.load(f)
    existing = {it.get("file") for it in m["items"]}

    def finish(it):
        f = os.path.join("library", it["cluster"], it["file"])
        if it["status"] == "ok" and os.path.exists(f):
            data = open(f, "rb").read()
            it["bytes"] = len(data)
            it["sha256"] = hashlib.sha256(data).hexdigest()[:16]
        else:
            it.setdefault("bytes", 0)
            it.setdefault("sha256", "")
        return it

    added = {"ok": 0, "fail": 0}
    for it in ok_items + fail_items:
        if it["file"] in existing:
            print("skip (already):", it["file"])
            continue
        it = finish(it)
        m["items"].append(it)
        added["ok" if it["status"] == "ok" else "fail"] += 1

    m["count"] = len(m["items"])
    m["generated"] = "2026-12-11"
    with open(m_path, "w", encoding="utf-8") as f:
        json.dump(m, f, ensure_ascii=False, indent=2)
    print(f"manifest: added {added['ok']} ok, {added['fail']} failed; total {m['count']}")

    # --- index.md: append rows into the 17_hiring_practice table
    idx_path = "library/index.md"
    with open(idx_path, encoding="utf-8") as f:
        idx = f.read()
    new_rows = []
    for it in ok_items + fail_items:
        if it["file"] in existing:
            continue
        link = f"[{it['title']}]({it['url']})"
        new_rows.append((it["file"], f"| {it['file']} | {link} | {it['purposes']} | {it['status']} |"))
    lines = idx.splitlines()
    hdr = next(i for i, l in enumerate(lines) if l.startswith("## 17_hiring_practice"))
    end = next((i for i in range(hdr + 1, len(lines)) if lines[i].startswith("## ")), len(lines))
    last_row = max(i for i in range(hdr + 1, end) if lines[i].startswith("| "))
    lines[last_row + 1:last_row + 1] = [r for _, r in sorted(new_rows)]
    out = "\n".join(lines)
    total = m["count"]
    okc = sum(1 for it in m["items"] if str(it.get("status", "")).startswith("ok"))
    out = re.sub(r"Всего позиций: \d+", f"Всего позиций: {total}", out)
    out = re.sub(r"Успешно: \d+", f"Успешно: {okc}", out)
    with open(idx_path, "w", encoding="utf-8") as f:
        f.write(out)
    print(f"index: added {len(new_rows)} rows; header now: Всего {total}, успешно {okc}")


if __name__ == "__main__":
    main()
