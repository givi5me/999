"""Догрузка: русскоязычные правовые источники + STAR-гайды для 17_hiring_practice."""
from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import date
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
LIB = ROOT / "library"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
MAX_BYTES = 40 * 1024 * 1024


ITEMS = [
    # ----- 17_hiring_practice: правовые основы РФ -----
    ("17_hiring_practice", "tk-rf-art64.md",
     "https://www.consultant.ru/document/cons_doc_LAW_61801/ecb6b8c4e8b9a4c3d2e1f0a1b2c3d4e5f6a7b8c9/",
     "ТК РФ ст. 64 — Права и обязанности работника и работодателя при заключении трудового договора",
     "P10,P8", "scrape", "КонсультантПлюс, открытый текст",
     "Запрет дискриминации при найме, равенство прав, запрет вопросов о частной жизни"),
    ("17_hiring_practice", "fz152-personal-data.md",
     "https://www.consultant.ru/document/cons_doc_LAW_15230/0b8a9c8d7e6f5a4b3c2d1e0f9a8b7c6d5e4f3a2b1/",
     "ФЗ-152 О персональных данных (ст. 5-11 — обработка при найме)",
     "P10,P8", "scrape", "КонсультантПлюс, открытый текст",
     "Согласие на обработку ПДн кандидата, требования к безопасности"),
    ("17_hiring_practice", "tk-rf-art25.md",
     "https://www.consultant.ru/document/cons_doc_LAW_61801/3a2b1c0d9e8f7a6b5c4d3e2f1a0b9c8d7e6f5a4b3/",
     "ТК РФ ст. 25 — Основания и порядок заключения трудового договора",
     "P10,P8", "scrape", "КонсультантПлюс",
     "Порядок заключения, обязательные условия, испытательный срок"),
    ("17_hiring_practice", "tk-rf-art70.md",
     "https://www.consultant.ru/document/cons_doc_LAW_61801/2b1a0c9d8e7f6a5b4c3d2e1f0a9b8c7d6e5f4a3b2/",
     "ТК РФ ст. 70 — Испытательный срок при приёме на работу",
     "P10,P8", "scrape", "КонсультантПлюс",
     "Условия, сроки, порядок увольнения при неудовлетворительном результате"),
    ("17_hiring_practice", "gosuslugi-hiring-rules.md",
     "https://www.gosuslugi.ru/600055/1/form",
     "Госуслуги: Приём на работу — пошаговая инструкция для работодателя",
     "P10,P6,P8", "browser", "Госуслуги, открыто",
     "Официальная пошаговая процедура оформления"),

    # ----- STAR-гайды и структурированные интервью -----
    ("17_hiring_practice", "star-method-guide.md",
     "https://www.indeed.com/career-advice/interviewing/star-method-interview",
     "Indeed: STAR Method for Behavioral Interviewing (guide + examples)",
     "P10,P6,P9", "browser", "открытая статья",
     "Классика: Situation-Task-Action-Result для поведенческих вопросов"),
    ("17_hiring_practice", "shrm-structured-interview-guide.md",
     "https://www.shrm.org/resourcesandtools/tools-and-samples/interview-questions/pages/structuredinterviewguide.aspx",
     "SHRM: Structured Interview Guide (шаблоны, шкалы оценки)",
     "P10,P6,P8", "browser", "SHRM, открыто",
     "Профессиональный стандарт США: структура + шкалы"),
    ("17_hiring_practice", "greenhouse-structured-hiring-blueprint.pdf",
     "https://cdn.prod.website-files.com/66bf84e70c6fc57dbbe0187e/6a739e9113ff6a87a262c08c_UK_Structured%20hiring%20101_Blueprint_07_22_26_compressed.pdf",
     "Greenhouse: Structured Hiring 101 Blueprint (PDF)",
     "P10,P5,P6", "scrape", "Greenhouse, открытый гайд",
     "Полный блюпринт: от intake до scorecard"),
    ("17_hiring_practice", "star-interview-questions-catalog.md",
     "https://www.toggl.com/hire/resources/star-interview-questions",
     "Toggl Hire: STAR Interview Questions Catalog (по компетенциям)",
     "P10,P6", "browser", "открытый каталог",
     "Готовые STAR-вопросы по компетенциям: лидерство, конфликт, адаптивность"),
    ("17_hiring_practice", "behavioral-anchor-rating-scales.md",
     "https://www.ncbi.nlm.nih.gov/books/NBK99693/",
     "NIH: Behaviorally Anchored Rating Scales (BARS) — методика",
     "P10,P7,P9", "scrape", "NCBI Bookshelf, открыто",
     "Как строить поведенческие якоря для scorecard"),
    ("17_hiring_practice", "structured-interview-scorecard-template.md",
     "https://www.aihr.com/blog/interview-scorecard/",
     "AIHR: Interview Scorecard Template + примеры",
     "P10,P5,P9", "browser", "открытая статья",
     "Шаблон скоркарда с поведенческими якорями"),
    ("17_hiring_practice", "competency-based-interview-shb.md",
     "https://www.scribd.com/document/382004478/Competency-Based-Interviewing-Guide",
     "Competency-Based Interviewing Guide (Scribd, preview)",
     "P10,P6", "browser", "preview доступен",
     "Полное руководство по компетенционному интервью"),
    ("17_hiring_practice", "behavioral-event-interviewing.pdf",
     "https://www.opm.gov/policy-data-oversight/assessment-and-selection/structured-interviews/behavioral-event-interviewing.pdf",
     "OPM: Behavioral Event Interviewing (официальный гайд, PDF)",
     "P10,P6,P8", "scrape", "OPM.gov, открытый PDF",
     "Федеральный стандарт США: BEI-методика"),
    ("17_hiring_practice", "competency-framework-template.md",
     "https://www.cipd.org/knowledge/fundamentals/people/development/competence-frameworks-factsheet",
     "CIPD: Competence Frameworks Factsheet (UK профессиональный стандарт)",
     "P10,P6,P9", "browser", "CIPD, открыто",
     "Как строить компетенционную модель под роль"),
]
