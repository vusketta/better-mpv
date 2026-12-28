import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

Item {
    id: picks
    property var cards: []
    property var previousGroups: []
    function tr(source) { return app.translations[source] || source }
    property int request: 0
    property string kind: 'series'
    property bool external: false
    property string status: ''
    property int nextPage: 0
    property bool loading: false
    property int skip: 0
    property var seen: new Set()
    property int pagesLeft: 0

    function refresh() {
        cards = []
        previousGroups = []
        seen = new Set()
        nextPage = external ? 1 : 0
        fill(0)
    }
    function fill(offset) {
        skip = offset
        pagesLeft = 3
        if (!external) {
            request = app.requestPicks(false, kind)
            return
        }
        advance()
    }
    function advance() {
        if (cards.length < skip + 3 && nextPage && pagesLeft > 0) {
            pagesLeft--
            loading = true
            status = tr('Загрузка…')
            request = app.requestPicks(true, kind, nextPage)
            return
        }
        if (skip && cards.length > skip) showNext(skip)
        skip = 0
        status = cards.length ? '' : tr('Нет подходящих вариантов')
    }
    function showNext(count) {
        const group = cards.slice(0, count)
        previousGroups = previousGroups.concat([group])
        const remaining = cards.slice(count)
        cards = external ? remaining : remaining.concat(group)
    }
    function goBack() {
        const group = previousGroups[previousGroups.length - 1]
        previousGroups = previousGroups.slice(0, -1)
        // Local recommendations rotate, so the earlier cards can still be in the queue.
        const rest = external ? cards : cards.filter(row => !group.some(prev => prev.key === row.key))
        cards = group.concat(rest)
        status = ''
        skip = 0
    }
    RatingDialog { id: rating }
    Component.onCompleted: refresh()
    Connections {
        target: app
        function onPicksReady(number, rows, error, nextPage) {
            if (number < picks.request) return
            picks.loading = false
            if (error) {
                picks.status = error
                return
            }
            picks.nextPage = nextPage
            if (!picks.external) {
                picks.cards = rows
                picks.status = rows.length ? '' : picks.tr('Нет подходящих вариантов')
                return
            }
            let fresh = rows.filter(row => {
                if (picks.seen.has(row.url)) return false
                picks.seen.add(row.url)
                return true
            })
            picks.cards = picks.cards.concat(fresh)
            picks.advance()
        }
    }
    ColumnLayout {
        anchors.fill: parent
        spacing: 5
        RowLayout {
            UiButton { text: picks.tr('Из библиотеки'); checked: !picks.external
                onClicked: { picks.external = false; picks.refresh() } }
            UiButton { text: picks.tr('Найти новое'); checked: picks.external
                onClicked: { picks.external = true; picks.refresh() } }
            Item { Layout.fillWidth: true }
            UiButton {
                objectName: 'picks-back'
                text: picks.tr('Назад')
                enabled: !picks.loading && picks.previousGroups.length > 0
                onClicked: picks.goBack()
            }
            UiButton {
                text: picks.tr('Показать ещё')
                enabled: !picks.loading && (picks.cards.length > 3 || picks.nextPage > 0)
                onClicked: {
                    if (picks.external) picks.fill(Math.min(3, picks.cards.length))
                    else picks.showNext(3)
                }
            }
        }
        RowLayout {
            UiButton { text: picks.tr('Фильмы'); checked: picks.kind === 'movie'
                onClicked: { picks.kind = 'movie'; picks.refresh() } }
            UiButton { text: picks.tr('Сериалы'); checked: picks.kind === 'series'
                onClicked: { picks.kind = 'series'; picks.refresh() } }
            UiButton { objectName: 'picks-anime'; text: picks.tr('Аниме'); checked: picks.kind === 'anime'
                onClicked: { picks.kind = 'anime'; picks.refresh() } }
        }
        Text {
            text: picks.tr('Любимые жанры')
            font.family: T.family
            font.pixelSize: 16
            color: app.theme.colors.ink
        }
        ListView {
            Layout.fillWidth: true
            Layout.preferredHeight: 65
            orientation: ListView.Horizontal
            clip: true
            spacing: 6
            ScrollBar.horizontal: ScrollBar {}
            model: Array.from(new Set((app.facets.genre || []).concat(app.favoriteGenres,
                app.languageId === 'en' ? ['Drama','Comedy','Thriller','Animation','Documentary'] :
                ['драма','комедия','триллер','мультфильм','документальный'])))
            delegate: UiButton {
                required property string modelData
                text: modelData
                checked: app.favoriteGenres.length > 0 && app.isFavoriteGenre(modelData)
                onClicked: { app.toggleGenre(modelData); picks.refresh() }
            }
        }
        Text {
            visible: picks.status.length > 0
            text: picks.status
            color: app.theme.colors.ink
            font.family: T.family
        }
        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 16
            Repeater {
                model: 3
                ColumnLayout {
                    id: card
                    enabled: !picks.loading
                    required property int index
                    readonly property var entry: picks.cards[index] || null
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    Layout.fillHeight: true
                    spacing: 5
                    function addToLibrary(watched) {
                        if (!entry) return
                        const key = app.addPick(picks.kind, entry.title, entry.url, watched)
                        if (!key) return
                        if (watched) rating.ask(key, entry.title)
                        removeCard()
                    }
                    function dismiss() {
                        if (entry && app.hidePick(entry.url || entry.key)) removeCard()
                    }
                    function removeCard() {
                        let next = picks.cards.slice()
                        const removed = next.splice(index, 1)[0]
                        if (!picks.external) {
                            picks.previousGroups = picks.previousGroups
                                .map(group => group.filter(row => row.key !== removed.key))
                                .filter(group => group.length > 0)
                        }
                        picks.cards = next
                        if (picks.external && next.length < 3) picks.fill(0)
                        else if (!next.length) picks.status = picks.tr('Нет подходящих вариантов')
                    }
                    Poster {
                        Layout.fillHeight: true
                        Layout.preferredWidth: Math.min(card.width, height * 2 / 3)
                        Layout.alignment: Qt.AlignHCenter
                        opacity: card.entry ? 1 : 0
                        path: card.entry ? card.entry.poster : ''
                        title: card.entry ? card.entry.title : ''
                        imageRadius: T.radius
                    }
                    Text {
                        Layout.fillWidth: true
                        text: card.entry ? card.entry.title : ''
                        textFormat: Text.PlainText
                        font.family: T.family
                        font.pixelSize: 17
                        font.bold: true
                        color: app.theme.colors.ink
                        elide: Text.ElideRight
                    }
                    Text {
                        Layout.fillWidth: true
                        text: card.entry ? [card.entry.year, card.entry.genres].filter(Boolean).join(' · ') : ''
                        textFormat: Text.PlainText
                        color: app.theme.colors.ink2
                        font.family: T.family
                        elide: Text.ElideRight
                    }
                    UiButton {
                        Layout.fillWidth: true
                        visible: !!card.entry && !!card.entry.url
                        primary: true
                        text: picks.tr('Добавить в библиотеку')
                        onClicked: card.addToLibrary(false)
                    }
                    UiButton {
                        Layout.fillWidth: true
                        visible: !!card.entry
                        primary: !picks.external
                        text: card.entry && card.entry.url ? 'TMDB ↗' : picks.tr('Открыть')
                        onClicked: card.entry.url ? Qt.openUrlExternally(card.entry.url) : app.openShow(card.entry.key)
                    }
                    UiButton {
                        Layout.fillWidth: true
                        visible: !!card.entry
                        text: picks.tr('Уже смотрел')
                        onClicked: {
                            if (picks.external) card.addToLibrary(true)
                            else if (app.hidePick(card.entry.key)) {
                                rating.ask(card.entry.key, card.entry.title)
                                card.removeCard()
                            }
                        }
                    }
                    UiButton {
                        Layout.fillWidth: true
                        visible: !!card.entry
                        text: picks.tr('Не интересно')
                        onClicked: card.dismiss()
                    }
                }
            }
        }
    }
}
