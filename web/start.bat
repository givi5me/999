@echo off
rem One Nego Assistant — запуск веб-инструмента планов
rem Ключ NVIDIA NIM берётся из переменной окружения NVIDIA_NIM_API_KEY
rem (или NVIDIA_NIM_API_KEYS — несколько через запятую, пул с ротацией).
rem Если ключа нет — инструмент работает в демо-режиме (каркасы без LLM).

cd /d "%~dp0.."
python web\server.py --port 8770 %*
pause
