# Как вместе работать над BetterMPV

Основная ветка `main` должна оставаться рабочей. Для каждой задачи или исправления создавайте короткую отдельную ветку — так проще независимо работать и проверять изменения.

## Первый запуск из репозитория

Склонируйте свой репозиторий в новую папку, чтобы старая версия осталась для сравнения. В проекте используется вложенная структура: центр управления лежит в `mpv/gui`, скрипты mpv — в `mpv/scripts`, установщик для `%APPDATA%\mpv` — в `install.ps1`.

```powershell
git clone https://github.com/vusketta/better-mpv.git
Set-Location better-mpv
.\setup.bat
.\start.bat
```

`setup.bat` создаёт `.venv`, устанавливает `mpv\gui\requirements.txt` и проверяет PySide6. Для обычной установки в mpv с ярлыком на рабочем столе используйте `powershell -ExecutionPolicy Bypass -File .\install.ps1` (см. `README.md`).

## Перенос функций из другой версии

Создайте ветку от свежего `main`. Старую установку храните отдельно. Берите одну функцию за раз, сравнивайте затронутые файлы рядом и переносите только нужное. Например, для сравнения старой копии `player.py`:

```powershell
git switch -c feature/track-selection
git diff --no-index -- .\mpv\gui\player.py ..\previous-copy\mpv\gui\player.py
```

Команда только показывает различия; код выхода 1 означает, что файлы отличаются. Проверяйте связанные методы Python, вызовы моста и элементы QML вместе. Не заменяйте весь `mpv\gui\qml` более старой копией. Для изменений поведения добавляйте тест с синтетическими данными.

## Ежедневная работа

1. Начните с чистой ветки: получите изменения `origin/main` и создайте ветку с понятным именем.

   ```powershell
   git switch main
   git pull --ff-only
   git switch -c fix/subtitle-preview
   ```

2. Внесите изменения и запустите `check.bat --ci`. Он выполняет офлайн-тесты, проверку запуска и тест именованного канала Windows. Реальное воспроизведение проверяйте отдельно, если меняется mpv или Lua-скрипты.
3. Просмотрите `git diff`, добавьте только относящиеся к задаче файлы, проверьте `git diff --cached` и сделайте коммит:

   ```powershell
   git add -- mpv/gui/qml/Subtitles.qml mpv/gui/tests/test_ui.py
   git diff --cached
   git commit -m "Keep subtitle preview readable"
   git push -u origin HEAD
   ```

4. Откройте pull request в `main`, опишите воспроизведение и способ проверки. Если нужен другой участник — попросите посмотреть пересекающиеся изменения и результаты Windows-проверки. Конфликты решайте вместе; для одной функции предпочтителен squash merge.
5. Перед следующей задачей вернитесь в `main` и получите свежие изменения. Незаконченные правки сначала закоммитьте в ветке.

## Что остаётся локальным

Каждая отправленная ветка становится публичной. Перед push проверьте diff. Не коммитьте токены, `.env`, `mpv.local`, личные пути, медиафайлы, скачанные постеры, логи, базы просмотра, переносимые окружения (`python-runtime`, `.venv`), крупные локальные архивы и скриншоты настоящей библиотеки. Для скриншотов используйте временную тестовую библиотеку.

## Где что менять

| Область | Файлы |
|---|---|
| Экраны и оформление | `mpv/gui/qml/`, `mpv/gui/theme.py`, `mpv/gui/qml/theme.js` |
| Точка входа и привязки Qt | `mpv/gui/main.py`, `bridge.py`, `personal.py` |
| Библиотека, метаданные, представления | `mpv/gui/media.py`, `tmdb.py`, `viewmodel.py` |
| Воспроизведение и автопереход | `mpv/gui/player.py`, `mpv/gui/night_next.lua` |
| Установка скриптов и настройки | `install.ps1`, `mpv/mpv.conf`, `mpv/script-opts/`, `mpv/gui/config.py`, `mpv/gui/journal.py` |
| Учёт времени просмотра | `mpv/scripts/watch_time.lua`, `mpv/gui/journal.py`, `tests/test_watch_time.py` |
| Офлайн-проверки | `mpv/gui/tests/test_*.py`, `startup_check.py`, `pipe_lifecycle.py` |
| Установочные и проверочные скрипты | `setup.bat`, `start.bat`, `check.bat`, `install.ps1` |
