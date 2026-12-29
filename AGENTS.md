# Working on BetterMPV

These instructions apply to the whole repository. See [CONTRIBUTING.md](CONTRIBUTING.md) for the workflow and file map, [README.md](README.md) for Windows installation, and [VIEWING.md](mpv/gui/VIEWING.md) for the control center features.

## Start each task

- Check `git status -sb`, `git remote -v` and recent commits. Fetch the latest `origin/main` before starting new work. If offline, report the base you used and fetch again before publishing.
- Use one short-lived branch per task: `git switch -c feature/short-description --no-track origin/main`. Resume an existing task on its own branch.
- Preserve other people's changes, including uncommitted edits. Never discard work, force-push or push directly to `main`. If edits overlap, inspect both versions and ask the contributor only when the intended behavior is unclear.

## Preserve the shared app

- Keep changes focused. Preserve existing behavior, Russian UI labels, keyboard controls, settings, watch progress and history unless the task explicitly changes them.
- When bringing in another copy's features, compare files side by side and port one feature at a time. Follow the Python logic through the Qt bridge and QML controls. Never replace the shared checkout or the entire `mpv/gui/qml/` folder with an older copy.
- Reuse components in `mpv/gui/qml/` and the existing theme system in `mpv/gui/theme.py` / `qml/theme.js`. Keep unrelated visual changes out of playback and library fixes.
- Read paths, titles and user preferences from configuration, library data or the runtime source. Never hardcode a contributor's values in application logic or fallbacks.

## UI work

- Перед заметной переделкой интерфейса кратко предложи направление и объясни его простыми словами; уточняй только выбор, который меняет назначение или поведение интерфейса.
- Для UI-задач используй проектный skill `ui-ux-pro-max`, но проверяй, что рекомендации подходят нативному Windows-приложению на Qt Quick/QML. Не переноси веб- или мобильные паттерны в приложение автоматически.
- В каталоге навыка нет стека Qt Quick/QML: не подменяй его на `winui`, `wpf` или другой стек. Для Qt/QML бери только проверенные общие UX-рекомендации и явно отмечай, если подходящего технического совета нет.
- Сначала изучи существующие QML-компоненты и систему тем. Сохраняй текущие токены, все встроенные темы (Amber по умолчанию), типографику Manrope/Oswald и визуальную идентичность BetterMPV; не добавляй параллельную систему стилей без необходимости.
- Проверяй понятность при разных размерах окна и масштабировании Windows, клавиатурную навигацию и фокус, контраст, а также состояния загрузки, ошибки и пустого содержимого, если они относятся к изменению.
- По возможности проверь реально отрисованный интерфейс. Не заявляй о визуальной проверке, если приложение не запускалось или экран не был осмотрен.

## Verify changes

- Use `setup.bat` for a new checkout or changed dependencies. Use synthetic media and temporary configuration and state directories for tests. Keep real libraries, credentials and viewing databases untouched.
- Add regression coverage for behavior changes. Run focused tests while editing and `check.bat --ci` before submitting. It runs the offline Windows suite, startup check and named-pipe test. Report any failures or skipped checks.
- For UI changes, check empty and populated screens at 1020×700 and 1400×900, including long Russian titles. For playback changes, report separately whether you exercised real mpv. If live verification remains, give a short test plan and explain what the offline checks cannot establish.

## Publish safely

- Every branch is public. Stage specific files and inspect `git diff --cached`, `git diff --cached --check` and the complete branch diff against `origin/main`. Check images and other binary files separately.
- Exclude tokens, `.env`, `mpv.local`, personal paths, local mpv configuration, databases, logs, downloaded artwork, videos and real-library screenshots. Keep them out of issues, PR text and test output too.
- When authorized to publish, open a pull request into `main` using the [PR template](.github/pull_request_template.md). Describe how to verify the change, mention any overlap with another contributor's work and link the checks.
- Check the Windows result and resolve conflicts before merging. Merge only when authorized. Prefer a squash merge for one feature, then update the clean local `main` with `git pull --ff-only`.
