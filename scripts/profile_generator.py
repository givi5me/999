#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Профиль поиска + планы структурированных интервью из заявки и резюме.

Вход: та же форма заявки, что у intake_generator.py (docs/07, 8 полей) +
опционально резюме кандидата в plain text (txt/md).
Выход: markdown-документ:
  1) Профиль поиска (success profile draft): must-have с проверками,
     компетенции со STAR-вопросами и поведенческими якорями (BARS),
     критерии 90 дней;
  2) План интервью с ЗАКАЗЧИКОМ на базе заявки (калибровка профиля,
     пробелы, стейкхолдеры — для первой встречи есть intake_generator.py);
  3) План интервью с КАНДИДАТОМ: проверка must-have, компетенции, мотивация,
     скоркард; при наличии резюме — автоматический разбор периодов
     (перерывы, короткие stint'ы, текущая занятость) как черновик для проверки.

Методология: docs/02 (intake), docs/05 (плейбук), docs/06 (чек-лист заказчику),
docs/07 (intake-кит), library/17_hiring_practice (OPM, BARS, AIHR).
Инструмент готовит ЧЕРНОВИКИ: суждение — за рекрутером (docs/07).
Без внешних зависимостей. Python 3.10+.

Использование:
    python scripts/profile_generator.py форма.json -o profile.md
    python scripts/profile_generator.py форма.json --resume resume.txt -o plan.md
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from intake_generator import TYPE_LABELS, check_red_flags, is_empty

# --- Семейства компетенций: ключевые слова → STAR-вопрос + якоря (BARS) ------

COMPETENCY_FAMILIES = [
    ("Лидерство и управление командой",
     ["руководит", "управлен", "лидер", "команд", "начальник", "директор", "head of", "chief", "менеджер отдела"]),
    ("Коммуникация и работа с заказчиком",
     ["коммуникац", "переговор", "презентац", "клиент", "прода", "обслуживан", "поддержк"]),
    ("Аналитика и работа с данными",
     ["аналит", "данны", "данных", "отчет", "BI", "SQL", "excel", "прогноз", "метрик"]),
    ("Процессы и качество",
     ["качеств", "процесс", "сертификац", "ISO", "аудит", "стандарт", "оптимизац", "регламент"]),
    ("Управление проектами",
     ["проект", "PM", "срок", "сроки", "запуск", "внедрен"]),
]


def star_for(family: str, topic: str) -> str:
    return (f"«Расскажите про случай, когда вы {topic}. Какая была ситуация, что делали лично вы, "
            f"чем всё закончилось?»")


FAMILY_TASKS = {
    "Лидерство и управление командой": "руководили командой в сложный период (конфликт, текучка, изменения)",
    "Коммуникация и работа с заказчиком": "договорились со сложным заказчиком/клиентом в спорной ситуации",
    "Аналитика и работа с данными": "приняли решение на основе данных, изменившее результат",
    "Процессы и качество": "навели порядок в процессе или подняли качество до измеримого уровня",
    "Управление проектами": "довели проект до результата в жёстких ограничениях по срокам/ресурсам",
}

# Якоря: 1 — ниже порога, 3 — целевой, 5 — сильный (стиль BARS, NIH/AIHR)
FAMILY_ANCHORS = {
    "Лидерство и управление командой": (
        "Не имеет опыта прямой ответственности за людей или рассказывает о команде без своей роли",
        "Конкретный случай: назвал ситуацию, свои действия по людям, измеримый результат команды",
        "Несколько случаев разного типа; разделяет мотивацию/развитие людей и контроль; результат с цифрами",
    ),
    "Коммуникация и работа с заказчиком": (
        "Говорит общими словами «находил подход»; без конкретики по возражениям и итогам",
        "Реальный случай: возражение заказчика, его действия, результат agreements с деталями",
        "Строит долгосрочные отношения; различает интересы vs позиции; результат шире разового разговора",
    ),
    "Аналитика и работа с данными": (
        "Называет инструменты, но не может привести решение, принятое на основе данных",
        "Случай: какие данные собрал, какой вывод, что изменил, измеримый эффект",
        "Сам ставит метрики до решения; отличает корреляцию от причины; эффект подтверждён",
    ),
    "Процессы и качество": (
        "«Мы всегда так делали» без своей роли и эффекта",
        "Случай: какой процесс менял, как внедрял, до/после в цифрах",
        "Проектирует процесс под цель, а не чинит симптомы; считает экономику качества",
    ),
    "Управление проектами": (
        "Участвовал в проектах, но не отвечает за сроки/результат",
        "Случай: роль, ограничения, риски, что сделал при срыве, итог",
        "Управляет портфелем; заранее видит риски; результат при жёстких ограничениях",
    ),
}

LEGAL_NOTE = ("Правовая граница (ст. 64 ТК РФ): не спрашивать о семейном положении, планах на детей, "
              "здоровье, религии, возрасте, национальности — ни в какой формулировке. "
              "Возврат к делу: «Давайте вернёмся к профессиональным задачам…»")


# --- Разбор резюме (эвристика, черновик) -------------------------------------

PERIOD_RE = re.compile(
    r"((?:0?[1-9]|1[0-2])[./])?(19\d{2}|20\d{2})"
    r"\s*[–—-]{1,2}\s*"
    r"((?:(?:0?[1-9]|1[0-2])[./])?(19\d{2}|20\d{2})|н\.?\s*в\.|наст\.)",
    re.IGNORECASE,
)


def _to_years(m) -> tuple[float, float | None]:
    def year_val(y):
        return float(y.group(2)) + (int(y.group(1).rstrip("./")) - 1) / 12 if y.group(1) else float(y.group(2))
    start = year_val(m)
    end_raw = m.group(3)
    if re.match(r"н\.?\s*в\.|наст\.", end_raw, re.IGNORECASE):
        return start, None
    end_m = re.match(r"((?:0?[1-9]|1[0-2])[./])?(19\d{2}|20\d{2})", end_raw)
    end = year_val(end_m) if end_m else None
    if end is not None and end < start:
        end = start
    return start, end


def analyze_resume(text: str, current_year: float = 2026.0) -> tuple[dict, list]:
    """Эвристический разбор периодов занятости. Возвращает (stats, flags)."""
    periods = []
    for m in PERIOD_RE.finditer(text):
        start, end = _to_years(m)
        if end is None:
            end = current_year
            open_ended = True
        else:
            open_ended = False
        periods.append((start, end, open_ended))
    periods.sort()
    flags, stats = [], {}
    stats["periods_found"] = len(periods)
    if len(periods) < 2:
        flags.append("Периодов занятости не распознано (< 2) — резюме, возможно, без дат; разобрать вручную.")
        return stats, flags
    spans = [e - s for s, e, _ in periods]
    short = sum(1 for d in spans if d < 1.0)
    stats["stints_total"] = len(periods)
    stats["stints_short"] = short
    stats["span_years"] = round(periods[-1][1] - periods[0][0], 1)
    stats["avg_stint_years"] = round(sum(spans) / len(spans), 1)
    stats["has_current"] = any(o for _, _, o in periods)
    gaps = []
    for (s1, e1, _), (s2, e2, _) in zip(periods, periods[1:]):
        g = s2 - e1
        if g > 0.75:
            gaps.append(round(g, 1))
    stats["gaps_over_9m"] = gaps
    if short >= 2:
        flags.append(f"Коротких периодов (<1 года): {short} — уточнить причины смен (проекты? сокращения? конфликт?).")
    if len(periods) >= 4 and stats["avg_stint_years"] < 2.5:
        flags.append(f"Частые переходы: средний stint {stats['avg_stint_years']} г. — проверить мотивацию смен и паттерн.")
    if gaps:
        flags.append(f"Перерывы между работой > 9 мес.: {gaps} — спросить открыто и спокойно (docs/05, «острые углы»).")
    if not stats["has_current"]:
        flags.append("В датах нет текущей занятости — уточнить, работает ли сейчас и почему открыт к переходу.")
    return stats, flags


# --- Извлечение компетенций из заявки ----------------------------------------

def extract_families(form: dict) -> list:
    blob = " ".join([
        str(form.get("role_summary") or ""),
        " ".join(str(x) for x in (form.get("must_have") or [])),
        " ".join(str(x) for x in (form.get("nice_to_have") or [])),
    ]).lower()
    found = [name for name, kws in COMPETENCY_FAMILIES if any(k.lower() in blob for k in kws)]
    if not found:
        found = []  # домен добавим отдельно
    return found


def fmt_list(value) -> str:
    if is_empty(value):
        return "(не указано)"
    if isinstance(value, (list, tuple)):
        return "; ".join(str(x) for x in value)
    return str(value)


# --- Генерация документа ------------------------------------------------------

def build_profile_doc(form: dict, resume_text: str | None) -> str:
    vtype = form.get("vacancy_type") if form.get("vacancy_type") in TYPE_LABELS else "specialist"
    client = form.get("client_name") or "(клиент не указан)"
    role = form.get("role_summary") or "(роль — уточнить на встрече)"
    must = form.get("must_have") or []
    nice = form.get("nice_to_have") or []
    L = []
    ap = L.append

    ap(f"# Профиль поиска + планы интервью — {client}")
    ap("")
    ap(f"**Роль:** {role} · **Тип:** {TYPE_LABELS[vtype]} · **Черновик** — утвердить с заказчиком до старта поиска (docs/07).")
    ap("")

    # 1. Профиль поиска
    ap("## 1. Профиль поиска (success profile draft)")
    ap("")
    ap(f"- **Бизнес-задача:** {fmt_list(form.get('business_goal'))}")
    ap(f"- **Must-have (порог скрининга):** {fmt_list(must)}")
    ap(f"- **Nice-to-have (ранжирование):** {fmt_list(nice)}")
    ap(f"- **Вилка/пакет:** {fmt_list(form.get('salary_range'))}")
    ap(f"- **Сроки:** {fmt_list(form.get('deadline'))}")
    ap(f"- **Процесс/ЛПР:** {fmt_list(form.get('process'))}")
    ap("")
    ap("### Проверки must-have (по одному на каждый — задавать всем кандидатам одинаково)")
    ap("")
    if is_empty(must):
        ap("- Must-have не заполнены — сначала закрыть на intake (см. red flags ниже).")
    else:
        items = must if isinstance(must, (list, tuple)) else [must]
        for i, mh in enumerate(items, 1):
            ap(f"{i}. **{mh}**")
            ap(f"   - Вопрос-проверка: «Расскажите о проекте/задаче, где вы применяли {mh}. Что делали лично вы? Какой результат?»")
            ap("   - Проверять факты (сроки, цифры, роль), не слова-маркеры.")
    ap("")
    ap("### Компетенции: STAR-вопросы и якоря скоркарда")
    ap("")
    families = extract_families(form)
    if not families:
        ap("- Специфических семейств не распознано — базовая профессиональная экспертиза:")
        ap(f"  - STAR: {star_for('домен', fmt_list(must))}")
        ap("  - Якоря заполнить с заказчиком на калибровке (шаблон ниже).")
    for fam in families:
        task = FAMILY_TASKS[fam]
        below, target, strong = FAMILY_ANCHORS[fam]
        ap(f"**{fam}**")
        ap(f"- STAR-вопрос: {star_for(fam, task)}")
        ap(f"- Дожим-пробы: роль в ситуации? цифры? что было после? кто ещё был вовлечён?")
        ap(f"- Якорь 1 (ниже порога): {below}")
        ap(f"- Якорь 3 (целевой): {target}")
        ap(f"- Якорь 5 (сильный): {strong}")
        ap("")
    ap("### Критерии успеха 90 дней (подтвердить с заказчиком)")
    ap("")
    ap("- Какие 3–5 задач будут закрыты в первые 90 дней? Как измерим успех каждой?")
    ap("- Точка пересмотра: если после 10 профилей никого — что меняем: критерии или канал? (docs/02)")
    ap("")

    flags = check_red_flags(form)
    if flags:
        ap("### Красные флаги заявки — снять ДО старта поиска")
        ap("")
        for f in flags:
            ap(f"- {f}")
        ap("")

    # 2. План интервью с заказчиком
    ap("---")
    ap("")
    ap("## 2. План интервью с заказчиком (заявка уже есть — калибровка, 30–45 мин)")
    ap("")
    ap("Цель: не собрать заявку с нуля (для первой встречи — `scripts/intake_generator.py`), "
       "а откалибровать профиль и зафиксировать скоркард.")
    ap("")
    gaps = [(name, label) for name, label in [
        ("business_goal", "Бизнес-задача"), ("role_summary", "Роль одной фразой"),
        ("must_have", "Must-have"), ("nice_to_have", "Nice-to-have"),
        ("salary_range", "Вилка + пакет"), ("deadline", "Сроки"),
        ("process", "Процесс и ЛПР"), ("authorized_contact", "Полномочный контакт"),
    ] if is_empty(form.get(name))]
    ap("1. **Пробелы заявки** (закрыть в начале):")
    if gaps:
        for _, label in gaps:
            ap(f"   - {label} — не заполнено в форме.")
    else:
        ap("   - Форма заполнена полностью — перейти к калибровке.")
    ap("2. **Калибровка профиля:** показать черновик must-have/компетенций из раздела 1; "
       "спросить по каждому: «кандидата без этого отклоняете сразу?» — если нет, переносить в nice-to-have.")
    ap("3. **Приёмы калибровки** (docs/02 §4): встречный профиль (1–2 прикидочных); "
       "«назовите 2–3 компании, откуда НЕ надо»; «кто из знакомых идеально подошёл бы?».")
    ap("4. **Стейкхолдеры и ЛПР:** кто ещё смотрит кандидатов? чьи требования собрать теперь, а не на оффере?")
    ap("5. **SLA и ретро-точка:** фидбек по скоркарду 24–48 ч; плановая ретро после 5–10 кандидатов.")
    ap("6. **Written summary:** отправить подтверждённую версию — это и есть успех встречи.")
    ap("")

    # 3. План интервью с кандидатом
    ap("---")
    ap("")
    ap("## 3. План интервью с кандидатом (60 мин, структурированное)")
    ap("")
    ap("> Режим оценки (docs/05): одинаковые вопросы всем, факты в заметки, "
       "оценка по скоркарду сразу после и ДО обсуждений. " + LEGAL_NOTE)
    ap("")
    if resume_text:
        stats, rflags = analyze_resume(resume_text)
        ap("### 0. Автоматический разбор резюме (черновик — проверить вручную)")
        ap("")
        if stats:
            ap(f"- Периодов занятости распознано: {stats.get('periods_found', 0)}; "
               f"общий стаж по датам: ~{stats.get('span_years', '?')} г.; "
               f"средний stint: ~{stats.get('avg_stint_years', '?')} г.; "
               f"коротких (<1 г.): {stats.get('stints_short', 0)}; "
               f"текущая занятость в датах: {'да' if stats.get('has_current') else 'нет'}.")
        for rf in rflags:
            ap(f"- ⚠️ {rf}")
        ap("")
        ap("### 1. Прогулка по резюме (7 мин)")
        ap("")
        ap("- «Пройдёмся по вашей карьере: как вы пришли к текущей роли?»")
        ap("- По флагам выше: перерывы и смены — открыто, один раз, спокойно (docs/05 §Стадия 4).")
    else:
        ap("### 1. Прогулка по карьере (7 мин)")
        ap("")
        ap("- «Как вы пришли к текущей роли?» — карта фактов, без оценки.")
    ap("")
    ap("### 2. Проверка must-have (см. вопросы в разделе 1)")
    ap("")
    ap("### 3. Компетенции по STAR (по одному вопросу на семейство из раздела 1)")
    ap("")
    ap("- Дожим-пробы после каждого ответа: ваша роль? цифры? что было после?")
    ap("- Пауза 3–5 секунд после ответа — кандидат часто добавляет главное (docs/06).")
    ap("")
    ap("### 4. Мотивация и соответствие")
    ap("")
    ap("- Что ищет / чего избегает / почему сейчас? — сверить с бизнес-задачей роли.")
    ap("- Вилка и формат: текущая, ожидания, что входит в пакет.")
    ap("- Сроки выхода и параллельные процессы (его BATNA — фиксируем, docs/05).")
    ap("")
    ap("### 5. Вопросы кандидата и следующие шаги")
    ap("")
    ap("- Что спрашивает — тоже данные; объяснить этапы и SLA.")
    ap("")
    ap("### Скоркард (заполнять сразу после, независимо от других интервьюеров)")
    ap("")
    ap("| Компетенция / must-have | Оценка 1–5 (якоря в §1) | Факты (поведение, цифры) |")
    ap("|---|---|---|")
    score_rows = ([str(x) for x in (must if isinstance(must, (list, tuple)) else [must])] if not is_empty(must) else []) + families
    for row in score_rows:
        ap(f"| {row} | | |")
    ap("| Мотивация/соответствие | | |")
    ap("")
    ap("---")
    ap("*Сгенерировано `scripts/profile_generator.py`; методология — docs/02, docs/05, docs/06, docs/07; "
       "якоря в стиле BARS (library/17_hiring_practice). Черновик: суждение — за рекрутером.*")
    return "\n".join(L)


def main() -> int:
    p = argparse.ArgumentParser(description="Профиль поиска + планы интервью из заявки и (опц.) резюме")
    p.add_argument("form", help="JSON-форма заявки (schema docs/07)")
    p.add_argument("--resume", help="резюме кандидата в plain text (txt/md) — опционально")
    p.add_argument("-o", "--output", help="файл результата (по умолчанию stdout)")
    p.add_argument("--type", choices=sorted(TYPE_LABELS), help="переопределить тип вакансии")
    args = p.parse_args()

    path = Path(args.form)
    if not path.exists():
        print(f"Файл не найден: {path}", file=sys.stderr)
        return 1
    try:
        form = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        print(f"Не удалось прочитать форму: {e}", file=sys.stderr)
        return 1
    if args.type:
        form["vacancy_type"] = args.type

    resume_text = None
    if args.resume:
        rp = Path(args.resume)
        if not rp.exists():
            print(f"Резюме не найдено: {rp}", file=sys.stderr)
            return 1
        try:
            resume_text = rp.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            resume_text = rp.read_text(encoding="cp1251", errors="replace")

    doc = build_profile_doc(form, resume_text)
    if args.output:
        Path(args.output).write_text(doc + "\n", encoding="utf-8")
        print(f"OK: {args.output}")
    else:
        sys.stdout.buffer.write(doc.encode("utf-8"))
        sys.stdout.buffer.write(b"\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
