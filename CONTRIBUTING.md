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

## Проверка выпуска на Windows

Из корня проекта выполните `.\.venv\Scripts\python.exe -B -X utf8 mpv\gui\tests\windows_release.py --full`. Нужны Windows PowerShell, Python и доступ к PyPI для чистого окружения. Для локальных колёс PySide6 и shiboken6 той же версии задайте `BETTER_MPV_TEST_WHEELS` со значением пути к каталогу. Без `--full` тест проверит установку скриптов и обновление без скачивания пакетов. Этот короткий вариант входит в `check.bat --ci`.

Сценарий размещает проект в папке с пробелами и кириллицей, изолирует конфигурацию и состояние, запускает установленный QML с двумя синтетическими сериями. Проверяет сохранение файлов, открытие старой схемы SQLite, историю, позицию, язык, коллекции, экспорт и восстановление. Во время запуска центра сетевые подключения блокируются. Установка проходит с `-SkipShortcut`.

Для проверки ярлыка и F9 выполните `.\.venv\Scripts\python.exe -B -X utf8 mpv\gui\tests\windows_launch.py`. Нужны интерактивный сеанс Windows и mpv.exe в PATH. Тест создаёт ярлык во временной папке через `-ShortcutDir`, открывает его через оболочку Windows и передаёт команду `keypress F9` реальному mpv через IPC. Повторный вызов должен восстановить свёрнутое окно центра. Закрытие центра должно оставить плеер запущенным.

## Что остаётся локальным

Каждая отправленная ветка становится публичной. Перед push проверьте diff. Не коммитьте токены, `.env`, `mpv.local`, личные пути, медиафайлы, скачанные постеры, логи, базы просмотра, переносимые окружения (`python-runtime`, `.venv`), крупные локальные архивы и скриншоты настоящей библиотеки. Для скриншотов используйте временную тестовую библиотеку.

## Где что менять

| Область | Файлы |
|---|---|
| Экраны и оформление | `mpv/gui/qml/`, `mpv/gui/theme.py`, `mpv/gui/qml/theme.js` |
| Точка входа и привязки Qt | `mpv/gui/main.py`, `bridge.py`, `personal.py` |
| Библиотека, прогресс и представления | `mpv/gui/media.py`, `viewmodel.py`, `progress_view.py`, `library_model.py` |
| Метаданные и оценки серий | `mpv/gui/tmdb.py`, `episode_metadata.py`, `rating_heatmap.py`, `spoilers.py` |
| Рекомендации и ссылки карточек | `mpv/gui/picks.py`, `pick_cache.py`, `card_links.py`, `links.py` |
| Персональный календарь и уведомления | `mpv/gui/anilist.py`, `release_calendar.py`, `release_discovery.py`, `release_notifications.py` |
| Предпочтения аудио и субтитров | `mpv/gui/series_tracks.py` |
| Управление плеером: Qt-слоты, создание сеанса и очередь команд | `mpv/gui/playback_bridge.py` |
| Воспроизведение и автопереход | `mpv/gui/player.py`, `mpv/gui/night_next.lua` |
| Установка скриптов и настройки | `install.ps1`, `mpv/mpv.conf`, `mpv/script-opts/`, `mpv/gui/config.py`, `mpv/gui/journal.py` |
| Резервные копии и проверка данных журнала | `mpv/gui/backup.py`, `journal.py`, `journal_values.py`, `tests/test_personal.py` |
| Учёт времени просмотра | `mpv/scripts/watch_time.lua`, `mpv/gui/journal.py`, `tests/test_watch_time.py` |
| Офлайн-проверки | `mpv/gui/tests/test_*.py`, `startup_check.py`, `pipe_lifecycle.py` |
| Установочные и проверочные скрипты | `setup.bat`, `start.bat`, `check.bat`, `install.ps1` |

## Проверка окна на двух мониторах

Для локальной проверки без захвата рабочего стола запускайте из mpv/gui после настройки PATH как в check.bat. Перед каждым запуском задайте в отдельном процессе PowerShell $env:QT_SCALE_FACTOR равным 1, 1.25 или 1.5.

    ..\..\.venv\Scripts\python.exe -B -X utf8 -c "import main,sys,unittest; sys.path.insert(0,'tests'); unittest.main(module=None)" test_ui_personal.PersonalTests.test_external_search_layout_and_language test_ui_personal.PersonalTests.test_continue_heading_fits_toolbar test_ui.WindowTests.test_settings_keyboard_focus_and_scaling test_ui_playback.PlaybackTests.test_embedded_keys_and_countdown

На двух физических мониторах оставьте системные значения масштаба разными и уберите QT_SCALE_FACTOR. Используйте временный профиль с тестовыми видео.

1. Перенесите обычное и развёрнутое окно с первого экрана на второй и обратно. Сверьте боковое меню, заголовок, строку поиска и фокус клавиатуры на границе дисплеев.
2. Откройте меню внешнего поиска и дорожек у края каждого экрана. Проверьте края меню и попадание мыши по пунктам.
3. На втором дисплее запустите видео, нажмите F11 и Esc. Проверьте совпадение поверхности видео с окном, возврат на тот же дисплей и восстановление развёрнутого состояния.
4. Закройте центр на втором экране и запустите снова. Проверьте доступность заголовка и кнопок. Повторите после отключения второго монитора. Точные координаты прошлого сеанса приложение не сохраняет.
