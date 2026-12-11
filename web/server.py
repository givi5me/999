#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""One Nego Assistant — веб-инструмент подготовки планов.

Загружаете исходные документы (заявка, резюме, ТЗ заказчика — txt/md/pdf/docx),
выбираете тип плана; сетевая модель через NVIDIA NIM (integrate.api.nvidia.com)
на базе нашей методологии (docs/02, docs/05, docs/06, docs/08) готовит план
с пометками «на что обратить внимание» в каждом пункте.

Ключи: переменная окружения NVIDIA_NIM_API_KEY (один) или NVIDIA_NIM_API_KEYS
(через запятую — пул с ротацией при 429/ошибках). Ключи НИКОГДА не попадают
в репозиторий и не логируются. Без ключей работает ДЕМО-режим: каркас плана
из нашей методологии без LLM-обогащения.

Запуск:  python web/server.py  → http://127.0.0.1:8770
Опции:   --port, --no-browser, --model (по умолчанию meta/llama-3.3-70b-instruct)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
import time
import uuid
import webbrowser
from pathlib import Path

from http.server import HTTPServer, BaseHTTPRequestHandler

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

from intake_generator import TYPE_LABELS  # noqa: E402

UPLOAD_DIR = ROOT / "web" / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
STATIC = ROOT / "web" / "static"
INDEX_HTML = STATIC / "index.html"

DEFAULT_MODEL = "nvidia/nemotron-3.5-lightning-30b-a3b"
NIM_BASE = "https://integrate.api.nvidia.com/v1/chat/completions"

# ---------------------------------------------------------------- NIM client

class NimError(Exception):
    pass


class NimClient:
    """Пул ключей NVIDIA NIM с ротацией при ошибках квоты."""

    def __init__(self):
        raw = os.environ.get("NVIDIA_NIM_API_KEYS") or os.environ.get("NVIDIA_NIM_API_KEY") or ""
        self.keys = [k.strip() for k in raw.split(",") if k.strip()]
        self._lock = threading.Lock()
        self._idx = 0

    @property
    def available(self) -> bool:
        return bool(self.keys)

    def _next_key(self) -> str:
        with self._lock:
            key = self.keys[self._idx % len(self.keys)]
            self._idx += 1
            return key

    def _rotate_on_error(self, status: int) -> bool:
        """Ротация ключа при квоте/авторизации; True если ключей несколько."""
        if status in (401, 403, 429) and len(self.keys) > 1:
            with self._lock:
                self._idx += 1
            return True
        return False

    def chat(self, messages: list, model: str = DEFAULT_MODEL, temperature: float = 0.3,
             max_tokens: int = 4096, timeout: int = 240) -> str:
        if not self.available:
            raise NimError("NVIDIA_NIM_API_KEY не задан — LLM недоступен")
        import urllib.request
        import urllib.error

        body = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "top_p": 0.9,
            # reasoning-модели (nemotron-3.5): просим финальный ответ без длинных размышлений
            "chat_template_kwargs": {"thinking": False},
        }
        payload = json.dumps(body).encode("utf-8")

        attempts = min(len(self.keys), 3)
        last_err = None
        for _ in range(attempts):
            key = self._next_key()
            req = urllib.request.Request(
                NIM_BASE, data=payload, method="POST",
                headers={"Content-Type": "application/json",
                         "Authorization": f"Bearer {key}",
                         "Accept": "application/json"},
            )
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                    msg = data["choices"][0]["message"]
                    content = msg.get("content")
                    if isinstance(content, list):  # некоторые модели возвращают список чанков
                        content = "".join(c.get("text", "") for c in content if isinstance(c, dict))
                    if not content or not str(content).strip():
                        content = msg.get("reasoning_content") or ""
                        # из reasoning берём хвост после финального заголовка, если он есть
                        m = re.search(r"(?:</think>|</\s*thinking\s*>)\s*(.+)$", content, re.DOTALL)
                        if m:
                            content = m.group(1)
                    content = (content or "").strip()
                    if not content:
                        raise NimError("Модель вернула пустой ответ")
                    return content
            except urllib.error.HTTPError as e:
                body = ""
                try:
                    body = e.read().decode("utf-8", errors="replace")[:300]
                except Exception:
                    pass
                last_err = f"HTTP {e.code}: {body}"
                if self._rotate_on_error(e.code):
                    continue
                if e.code in (401, 403):
                    raise NimError("Ключ NIM отклонён (401/403) — проверьте NVIDIA_NIM_API_KEY")
                if e.code == 429:
                    raise NimError("Квота NIM исчерпана (429) — добавьте ключи в NVIDIA_NIM_API_KEYS или подождите")
                raise NimError(f"Ошибка NIM: {last_err}")
            except urllib.error.URLError as e:
                last_err = str(e)
                continue
        raise NimError(f"NIM недоступен: {last_err}")


NIM = NimClient()

# ---------------------------------------------------------------- documents

def extract_text(path: Path) -> str:
    """Текст из txt/md/pdf/docx (что установлено). Падение парсера — не блокирует."""
    suf = path.suffix.lower()
    raw = path.read_bytes()
    if suf in (".txt", ".md", ".json"):
        for enc in ("utf-8", "cp1251"):
            try:
                return raw.decode(enc)
            except UnicodeDecodeError:
                continue
        return raw.decode("utf-8", errors="replace")
    if suf == ".pdf":
        try:
            from pypdf import PdfReader
            import io
            reader = PdfReader(io.BytesIO(raw))
            return "\n".join((pg.extract_text() or "") for pg in reader.pages)
        except ImportError:
            return "[PDF не распарсен: pip install pypdf]"
    if suf == ".docx":
        try:
            import zipfile
            import xml.etree.ElementTree as ET
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                xml = z.read("word/document.xml")
            root = ET.fromstring(xml)
            ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
            parts = []
            for para in root.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}p"):
                t = "".join(n.text or "" for n in para.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t"))
                if t.strip():
                    parts.append(t)
            return "\n".join(parts)
        except Exception:
            return "[DOCX не распарсен]"
    return raw.decode("utf-8", errors="replace")


# ---------------------------------------------------------------- prompts

from profile_generator import FAMILY_TASKS, LEGAL_NOTE  # noqa: E402

SYSTEM_BASE = (
    "Ты — ассистент рекрутингового агентства One Nego. Работаешь строго по методологии "
    "проекта: структурированные интервью (OPM/Greenhouse/BARS), intake-снятие заявки "
    "(6 блоков, красные флаги), правило черновика (суждение — за человеком). "
    "Правовая граница: не включай вопросы о семейном положении, детях, здоровье, религии, "
    "возрасте, национальности (ст. 64 ТК РФ) ни в какой формулировке. "
    "Пиши по-русски, делово, без воды. Формат ответа СТРОГО: markdown-документ."
)

PLAN_KINDS = {
    "intake": "Скрипт встречи для снятия заявки (intake) с заказчиком",
    "interview_client": "План калибровочного интервью с заказчиком по готовой заявке",
    "interview_candidate": "План структурированного интервью с кандидатом (по заявке и резюме)",
    "profile": "Профиль поиска (success profile draft): must-have с проверками, компетенции со STAR-вопросами и BARS-якорями",
}


def build_user_prompt(kind: str, docs: list, vacancy_type: str, extra: str) -> str:
    kind_label = PLAN_KINDS.get(kind, kind)
    type_label = TYPE_LABELS.get(vacancy_type, vacancy_type)
    docs_text = ""
    for i, (name, text) in enumerate(docs, 1):
        text = text[:18000]
        docs_text += f"\n--- ДОКУМЕНТ {i}: {name} ---\n{text}\n"
    return f"""Задача: подготовь {kind_label}.

Тип вакансии: {type_label}.
{('Дополнительные указания пользователя: ' + extra) if extra else ''}

Правила:
1. Каждый пункт плана — конкретное действие или вопрос; абстрактные фразы запрещены.
2. После КАЖДОГО пункта добавь строку-пометку вида «⚠️ Внимание: …» — на что именно
   обратить внимание в этом пункте (риск, проверка, типичная ошибка). Пункты с
   красным флагом — пометь «🚩» и объясни, почему нельзя стартовать до снятия.
3. Используй факты ИЗ ДОКУМЕНТОВ ниже; если чего-то не хватает — пометь пункт
   «⚠️ Внимание: данных нет в исходниках — уточнить» и добавь вопрос для уточнения.
4. Включи приёмы калибровки (встречный профиль, «откуда НЕ надо», 90-дневные задачи),
   где это уместно для типа плана.
5. Заверши разделом «Список пробелов» — чего не хватает в исходниках.
6. Ни одного запрещённого вопроса (см. системную инструкцию).
7. Не выдумывай факты о компании/кандидате, которых нет в документах.

{docs_text}"""


# --- Демо-режим (без ключей): каркас из методологии --------------------------

def demo_plan(kind: str, docs: list, vacancy_type: str) -> str:
    from intake_generator import BASE_BLOCKS, TYPE_EXTRA, check_red_flags
    L = []
    ap = L.append
    ap(f"# {PLAN_KINDS.get(kind, kind)} — ДЕМО-каркас")
    ap("")
    ap("> ⚠️ LLM не подключён (нет NVIDIA_NIM_API_KEY). Это каркас из методологии проекта "
       "без анализа ваших документов. Добавьте ключ в переменную окружения для полного режима.")
    ap("")
    if kind in ("intake", "interview_client"):
        for title, minutes, questions in BASE_BLOCKS:
            ap(f"## {title} ({minutes})")
            ap("")
            for q in questions:
                ap(f"- {q}")
                ap(f"  - ⚠️ Внимание: сверить с документами — данных может не быть; уточнить при расхождении.")
            ap("")
        ap(f"## Специфика типа «{TYPE_LABELS.get(vacancy_type, vacancy_type)}»")
        ap("")
        for q in TYPE_EXTRA.get(vacancy_type, TYPE_EXTRA["specialist"]):
            ap(f"- {q}")
        ap("")
    else:
        ap("## 1. Must-have: проверки")
        ap("")
        ap("- По одному вопросу на каждый must-have (одинаково всем кандидатам).")
        ap("  - ⚠️ Внимание: must-have из документов не извлечён в демо-режиме.")
        ap("## 2. Компетенции: STAR + дожимы")
        ap("")
        for fam, task in FAMILY_TASKS.items():
            ap(f"- **{fam}**: «Расскажите про случай, когда вы {task}. Что делали лично вы? Результат?»")
            ap("  - ⚠️ Внимание: проверять факты (роль, цифры), не слова-маркеры.")
        ap("")
    ap("## Список пробелов")
    ap("")
    ap("- В демо-режиме анализ исходников не выполнялся.")
    ap("")
    ap("---")
    ap("*Демо-каркас One Nego (docs/02, docs/05–07). Полный режим — с ключом NVIDIA NIM.*")
    return "\n".join(L)


# ---------------------------------------------------------------- job store

JOBS: dict = {}
JOBS_LOCK = threading.Lock()


def run_job(job_id: str, kind: str, docs: list, vacancy_type: str, extra: str, model: str):
    """Фоновая генерация плана. Результат кладётся в JOBS[job_id]."""
    with JOBS_LOCK:
        JOBS[job_id] = {"status": "running", "kind": kind, "started": time.time()}
    try:
        if NIM.available:
            messages = [
                {"role": "system", "content": SYSTEM_BASE},
                {"role": "user", "content": build_user_prompt(kind, docs, vacancy_type, extra)},
            ]
            try:
                plan = NIM.chat(messages, model=model)
                mode = "llm"
            except NimError as e:
                plan = (f"# Ошибка LLM\n\n{e}\n\n---\n\nНиже демо-каркас без анализа документов:\n\n"
                        + demo_plan(kind, docs, vacancy_type))
                mode = "demo_fallback"
        else:
            plan = demo_plan(kind, docs, vacancy_type)
            mode = "demo"
        with JOBS_LOCK:
            JOBS[job_id].update({"status": "done", "plan": plan, "mode": mode,
                                 "elapsed": round(time.time() - JOBS[job_id]["started"], 1)})
    except Exception as e:  # noqa: BLE001 — фон не должен падать
        with JOBS_LOCK:
            JOBS[job_id].update({"status": "error", "error": str(e)[:500],
                                 "elapsed": round(time.time() - JOBS[job_id]["started"], 1)})


# ---------------------------------------------------------------- HTTP

class Handler(BaseHTTPRequestHandler):
    server_version = "OneNegoAssist/1.0"

    def log_message(self, fmt, *args):  # компактный лог без секретов
        sys.stderr.write("[http] %s\n" % (fmt % args))

    # ---- helpers
    @staticmethod
    def _looks_utf8(raw: bytes) -> bool:
        try:
            raw.decode("utf-8")
            return True
        except UnicodeDecodeError:
            return False

    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    # ---- GET
    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self._send(200, INDEX_HTML.read_bytes(), "text/html; charset=utf-8")
        elif self.path == "/api/health":
            self._json(200, {"llm": NIM.available,
                             "model_env": bool(os.environ.get("NVIDIA_NIM_API_KEY") or os.environ.get("NVIDIA_NIM_API_KEYS")),
                             "keys": len(NIM.keys)})
        elif self.path.startswith("/api/job/"):
            job_id = self.path.rsplit("/", 1)[-1]
            with JOBS_LOCK:
                job = json.loads(json.dumps(JOBS.get(job_id, {"status": "unknown"}), ensure_ascii=False))
            self._json(200, job)
        else:
            self._json(404, {"error": "not found"})

    # ---- POST
    def do_POST(self):
        if self.path != "/api/plan":
            self._json(404, {"error": "not found"})
            return
        ctype = self.headers.get("Content-Type", "")
        kind, vacancy_type, extra, model = "intake", "specialist", "", DEFAULT_MODEL
        docs = []
        try:
            if ctype.startswith("multipart/form-data"):
                import email
                msg = email.message_from_bytes(
                    (f"Content-Type: {ctype}\r\nContent-Length: {self.headers.get('Content-Length')}\r\n\r\n"
                     ).encode() + self.rfile.read(int(self.headers.get("Content-Length"))))
                for part in msg.iter_parts() if hasattr(msg, "iter_parts") else msg.get_payload():
                    if not hasattr(part, "get_param"):
                        continue
                    name = part.get_param("name", header="content-disposition")
                    if name == "kind":
                        kind = part.get_payload(decode=True).decode("utf-8", errors="replace")
                    elif name == "vacancy_type":
                        vacancy_type = part.get_payload(decode=True).decode("utf-8", errors="replace")
                    elif name == "extra":
                        extra = part.get_payload(decode=True).decode("utf-8", errors="replace")
                    elif name == "model":
                        model = part.get_payload(decode=True).decode("utf-8", errors="replace").strip() or DEFAULT_MODEL
                    elif name == "files":
                        fname = part.get_filename() or f"upload-{len(docs)+1}.txt"
                        data = part.get_payload(decode=True) or b""
                        if data:
                            safe = UPLOAD_DIR / f"{uuid.uuid4().hex[:8]}_{re.sub(r'[^\\w.-]+', '_', fname)}"
                            safe.write_bytes(data)
                            docs.append((fname, extract_text(safe)))
            else:
                raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                data = json.loads(raw.decode("utf-8") if not raw or self._looks_utf8(raw)
                                  else raw.decode("cp1251", errors="replace"))
                kind = data.get("kind", kind)
                vacancy_type = data.get("vacancy_type", vacancy_type)
                extra = data.get("extra", "")
                model = data.get("model", model)
                for f in data.get("texts", []):
                    docs.append((f.get("name", "text"), f.get("text", "")))
        except Exception as e:  # noqa: BLE001
            self._json(400, {"error": f"Не удалось разобрать запрос: {e}"})
            return

        if not docs:
            self._json(400, {"error": "Загрузите хотя бы один документ или вставьте текст заявки"})
            return

        job_id = uuid.uuid4().hex[:12]
        threading.Thread(target=run_job, args=(job_id, kind, docs, vacancy_type, extra, model),
                         daemon=True).start()
        self._json(200, {"job": job_id})


def main():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description="One Nego Assistant — веб-инструмент планов (NVIDIA NIM)")
    ap.add_argument("--port", type=int, default=8770)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    args = ap.parse_args()

    addr = ("127.0.0.1", args.port)
    httpd = HTTPServer(addr, Handler)
    url = f"http://127.0.0.1:{args.port}"
    mode = "LLM: ON (%d ключ(ей))" % len(NIM.keys) if NIM.available else "ДЕМО-режим (LLM выключен: нет ключа)"
    print(f"One Nego Assistant → {url}  [{mode}]")
    print(f"Модель: {args.model}")
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nОстановлено.")


if __name__ == "__main__":
    main()
