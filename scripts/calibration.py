#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Агрегация результатов калибровки (docs/09) и вердикт по воротам приёмки.

Собирает бланки экспертных оценок (templates/expert_score_blank.json) из папки,
считает средние по критериям, машинные метрики (если заполнены в бланке поля
machine.*), межэкспертное согласие и вердикт по воротам приёмки.

Формат бланка: JSON с полями
    case_id, plan_source (tool|manual|tool_demo), expert,
    minutes_to_prepare (число | null),
    criteria.facts.score            0..2 (+ criteria.facts.machine_accuracy 0..1 опц.)
    criteria.completeness.score     0..2 (+ criteria.completeness.musthave_coverage 0..1 опц.)
    criteria.red_flags.score        0..2
    criteria.legal.score            0..2
    criteria.usability.score        0..2
    criteria.attention_notes.score  0..2
    verdict (tool|manual|tie)

Использование:
    python scripts/calibration.py calibration/scores/
    python scripts/calibration.py calibration/scores/ --json out.json
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

CRITERIA = ["facts", "completeness", "red_flags", "legal", "usability", "attention_notes"]
CRITERIA_RU = {
    "facts": "Фактическая точность",
    "completeness": "Полнота",
    "red_flags": "Красные флаги",
    "legal": "Правовая чистота",
    "usability": "Применимость",
    "attention_notes": "Пометки «внимание»",
}
MACHINE_FIELDS = {
    "facts": "machine_accuracy",          # 0..1, доля подтверждённых утверждений
    "completeness": "musthave_coverage",  # 0..1, покрытие must-have
}
ACCEPTANCE = {
    "min_experts_per_case": 2,
    "min_cases": 10,
    "machine_facts_min": 0.90,
    "machine_coverage_min": 0.90,
    "expert_criteria_min": 1.5,
    "legal_zero_tolerance": True,
    "agreement_min": 0.70,
    "ab_win_min": 0.60,   # доля кейсов, где tool не проиграл manual
    "time_ratio_max": 1.0,  # время tool+правка ≤ manual
}


def load_scores(folder: Path) -> list[dict]:
    out = []
    for p in sorted(folder.glob("*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            print(f"[skip] {p.name}: {e}", file=sys.stderr)
            continue
        d["_file"] = p.name
        out.append(d)
    return out


def mean(values: list[float]) -> float | None:
    vals = [v for v in values if v is not None]
    return round(statistics.mean(vals), 3) if vals else None


def agreement_rate(by_case: dict[str, list[dict]], crit: str) -> float | None:
    """Доля пар экспертов одного кейса, чьи оценки совпали в пределах ±1 балла."""
    pairs = matches = 0
    for scores in by_case.values():
        vals = [s["criteria"][crit]["score"] for s in scores
                if isinstance(s.get("criteria", {}).get(crit, {}).get("score"), (int, float))]
        for i in range(len(vals)):
            for j in range(i + 1, len(vals)):
                pairs += 1
                if abs(vals[i] - vals[j]) <= 1:
                    matches += 1
    return round(matches / pairs, 3) if pairs else None


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description="Вердикт калибровки по воротам приёмки (docs/09)")
    ap.add_argument("folder", help="папка с бланками (*.json)")
    ap.add_argument("--json", dest="out", help="сохранить сводку в JSON")
    args = ap.parse_args()

    folder = Path(args.folder)
    if not folder.is_dir():
        print(f"Папка не найдена: {folder}", file=sys.stderr)
        return 1
    scores = load_scores(folder)
    if not scores:
        print("Бланков не найдено.", file=sys.stderr)
        return 1

    tool = [s for s in scores if s.get("plan_source") == "tool"]
    manual = [s for s in scores if s.get("plan_source") == "manual"]
    print(f"Бланков: {len(scores)} (tool: {len(tool)}, manual: {len(manual)}, "
          f"прочее: {len(scores) - len(tool) - len(manual)})")

    by_case: dict[str, list[dict]] = {}
    for s in tool:
        by_case.setdefault(s.get("case_id", "?"), []).append(s)
    n_cases = len(by_case)

    summary: dict = {"cases": n_cases, "scores_tool": len(tool), "scores_manual": len(manual)}

    print(f"\n== Критерии инструмента (среднее по всем оценкам tool, шкала 0–2) ==")
    crit_means = {}
    for c in CRITERIA:
        m = mean([s["criteria"][c]["score"] for s in tool
                  if isinstance(s.get("criteria", {}).get(c, {}).get("score"), (int, float))])
        crit_means[c] = m
        print(f"  {CRITERIA_RU[c]:<28} {m if m is not None else '—'}")
    summary["criteria_means"] = crit_means

    # машинные метрики (если есть)
    mach = {}
    for crit, field in MACHINE_FIELDS.items():
        vals = [s["criteria"][crit][field] for s in tool
                if isinstance(s.get("criteria", {}).get(crit, {}).get(field), (int, float))]
        if vals:
            mach[field] = round(statistics.mean(vals), 3)
            print(f"  [machine] {field}: {mach[field]} (n={len(vals)})")
    summary["machine"] = mach

    # правовые нарушения: нулевая терпимость
    legal_viol = [v for s in tool for v in (s.get("criteria", {}).get("legal", {}).get("violations") or [])]
    summary["legal_violations"] = len(legal_viol)
    print(f"\nПравовых нарушений (заполнено экспертами): {len(legal_viol)}")
    for v in legal_viol[:5]:
        print(f"  — {v[:100]}")

    # согласие экспертов
    agree = {c: agreement_rate(by_case, c) for c in CRITERIA}
    agree_vals = [v for v in agree.values() if v is not None]
    agree_mean = round(statistics.mean(agree_vals), 3) if agree_vals else None
    summary["agreement"] = {"per_criterion": agree, "mean": agree_mean}
    print(f"Межэкспертное согласие (±1 балл): {agree_mean} по критериям: "
          f"{ {k: v for k, v in agree.items() if v is not None} }")

    # A/B: кейсы, где tool не проиграл manual (по verdict экспертов)
    ab_cases = set(s.get("case_id") for s in tool) & set(s.get("case_id") for s in manual)
    tool_ok = 0
    for case in ab_cases:
        verdicts = [s.get("verdict") for s in scores if s.get("case_id") == case]
        # не проиграл = хотя бы tie/tool у большинства; поражение = manual у большинства
        if verdicts.count("manual") <= verdicts.count("tool") + verdicts.count("tie"):
            tool_ok += 1
    ab_rate = round(tool_ok / len(ab_cases), 3) if ab_cases else None
    summary["ab"] = {"cases": len(ab_cases), "tool_not_losing": ab_rate}
    print(f"A/B: инструмент не проигрывает в {ab_rate} кейсов из {len(ab_cases)} (сравнимых)")

    # время
    def tmean(items):
        vals = [s.get("minutes_to_prepare") for s in items if isinstance(s.get("minutes_to_prepare"), (int, float))]
        return statistics.mean(vals) if vals else None
    t_tool, t_manual = tmean(tool), tmean(manual)
    summary["time"] = {"tool": t_tool, "manual": t_manual}
    print(f"Время подготовки: tool {t_tool} мин vs manual {t_manual} мин")

    # ---- ворота приёмки
    A = ACCEPTANCE
    gates = {}
    gates["кейсов ≥ 10"] = n_cases >= A["min_cases"]
    gates["по 2+ оценки на кейс"] = all(len(v) >= A["min_experts_per_case"] for v in by_case.values()) if by_case else False
    if mach.get("machine_accuracy") is not None:
        gates["машинная точность ≥ 0.90"] = mach["machine_accuracy"] >= A["machine_facts_min"]
    else:
        gates["машинная точность ≥ 0.90"] = None
    if mach.get("musthave_coverage") is not None:
        gates["покрытие must-have ≥ 0.90"] = mach["musthave_coverage"] >= A["machine_coverage_min"]
    else:
        gates["покрытие must-have ≥ 0.90"] = None
    for c in ("facts", "completeness", "red_flags", "usability", "attention_notes"):
        gates[f"критерий «{CRITERIA_RU[c]}» ≥ 1.5"] = (crit_means.get(c) is not None
                                                       and crit_means[c] >= A["expert_criteria_min"])
    gates["право: ноль нарушений"] = (len(legal_viol) == 0) if A["legal_zero_tolerance"] else True
    gates["согласие экспертов ≥ 0.70"] = agree_mean is not None and agree_mean >= A["agreement_min"]
    gates["A/B: не проигрывает в ≥ 60%"] = ab_rate is not None and ab_rate >= A["ab_win_min"]
    gates["время: tool ≤ manual"] = (t_tool is not None and t_manual is not None
                                     and t_tool <= t_manual * (1 + 1e-9)) if (t_tool or t_manual) else None

    print("\n== ВОРОТА ПРИЁМКИ ==")
    for name, ok in gates.items():
        mark = "✅" if ok else ("❌" if ok is False else "⬜ нет данных")
        print(f"  {mark} {name}")

    known = [v for v in gates.values() if v is not None]
    passed = all(known) and len(known) == len(gates)
    verdict = ("ПРИНЯТ" if passed and n_cases >= A["min_cases"]
               else "НЕ ПРИНЯТ — см. проваленные ворота" if any(v is False for v in gates.values())
               else "НЕДОСТАТОЧНО ДАННЫХ — калибровка не завершена")
    print(f"\nВЕРДИКТ: {verdict}")
    summary["gates"] = gates
    summary["verdict"] = verdict

    if args.out:
        Path(args.out).write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Сводка: {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
