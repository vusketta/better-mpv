import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

Item {
    id: picks
    property var cards: []
    property var history: []
    property var forward: []
    property var suppressed: new Set()
    property int request: 0
    property string kind: 'series'
    property bool external: false
    property string shownScope: ''
    readonly property string scope: (external ? 'online:' : 'local:') + kind
    readonly property bool scopeReady: shownScope === scope
    property int requestedPage: 1
    property int nextPage: 0
    property bool loading: false
    property string status: ''
    property bool failed: false
    property bool replaceHistory: true
    readonly property real artBudget: Math.max(100, Math.min(290, (scroller.height - 180) * 2 / 3))
    function tr(source) { return app.translations[source] || source }

    // Always retain the last successful batch. If source/type changes, make
    // old actions inert until results for the selected filters arrive.
    function requestBatch(page, replace) {
        app.cancelPicks()
        requestedPage = page
        replaceHistory = replace
        loading = true
        failed = false
        status = tr('Загрузка…')
        debounce.restart()
    }
    function refresh() { requestBatch(1, true) }
    function visibleRows(rows) {
        return rows.filter(row => !suppressed.has(row.identity))
    }
    function next() {
        if (loading) return
        if (forward.length) {
            history = history.concat([cards])
            cards = visibleRows(forward[0])
            forward = forward.slice(1)
            status = ''
        } else if (nextPage) requestBatch(nextPage, false)
    }
    function back() {
        if (loading || !history.length) return
        forward = [cards].concat(forward)
        cards = visibleRows(history[history.length - 1])
        history = history.slice(0, -1)
        status = ''
        failed = false
    }
    function remove(row) {
        suppressed.add(row.identity)
        cards = visibleRows(cards)
        history = history.map(visibleRows).filter(group => group.length)
        forward = forward.map(visibleRows).filter(group => group.length)
        if (!cards.length && !loading) {
            if (nextPage || forward.length) next()
            else status = tr('Нет подходящих вариантов')
        }
    }
    function add(row, watched, bookmark) {
        if (!row) return
        if (row.url) {
            const key = app.addPick(row.kind || kind, row.title, row.url, watched, bookmark)
            if (!key) return
            if (watched) rating.ask(key, row.title)
            remove(row)
        } else if (bookmark) {
            app.toggleWatchlist(row.key)
        } else if (watched && app.hidePick(row.key)) {
            rating.ask(row.key, row.title)
            remove(row)
        }
    }

    Timer {
        id: debounce
        interval: 170
        onTriggered: picks.request = app.requestPicks(picks.external, picks.kind, picks.requestedPage)
    }
    RatingDialog { id: rating }
    Component.onCompleted: refresh()
    // The bridge generation is invalidated even if network has not returned.
    Component.onDestruction: app.cancelPicks()
    Connections {
        target: app
        function onPicksReady(number, rows, error, nextPage) {
            if (number !== picks.request) return
            picks.loading = false
            if (error) {
                picks.failed = true
                picks.status = error
                return
            }
            const incoming = picks.visibleRows(rows)
            if (picks.replaceHistory) {
                picks.history = []
                picks.forward = []
            } else if (incoming.length && picks.cards.length) {
                picks.history = picks.history.concat([picks.cards]).slice(-50)
            }
            if (picks.replaceHistory || incoming.length || !picks.cards.length)
                picks.cards = incoming
            picks.shownScope = picks.scope
            picks.nextPage = nextPage
            picks.status = incoming.length ? '' : picks.tr('Нет подходящих вариантов')
            picks.failed = false
        }
        function onLanguageChanged() { picks.refresh() }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 7

        RowLayout {
            Layout.fillWidth: true
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2
                Text {
                    Layout.fillWidth: true
                    text: picks.tr("Для вас")
                    color: app.theme.colors.ink
                    font.family: T.display
                    font.pixelSize: 23
                    font.bold: true
                    elide: Text.ElideRight
                }
                Text {
                    Layout.fillWidth: true
                    objectName: 'picks-status'
                    text: picks.status || picks.tr("На основе жанров, просмотров и ваших оценок")
                    color: picks.failed ? app.theme.colors.gold : app.theme.colors.muted
                    font.family: T.family
                    font.pixelSize: 13
                    elide: Text.ElideRight
                    ToolTip.visible: truncated && explainHover.hovered
                    ToolTip.text: text
                    HoverHandler { id: explainHover }
                }
            }
            UiButton {
                visible: picks.failed
                text: picks.tr('Повторить')
                onClicked: picks.requestBatch(picks.requestedPage, picks.replaceHistory)
            }
            UiButton {
                objectName: 'picks-back'
                glyph: 'arrow_back'
                text: picks.tr('Назад')
                enabled: !picks.loading && picks.scopeReady && picks.history.length > 0
                onClicked: picks.back()
            }
            UiButton {
                objectName: 'picks-next'
                glyph: 'arrow_forward'
                text: picks.tr('Показать ещё')
                enabled: !picks.loading && picks.scopeReady && (picks.forward.length > 0 || picks.nextPage > 0)
                onClicked: picks.next()
            }
            UiButton {
                objectName: 'picks-refresh'
                glyph: 'refresh'
                text: picks.tr("Обновить")
                enabled: !picks.loading
                onClicked: picks.refresh()
            }
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 5
            UiButton { objectName: 'picks-local'; text: picks.tr('Из библиотеки'); checked: !picks.external
                onClicked: { if (picks.external) { picks.external = false; picks.refresh() } } }
            UiButton { objectName: 'picks-online'; text: picks.tr('Найти новое'); checked: picks.external
                onClicked: { if (!picks.external) { picks.external = true; picks.refresh() } } }
            Item { Layout.fillWidth: true }
            UiButton { objectName: 'picks-movie'; text: picks.tr('Фильмы'); checked: picks.kind === 'movie'
                onClicked: { if (picks.kind !== 'movie') { picks.kind = 'movie'; picks.refresh() } } }
            UiButton { objectName: 'picks-series'; text: picks.tr('Сериалы'); checked: picks.kind === 'series'
                onClicked: { if (picks.kind !== 'series') { picks.kind = 'series'; picks.refresh() } } }
            UiButton { objectName: 'picks-anime'; text: picks.tr('Аниме'); checked: picks.kind === 'anime'
                onClicked: { if (picks.kind !== 'anime') { picks.kind = 'anime'; picks.refresh() } } }
        }
        RowLayout {
            Layout.fillWidth: true
            Text {
                text: picks.tr('Любимые жанры')
                font.family: T.family
                font.pixelSize: 13
                color: app.theme.colors.ink2
            }
            ListView {
                Layout.fillWidth: true
                Layout.preferredHeight: 48
                orientation: ListView.Horizontal
                clip: true
                spacing: 5
                ScrollBar.horizontal: ScrollBar {}
                model: app.pickGenreChoices((app.facets.genre || []).concat(app.favoriteGenres,
                    app.languageId === 'en' ? ['Drama','Comedy','Thriller','Animation','Documentary'] :
                    ['драма','комедия','триллер','мультфильм','документальный']))
                delegate: UiButton {
                    required property string modelData
                    objectName: 'pick-genre'
                    text: modelData
                    checked: app.favoriteGenres.length > 0 && app.isFavoriteGenre(modelData)
                    onClicked: { app.toggleGenre(modelData); picks.refresh() }
                }
            }
        }
        Flickable {
            id: scroller
            objectName: 'picks-scroll'
            function reveal(item) {
                const top = item.mapToItem(scroller.contentItem, 0, 0).y
                const bottom = top + item.height
                if (bottom > contentY + height)
                    contentY = Math.min(contentHeight - height, bottom - height + 6)
                else if (top < contentY)
                    contentY = Math.max(0, top - 6)
            }
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentWidth: width
            contentHeight: Math.max(height, grid.implicitHeight + 4)
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { width: 6 }
            GridLayout {
                id: grid
                width: Math.min(Math.max(0, scroller.width - 7), 3 * Math.max(224, picks.artBudget + 32) + 24)
                anchors.horizontalCenter: parent.horizontalCenter
                columns: width >= 650 ? 3 : width >= 410 ? 2 : 1
                columnSpacing: 12
                rowSpacing: 12
                Repeater {
                    model: picks.cards.length ? picks.cards.length : picks.loading ? 3 : 0
                    PickCard {
                        id: card
                        required property int index
                        entry: picks.cards[index] || null
                        busy: picks.shownScope !== picks.scope
                        artWidth: picks.artBudget
                        Layout.fillWidth: true
                        Layout.preferredWidth: Math.max(0, (grid.width - (grid.columns - 1) * grid.columnSpacing) / grid.columns)
                        Layout.maximumWidth: Layout.preferredWidth
                        onRevealRequested: function(item) { scroller.reveal(item) }
                        onOpenRequested: {
                            if (entry.url) Qt.openUrlExternally(entry.url)
                            else app.openShow(entry.key)
                        }
                        onAddRequested: function(watched, bookmark) { picks.add(entry, watched, bookmark) }
                        onDismissRequested: if (app.hidePick(entry.url || entry.key)) picks.remove(entry)
                    }
                }
            }
            EmptyState {
                anchors.centerIn: parent
                width: Math.min(parent.width, 420)
                visible: !picks.loading && !picks.cards.length && !picks.failed
                iconName: "auto_awesome"
                title: picks.tr("Нет подходящих вариантов")
                text: picks.external ? picks.tr("Поменяйте жанры или покажите ещё") : picks.tr("Попробуйте другой тип или найдите новое")
            }
        }
    }
}
