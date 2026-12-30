import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

Item {
    id: picks
    objectName: 'recommendation-shelf'
    property var cards: []
    property var history: []
    property var forward: []
    property var suppressed: new Set()
    property var softSuppressed: new Set()
    property var posters: ({})
    property int request: -1
    property string kind: 'series'
    property bool external: false
    property bool autoSource: false
    property string shownScope: ''
    property string shownAge: ''
    property var pickFilters: ({})
    property bool filtersInitialized: false
    property string requestedScope: ''
    readonly property string filterKey: (external ? 'online:' : 'local:') + kind
    readonly property var genreOptions: {
        // Refresh canonical options when the library or locale changes.
        const locale = app.languageId
        const facets = app.facets
        return app.pickFilterGenreChoices(external, kind)
    }
    readonly property var filterGenres: {
        const saved = pickFilters[filterKey] || ({})
        const keys = new Set(genreOptions.map(option => option.key))
        return (saved.genres || []).filter(key => keys.has(key)).sort()
    }
    readonly property string ageFilter: {
        const saved = pickFilters[filterKey] || ({})
        return ['', '0+', '6+', '12+', '16+', '18+', 'unknown'].includes(saved.age) ? saved.age : ''
    }
    readonly property string scope: filterKey + ':' + app.languageId + ':' +
        JSON.stringify([app.favoriteGenres.slice().sort(), filterGenres, ageFilter])
    onScopeChanged: if (filtersInitialized) filterRefresh.restart()
    Timer {
        id: filterRefresh
        interval: 0
        onTriggered: if (picks.requestedScope !== picks.scope) picks.refresh()
    }
    function saveFilterState() {
        if (picks.Window.window)
            picks.Window.window.picksState = {external: external, kind: kind, filters: pickFilters}
    }
    function applyFilters(genres, age) {
        const keys = new Set(genreOptions.map(option => option.key))
        const next = Array.from(new Set(genres.filter(key => keys.has(key)))).sort()
        if (next.join('|') === filterGenres.join('|') && age === ageFilter) return
        const clearedAge = !!ageFilter && !age &&
            next.join('|') === filterGenres.join('|')
        const fresh = Object.assign({}, pickFilters)
        fresh[filterKey] = {genres: next, age: age}
        pickFilters = fresh
        history = []
        forward = []
        saveFilterState()
        requestBatch(1, true, 0, clearedAge)
    }
    function genreCaption() {
        const prefix = tr('Жанры') + ': '
        if (!filterGenres.length) return prefix + tr('Все')
        if (filterGenres.length === 1) {
            const option = genreOptions.find(option => option.key === filterGenres[0])
            if (option) return prefix + option.label
        }
        return prefix + filterGenres.length
    }
    function ageCaption(age) { return age === 'unknown' ? tr('Не указан') : age || tr('Все') }
    function emptyTitle() {
        if (failed) return tr('Не удалось загрузить подборку')
        if (ageFilter && !exhausted)
            return tr(ageFilter === 'unknown' ? 'Нет вариантов без возрастной маркировки'
                                             : 'Нет новых вариантов с выбранным возрастом')
        if (emptyPage) return tr('Пока нет новых вариантов')
        if (exhausted) return tr('Все варианты показаны')
        return tr('Нет вариантов для этих фильтров')
    }
    function emptyDescription() {
        if (failed) return errorText
        if (ageFilter) {
            if (exhausted) return tr('В этой подборке больше нет новых вариантов.')
            if (emptyPage) return tr('Подходящие рейтинги на этой странице не найдены. Можно продолжить поиск или сбросить возраст.')
            return tr('Возрастная маркировка есть не у всех тайтлов. Сбросьте фильтр возраста или выберите другой рейтинг.')
        }
        if (emptyPage) return tr('На этой странице нет новых вариантов. Можно посмотреть дальше.')
        if (exhausted) return tr('В этой подборке больше нет новых вариантов.')
        return tr('Попробуйте другой тип контента или смените источник.')
    }
    function statusCaption() {
        if (loading) return ageFilter ? tr('Проверяем возрастные рейтинги…') :
                          tr(cards.length ? 'Обновляем подборку…' : 'Загрузка…')
        if (failed) return errorText
        if (emptyPage) return ageFilter
            ? tr('Подходящие рейтинги на этой странице не найдены. Можно продолжить поиск или сбросить возраст.')
            : tr('На этой странице нет новых вариантов. Можно посмотреть дальше.')
        if (exhausted && !forward.length && cards.length) return tr('Все варианты показаны') +
            (showBatchCount ? ' (' + cards.length + '/' + batchSize + ')' : '')
        if (ageFilter && cards.length) return tr(ageFilter === 'unknown' ? 'Возрастная маркировка не найдена'
                                              : 'Только варианты с подходящим возрастным рейтингом') +
            (showBatchCount ? ' (' + cards.length + '/' + batchSize + ')' : '')
        return tr(external ? 'Новое за пределами библиотеки' : 'Непросмотренное из вашей библиотеки') +
            (showBatchCount ? ' (' + cards.length + '/' + batchSize + ')' : '')
    }
    readonly property bool scopeReady: shownScope === scope
    property int requestedPage: 1
    property int nextPage: 0
    property bool loading: true
    property int progressRequest: -1
    property bool exhausted: false
    property bool emptyPage: false
    readonly property bool canReplay: cards.length > 0 && scopeReady && !forward.length && exhausted && !failed
    readonly property bool canFillBatch: external && scopeReady && !forward.length &&
        nextPage > 0 && cards.length > 0 && cards.length < batchSize
    readonly property bool showBatchCount: canFillBatch || (columns < batchSize && cards.length > columns)
    property bool replaceHistory: true
    property bool replacing: false
    property bool refillAfterLoad: false
    property bool replayAfterAgeReset: false
    readonly property int batchSize: app.pickBatchSize
    property string errorText: ''
    readonly property bool failed: errorText !== ''
    readonly property int columns: shelf.capacity
    function tr(s) { return app.translations[s] || s }
    readonly property var previewEntry: shelf.previewEntry
    readonly property string overviewIdentity: scopeReady && app.features.online && previewEntry &&
        !String(previewEntry.overview || '').trim() &&
        /^tmdb:(movie|tv):[1-9][0-9]{0,15}$/.test(previewEntry.identity || '') ? previewEntry.identity : ''
    readonly property string overviewKey: overviewIdentity ? app.languageId + '|' + overviewIdentity : ''
    property int overviewRequest: -1
    property string overviewText: ''
    property string overviewLocale: ''
    property string overviewStatus: ''
    property var overviewMemo: ({})
    onOverviewKeyChanged: {
        overviewTimer.stop()
        app.cancelPickOverview()
        overviewRequest = -1
        overviewText = ''
        overviewLocale = ''
        overviewStatus = overviewKey ? 'loading' : ''
        const known = overviewMemo[overviewKey]
        if (known) {
            overviewText = known.text
            overviewLocale = known.locale
            overviewStatus = 'ready'
        } else if (overviewKey) overviewTimer.restart()
    }
    Timer {
        id: overviewTimer
        interval: 250
        repeat: false
        onTriggered: {
            picks.overviewRequest = app.requestPickOverview(picks.overviewIdentity)
            if (picks.overviewRequest < 0) picks.overviewStatus = ''
        }
    }

    function requestBatch(page, replace, replacementLimit, allowAgeResetReplay) {
        request = -1
        retainedArt.stop()
        app.cancelPicks()
        requestedPage = page
        replaceHistory = replace
        replacing = !!replacementLimit
        refillAfterLoad = false
        replayAfterAgeReset = !!allowAgeResetReplay
        // Never show potentially age-inappropriate cards while switching
        // filters into or out of an age-limited scope. Preserve the existing
        // dimmed shelf during unrelated source/category changes.
        // Progressive refills in the same scope retain accepted cards.
        if (!scopeReady && (ageFilter || shownAge)) {
            cards = []
            history = []
            forward = []
            nextPage = 0
            exhausted = false
            emptyPage = false
        }
        loading = true
        errorText = ''
        requestedScope = scope
        request = app.requestPicks(external, kind, page, replacing ? replacementLimit : batchSize, filterGenres, ageFilter)
        // The retained cards still need their own artwork; cancellation of a
        // previous request must not strand their pending CDN jobs.
        if (replacing) app.warmPickPosters(cards)
    }
    function refill(page) {
        if (!scopeReady || !page || cards.length >= batchSize) return
        requestBatch(page, false, batchSize - cards.length)
    }
    function retry() {
        // A provider error can arrive after delivering a partial shelf.
        // Retry only its missing slots instead of replacing accepted cards.
        if (replacing || (scopeReady && progressRequest === request && cards.length))
            refill(requestedPage)
        else requestBatch(requestedPage, replaceHistory)
    }
    function refresh() { requestBatch(1, true) }
    function skipAndRefresh() {
        if (scopeReady && !loading && !failed && cards.length) app.skipPicks(cards)
        refresh()
    }
    function switchSource(online, type) {
        autoSource = false
        if (external === online && kind === type) return
        external = online
        kind = type
        saveFilterState()
        refresh()
    }
    function restart() {
        app.restartPicks(external, kind, filterGenres, ageFilter)
        softSuppressed = new Set()
        history = []
        forward = []
        // Keep the shelf readable while the explicit replay is being prepared.
        shownScope = ''
        refresh()
    }
    function visibleRows(rows) {
        return app.visiblePickRows(rows.filter(row => !suppressed.has(row.identity) &&
                                               !softSuppressed.has(row.identity)))
    }
    function showRemembered(rows) {
        cards = visibleRows(rows)
        app.warmPickPosters(cards)
        scroller.contentY = 0
        errorText = ''
        emptyPage = false
    }
    function next(explicitSkip) {
        if (loading || !scopeReady) return
        if (forward.length) {
            history = history.concat([cards]).slice(-12)
            showRemembered(forward[0])
            forward = forward.slice(1)
        } else if (canFillBatch) {
            // A bounded online search can finish with only a few matches.
            // Continue filling this shelf without penalizing the titles already
            // found or consuming a history slot. Full shelves page normally.
            refill(nextPage)
        } else if (nextPage) {
            if (explicitSkip && cards.length && !failed) app.skipPicks(cards)
            requestBatch(nextPage, false)
        }
    }
    function back() {
        if (loading || !scopeReady || !history.length) return
        forward = [cards].concat(forward)
        showRemembered(history[history.length - 1])
        history = history.slice(0, -1)
    }
    function remove(row, soft) {
        if (!row || !scopeReady) return
        if (soft) softSuppressed.add(row.identity)
        else suppressed.add(row.identity)
        const wasLoading = loading
        const remaining = visibleRows(cards)
        // Keep skeleton slots in place until any replacement arrives. Do not
        // turn a single dismissal into a new shelf or erase prior history.
        if (!wasLoading && nextPage && remaining.length < batchSize) loading = true
        cards = remaining
        history = history.map(visibleRows).filter(batch => batch.length)
        forward = forward.map(visibleRows).filter(batch => batch.length)
        if (wasLoading) refillAfterLoad = true
        else if (nextPage) refill(nextPage)
    }
    function add(row, watched, bookmark) {
        if (!row || !scopeReady) return
        if (row.url) {
            const key = app.addPick(row.kind || kind, row.title, row.url, watched, bookmark)
            if (!key) return
            if (watched) rating.ask(key, row.title)
            remove(row)
        } else if (bookmark) app.toggleWatchlist(row.key)
        else if (watched && app.hidePick(row.key)) {
            rating.ask(row.key, row.title)
            remove(row)
        }
    }

    Timer {
        id: retainedArt
        interval: 0
        repeat: false
        property int generation: -1
        onTriggered: {
            if (generation === picks.request && picks.scopeReady)
                app.warmPickPosters(picks.cards)
        }
    }
    RatingDialog { id: rating }
    Component.onCompleted: {
        const saved = picks.Window.window ? picks.Window.window.picksState : null
        autoSource = !saved
        external = !!app.features.online && (!saved || saved.external)
        kind = saved ? saved.kind : 'series'
        pickFilters = saved && saved.filters ? saved.filters : ({})
        filtersInitialized = true
        refresh()
    }
    Component.onDestruction: { app.cancelPickOverview(); app.cancelPicks() }
    Connections {
        target: app
        function showIncoming(number, incoming) {
            if (picks.replacing) {
                // Both progress and final messages include a stable prefix.
                // Keep all retained cards and append only distinct arrivals.
                const ids = new Set(picks.cards.map(row => row.identity))
                const additions = incoming.filter(row => {
                    if (ids.has(row.identity)) return false
                    ids.add(row.identity)
                    return true
                })
                picks.cards = picks.cards.concat(additions).slice(0, picks.batchSize)
                // The bridge schedules metadata's incoming block just after
                // this signal. Replace it with the whole current visible set.
                retainedArt.generation = number
                retainedArt.restart()
                return
            }
            if (picks.progressRequest === number) {
                picks.cards = incoming
                return
            }
            if (!picks.scopeReady) {
                picks.history = []
                picks.forward = []
                picks.cards = incoming
            } else if (incoming.length) {
                if (picks.cards.length)
                    picks.history = picks.history.concat([picks.cards]).slice(-12)
                if (picks.replaceHistory) picks.forward = []
                picks.cards = incoming
            }
            picks.shownScope = picks.scope
            picks.shownAge = picks.ageFilter
            if (incoming.length) scroller.contentY = 0
        }
        function onPicksProgress(number, rows) {
            if (number !== picks.request || !picks.loading || picks.requestedScope !== picks.scope) return
            showIncoming(number, picks.visibleRows(rows))
            picks.progressRequest = number
            picks.exhausted = false
            picks.emptyPage = false
        }
        function onPicksReady(number, rows, error, followingPage) {
            if (number !== picks.request || picks.requestedScope !== picks.scope) return
            if (error) {
                picks.replayAfterAgeReset = false
                picks.loading = false
                // A fresh profile with no TMDB credentials is useful locally.
                // A user-selected online source always explains the failure.
                if (picks.autoSource && picks.external && error === picks.tr('Токен TMDB не найден')) {
                    picks.switchSource(false, picks.kind)
                    return
                }
                if (!picks.scopeReady) {
                    // A failed new scope must not leave the disabled cards
                    // from an unrelated source/category obscuring the error.
                    picks.cards = []
                    picks.history = []
                    picks.forward = []
                    picks.nextPage = 0
                    picks.exhausted = false
                    picks.emptyPage = false
                }
                picks.errorText = error
                return
            }
            picks.autoSource = false
            const incoming = picks.visibleRows(rows)
            // Clearing age is an explicit action to recover the normal
            // shelf. If its previously viewed candidates are exhausted,
            // replay that scope once; do not loop or clear skip/dismiss data.
            const replay = picks.replayAfterAgeReset && !incoming.length && !followingPage &&
                app.hasSeenPicks(picks.external, picks.kind, picks.filterGenres, picks.ageFilter)
            picks.replayAfterAgeReset = false
            if (replay) {
                app.restartPicks(picks.external, picks.kind, picks.filterGenres, picks.ageFilter)
                picks.requestBatch(1, true)
                return
            }
            showIncoming(number, incoming)
            picks.nextPage = followingPage
            picks.emptyPage = !incoming.length && followingPage > 0
            picks.exhausted = !followingPage && (incoming.length > 0 || app.hasSeenPicks(picks.external, picks.kind, picks.filterGenres, picks.ageFilter))
            picks.errorText = ''
            picks.loading = false
            // A dismissal during an in-flight batch may have freed another
            // slot. Allow one follow-up refill for that explicit action only.
            const refill = picks.refillAfterLoad
            picks.refillAfterLoad = false
            if (refill && followingPage && picks.cards.length < picks.batchSize)
                picks.refill(followingPage)
        }
        function onPickPosterReady(identity, source, localUrl) {
            if (!identity || !source || !localUrl) return
            const key = identity + '|' + source
            if (picks.posters[key] === localUrl) return
            // A thumbnail changes one image binding, never the keyboard focus or shelf model.
            const fresh = Object.assign({}, picks.posters)
            if (Object.keys(fresh).length >= 128) delete fresh[Object.keys(fresh)[0]]
            fresh[key] = localUrl
            picks.posters = fresh
        }
        function onPickOverviewReady(number, identity, synopsis, locale, status) {
            if (number !== picks.overviewRequest || identity !== picks.overviewIdentity) return
            picks.overviewText = synopsis
            picks.overviewLocale = locale
            picks.overviewStatus = status
            if (status === 'ready' && synopsis && picks.overviewKey) {
                const memo = Object.assign({}, picks.overviewMemo)
                if (Object.keys(memo).length >= 64) delete memo[Object.keys(memo)[0]]
                memo[picks.overviewKey] = {text: synopsis, locale: locale}
                picks.overviewMemo = memo
            }
        }
        function onLanguageChanged() { picks.refresh() }
    }

    component Choice: Button {
        id: choice
        implicitWidth: label.implicitWidth + 26
        implicitHeight: 34
        hoverEnabled: true
        focusPolicy: Qt.StrongFocus
        Accessible.name: text
        contentItem: Text {
            id: label
            text: choice.text
            textFormat: Text.PlainText
            horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
            color: choice.checked ? app.theme.colors.accent : app.theme.colors.ink2
            font.family: T.family; font.pixelSize: 13
            font.weight: choice.checked ? Font.Bold : Font.Medium
        }
        background: Rectangle {
            radius: 7
            color: choice.checked ? app.theme.colors.selected :
                       choice.hovered ? app.theme.colors.hover : T.transparent
            border.width: choice.visualFocus ? 2 : 1
            border.color: choice.visualFocus ? app.theme.colors.ink :
                                choice.checked ? app.theme.colors.selectedBorder : T.transparent
        }
    }
    ColumnLayout {
        id: workspace
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 8
        width: Math.min(parent.width, 1520)
        spacing: 8
        readonly property bool showShelf: picks.loading || picks.cards.length > 0
        // Bound available height without referring back to actual card size.
        readonly property int galleryBudget: Math.max(100, height - controls.implicitHeight -
                                                            preview.panelHeight - 3 * spacing)
        ColumnLayout {
            id: controls
            Layout.fillWidth: true
            spacing: 8
            RowLayout {
                Layout.fillWidth: true
                spacing: 6
                Rectangle {
                    implicitWidth: sources.implicitWidth + 6
                    implicitHeight: 40
                    color: app.theme.colors.panel
                    radius: T.radius
                    Row {
                        id: sources; anchors.centerIn: parent; spacing: 2
                        Choice { objectName: 'picks-online'; text: picks.tr('Найти новое'); checked: picks.external
                            onClicked: picks.switchSource(true, picks.kind) }
                        Choice { objectName: 'picks-local'; text: picks.tr('Из библиотеки'); checked: !picks.external
                            onClicked: picks.switchSource(false, picks.kind) }
                    }
                }
                Item { Layout.fillWidth: true }
                Rectangle {
                    implicitWidth: kinds.implicitWidth + 6
                    implicitHeight: 40
                    color: app.theme.colors.panel
                    radius: T.radius
                    Row {
                        id: kinds; anchors.centerIn: parent; spacing: 2
                    Choice { objectName: 'picks-movie'; text: picks.tr('Фильмы'); checked: picks.kind === 'movie'
                        onClicked: picks.switchSource(picks.external, 'movie') }
                    Choice { objectName: 'picks-series'; text: picks.tr('Сериалы'); checked: picks.kind === 'series'
                        onClicked: picks.switchSource(picks.external, 'series') }
                    Choice { objectName: 'picks-anime'; text: picks.tr('Аниме'); checked: picks.kind === 'anime'
                        onClicked: picks.switchSource(picks.external, 'anime') }
                    }
                }
            }
            PickFilters { controller: picks }
            Rectangle { Layout.fillWidth: true; height: 1; color: app.theme.colors.line }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Rectangle {
                    Layout.preferredWidth: 3
                    Layout.preferredHeight: 29
                    radius: 1.5; color: app.theme.colors.accent
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 0
                    Text {
                        Layout.fillWidth: true
                        text: picks.tr('Для вас')
                        color: app.theme.colors.ink
                        font.family: T.family; font.pixelSize: 20; font.bold: true
                        elide: Text.ElideRight
                    }
                    Text {
                        objectName: 'picks-status'
                        Layout.fillWidth: true
                        text: picks.statusCaption()
                        color: picks.failed ? app.theme.colors.gold : app.theme.colors.muted
                        font.family: T.family; font.pixelSize: 12
                        textFormat: Text.PlainText; elide: Text.ElideRight
                        ToolTip.visible: truncated && statusHover.hovered
                        ToolTip.text: text
                        HoverHandler { id: statusHover }
                    }
                }
                IconButton {
                    objectName: 'picks-refresh'
                    visible: !picks.canReplay && (picks.loading || !!picks.cards.length)
                    implicitWidth: 36; implicitHeight: 36
                    glyph: 'refresh'; flatStyle: true
                    hint: picks.tr('Новая подборка')
                    enabled: !picks.loading && (!picks.scopeReady || !picks.exhausted || picks.failed)
                    onClicked: picks.skipAndRefresh()
                }
                IconButton {
                    objectName: 'picks-back'
                    visible: picks.loading || !!picks.cards.length || !!picks.history.length
                    implicitWidth: 36; implicitHeight: 36
                    glyph: 'arrow_back'
                    hint: picks.tr('Предыдущая подборка')
                    enabled: !picks.loading && picks.scopeReady && picks.history.length > 0
                    onClicked: picks.back()
                }
                UiButton {
                    objectName: 'picks-next'
                    visible: !picks.canReplay && (picks.loading || !!picks.cards.length)
                    implicitHeight: 36
                    glyph: 'arrow_forward'
                    primary: true
                    text: picks.tr('Показать ещё')
                    enabled: !picks.loading && picks.scopeReady && (picks.forward.length > 0 || picks.nextPage > 0)
                    onClicked: picks.next(true)
                }
                UiButton {
                    objectName: 'picks-restart'
                    visible: picks.canReplay
                    enabled: !picks.loading
                    implicitHeight: 36
                    glyph: 'replay'
                    text: picks.tr('Показать заново')
                    onClicked: picks.restart()
                }
                UiButton {
                    objectName: 'picks-retry'
                    visible: picks.failed && picks.cards.length > 0
                    implicitHeight: 36; text: picks.tr('Повторить')
                    onClicked: picks.retry()
                }
            }
        }
        Item {
            Layout.fillWidth: true; Layout.fillHeight: true
            // The description sits immediately below the posters on tall
            // windows; compact windows retain a scrollable gallery.
            Layout.preferredHeight: workspace.showShelf ? Math.min(workspace.galleryBudget, shelf.implicitHeight) : -1
            Layout.maximumHeight: workspace.showShelf ? Layout.preferredHeight : Number.POSITIVE_INFINITY
            Flickable {
                id: scroller
                objectName: 'picks-scroll'
                anchors.fill: parent
                visible: picks.loading || picks.cards.length > 0
                clip: true
                contentWidth: width
                contentHeight: shelf.implicitHeight
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: ScrollBar {
                    objectName: 'picks-scrollbar'
                    width: 7
                    policy: scroller.contentHeight > scroller.height + 1 ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
                }
                // Clamp the scroll position if a reflow removes the lower row;
                // when a keyboard control is focused, reveal it after layout.
                onContentHeightChanged: {
                    contentY = Math.max(0, Math.min(contentY, contentHeight - height))
                    updateFocusReveal()
                }
                onWidthChanged: updateFocusReveal()
                onHeightChanged: updateFocusReveal()
                function revealFocus() {
                    const win = scroller.Window.window
                    const focused = win ? win.activeFocusItem : null
                    let parent = focused
                    while (parent && parent !== shelf) parent = parent.parent
                    if (focused && parent === shelf) scroller.reveal(focused)
                }
                function updateFocusReveal() {
                    // Reveal immediately as each relevant geometry changes. A
                    // timer alone may be delayed behind the rendering pass,
                    // leaving keyboard focus below the clipped viewport.
                    revealFocus()
                    if (resizeFocus) resizeFocus.restart()
                }
                Timer {
                    id: resizeFocus
                    interval: 0
                    onTriggered: scroller.revealFocus()
                }
                function reveal(item) {
                    const top = item.mapToItem(scroller.contentItem, 0, 0).y
                    if (top + item.height > contentY + height)
                        contentY = Math.max(0, Math.min(contentHeight - height, top + item.height - height + 5))
                    else if (top < contentY) contentY = Math.max(0, top - 5)
                }
                Item {
                    id: shelf
                    objectName: 'picks-grid'
                    width: scroller.width
                    // Six cards at comfortable widths; compact viewports use
                    // two balanced rows of three. Reserve scrollbar breathing
                    // room and keep all slots independent of current results.
                    readonly property int columnSpacing: 16
                    readonly property int rowSpacing: 18
                    readonly property int sideInset: 9
                    readonly property int minCardWidth: 182
                    readonly property int maxCardWidth: 232
                    readonly property real usableWidth: Math.max(0, width - 2 * sideInset)
                    readonly property int fitted: Math.max(1, Math.floor((usableWidth + columnSpacing) /
                                                                         (minCardWidth + columnSpacing)))
                    readonly property int capacity: fitted >= picks.batchSize ? picks.batchSize : Math.min(3, fitted)
                    // On compact-height windows keep at least the first row,
                    // including its caption/actions, above the synopsis panel.
                    readonly property int captionHeight: leadCard ? leadCard.captionHeight : 88
                    readonly property int heightBoundWidth: Math.max(136,
                        Math.floor((workspace.galleryBudget - captionHeight - 1) / 1.5))
                    readonly property int cardWidth: Math.max(1, Math.min(maxCardWidth, heightBoundWidth,
                        Math.floor((usableWidth - (capacity - 1) * columnSpacing) / capacity)))
                    // Size from available space, not count; hiding just one
                    // item must not make all other posters jump in size.
                    readonly property int cardCount: Math.max(picks.cards.length, picks.loading ? picks.batchSize : 0)
                    readonly property int rowCount: Math.ceil(cardCount / capacity)
                    readonly property int baseColumns: rowCount ? Math.floor(cardCount / rowCount) : 0
                    readonly property int extra: rowCount ? cardCount % rowCount : 0
                    // Stable delegate references keep the preview in sync even as
                    // entries change in place. A hover wins over keyboard focus;
                    // neither is remembered after its card leaves the shelf.
                    property var previewItems: []
                    readonly property var previewEntry: {
                        let focused = null
                        for (const card of previewItems) {
                            if (card && card.previewHovered) return card.entry
                            if (card && card.previewFocused) focused = card.entry
                        }
                        return focused
                    }
                    property PickCard leadCard: null
                    readonly property real rowHeight: leadCard ? leadCard.implicitHeight : 0
                    implicitHeight: rowCount ? rowCount * rowHeight + (rowCount - 1) * rowSpacing : 0

                    // Rows differ by at most one card (4 => 2+2, 5 => 3+2).
                    // On wide screens the complete six-card shelf is one row.
                    function rowFor(index) {
                        const longCards = extra * (baseColumns + 1)
                        if (index < longCards)
                            return Math.floor(index / (baseColumns + 1))
                        return extra + Math.floor((index - longCards) / Math.max(1, baseColumns))
                    }
                    function firstInRow(row) {
                        return row * baseColumns + Math.min(row, extra)
                    }
                    function rowWidth(row) {
                        const n = baseColumns + (row < extra ? 1 : 0)
                        return n * cardWidth + Math.max(0, n - 1) * columnSpacing
                    }
                    // Keep the bounded delegates while unused slots are hidden.
                    // A partial refill otherwise recreates every visible item
                    // as its integer model expands and contracts, losing focus
                    // and restarting poster bindings for retained titles.
                    Repeater {
                        model: picks.batchSize
                        onItemAdded: (index, item) => {
                            if (index === 0) shelf.leadCard = item
                            shelf.previewItems = shelf.previewItems.concat([item])
                        }
                        onItemRemoved: (index, item) => {
                            if (item === shelf.leadCard) shelf.leadCard = null
                            shelf.previewItems = shelf.previewItems.filter(card => card !== item)
                        }
                        PickCard {
                            required property int index
                            visible: index < shelf.cardCount
                            readonly property int rowIndex: shelf.rowFor(index)
                            width: shelf.cardWidth
                            height: implicitHeight
                            x: Math.round((shelf.width - shelf.rowWidth(rowIndex)) / 2) +
                                (index - shelf.firstInRow(rowIndex)) * (width + shelf.columnSpacing)
                            y: rowIndex * (shelf.rowHeight + shelf.rowSpacing)
                            onYChanged: if (previewFocused) scroller.updateFocusReveal()
                            onHeightChanged: if (previewFocused) scroller.updateFocusReveal()
                            entry: picks.cards[index] || null
                            busy: !picks.scopeReady
                            showAge: !!picks.ageFilter
                            previewed: available && !!picks.previewEntry &&
                                       picks.previewEntry.identity === cardIdentity
                            posterPath: entry ? (entry.poster || picks.posters[entry.identity + '|' + entry.posterSource] || '') : ''
                            onRevealRequested: item => scroller.reveal(item)
                            onOpenRequested: {
                                if (!available) return
                                if (entry.url) Qt.openUrlExternally(entry.url)
                                else app.openShow(entry.key)
                            }
                            onAddRequested: (watched, bookmark) => picks.add(entry, watched, bookmark)
                            onSkipRequested: if (available && app.skipPicks([entry], true)) picks.remove(entry, true)
                            onDismissRequested: if (available && app.dismissPick(entry)) picks.remove(entry)
                        }
                    }
                }
            }
            ColumnLayout {
                objectName: 'picks-empty'
                visible: !picks.loading && !picks.cards.length
                anchors.centerIn: parent
                width: Math.min(450, parent.width - 24)
                spacing: 9
                UiIcon {
                    Layout.alignment: Qt.AlignHCenter
                    size: 31; color: app.theme.colors.accent
                    glyph: picks.failed ? 'cloud_off' : picks.exhausted ? 'done_all' : 'movie_filter'
                }
                Text {
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignHCenter
                    objectName: 'picks-empty-title'
                    text: picks.emptyTitle()
                    font.family: T.display; font.pixelSize: 25; font.bold: true
                    wrapMode: Text.Wrap
                    color: app.theme.colors.ink
                }
                Text {
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignHCenter
                    textFormat: Text.PlainText
                    objectName: 'picks-empty-description'
                    text: picks.emptyDescription()
                    font.family: T.family; font.pixelSize: 14
                    wrapMode: Text.Wrap
                    color: app.theme.colors.muted
                }
                RowLayout {
                    Layout.alignment: Qt.AlignHCenter
                    UiButton {
                        objectName: 'picks-empty-retry'
                        visible: picks.failed || picks.exhausted || picks.emptyPage
                        text: picks.tr(picks.failed ? 'Повторить' : picks.emptyPage ? 'Показать ещё' : 'Показать заново')
                        onClicked: picks.failed ? picks.retry()
                                                : picks.emptyPage ? picks.next() : picks.restart()
                    }
                    UiButton {
                        objectName: 'picks-empty-age-reset'
                        visible: !!picks.ageFilter
                        text: picks.tr('Сбросить возраст')
                        onClicked: picks.applyFilters(picks.filterGenres, '')
                    }
                    UiButton {
                        objectName: 'picks-empty-switch'
                        visible: !picks.ageFilter
                        text: picks.tr(picks.external ? 'Из библиотеки' : 'Найти новое')
                        onClicked: picks.switchSource(!picks.external, picks.kind)
                    }
                }
            }
        }
        // Reserve a small, fixed area below the scroll viewport so hovering
        // different titles changes text, never the positions of their cards.
        Rectangle {
            id: preview
            objectName: 'pick-preview'
            visible: picks.loading || picks.cards.length > 0
            Layout.fillWidth: true
            Layout.leftMargin: shelf.sideInset
            Layout.rightMargin: shelf.sideInset
            readonly property int panelHeight: picks.height >= 730 ? 120 : 96
            Layout.preferredHeight: panelHeight
            Layout.minimumHeight: Layout.preferredHeight
            Layout.maximumHeight: Layout.preferredHeight
            radius: T.radius
            color: app.theme.colors.panel
            border.color: app.theme.colors.line
            clip: true
            // Make the synopsis use the entire panel at any window width;
            // scale the type moderately without changing the reserved height.
            readonly property int descriptionSize: picks.width >= 1600 ? 16 : width >= 1100 ? 15 : 13
            readonly property var row: picks.previewEntry
            // Show only the general title synopsis; spoiler protection applies
            // to unwatched episode titles, ratings and frames, never used here.
            readonly property string synopsis: row ?
                String(row.overview || (picks.overviewIdentity === row.identity ? picks.overviewText : '') || '').replace(/\s+/g, ' ').trim() : ''
            readonly property string synopsisLocale: row ? (row.overviewLocale ||
                (picks.overviewIdentity === row.identity ? picks.overviewLocale : '') || '') : ''
            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 12
                spacing: 5
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 7
                    UiIcon {
                        size: 17; glyph: 'info_outline'
                        color: preview.row ? app.theme.colors.accent : app.theme.colors.muted
                    }
                    Text {
                        objectName: 'pick-preview-title'
                        Layout.fillWidth: true
                        text: preview.row ? preview.row.title : picks.tr('Краткое описание')
                        textFormat: Text.PlainText
                        font.family: T.family; font.pixelSize: preview.descriptionSize + 2; font.bold: true
                        color: app.theme.colors.ink
                        elide: Text.ElideRight
                    }
                    Text {
                        visible: !!preview.row
                        text: picks.tr('Краткое описание') + (preview.synopsisLocale &&
                            !preview.synopsisLocale.startsWith(app.languageId) ? ' · ' + preview.synopsisLocale.slice(0, 2).toUpperCase() : '')
                        color: app.theme.colors.muted
                        font.family: T.family; font.pixelSize: 12
                    }
                }
                Text {
                    objectName: 'pick-preview-description'
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    text: !preview.row ? picks.tr(picks.loading && !picks.cards.length ? 'Загрузка…' :
                          'Наведите на карточку или выберите её клавишей Tab.') :
                          preview.synopsis || picks.tr(picks.overviewStatus === 'loading' ? 'Загружаем описание…' :
                              picks.overviewStatus === 'error' ? 'Не удалось загрузить описание' : 'Нет описания')
                    textFormat: Text.PlainText
                    font.family: T.family; font.pixelSize: preview.descriptionSize
                    color: preview.synopsis ? app.theme.colors.ink2 : app.theme.colors.muted
                    horizontalAlignment: Text.AlignLeft
                    wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                    lineHeightMode: Text.FixedHeight
                    lineHeight: Math.max(19, preview.descriptionSize + 5)
                    maximumLineCount: Math.max(1, Math.floor(height / lineHeight))
                    elide: Text.ElideRight
                    clip: true
                }
            }
        }
        Item { Layout.fillHeight: true; visible: workspace.showShelf }
    }
}
