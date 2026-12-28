import QtQuick
import QtQuick.Controls.Basic
import 'theme.js' as T

Rectangle {
    id: picker
    required property var current
    readonly property string currentPath: current.path || ''
    readonly property var labels: app.translations
    property int playingIndex: -1
    signal dismiss()
    width: Math.min(600, parent.width - 36)
    height: Math.min(parent.height - 110, 56 + 46 * Math.max(1, list.count))
    color: app.theme.colors.panel
    border.color: app.theme.colors.line

    function tr(source) { return labels[source] || source }
    function pathKey(path) { return String(path).split('\\').join('/').toLowerCase() }
    function refresh() {
        if (!visible) return
        const rows = app.playbackEpisodes()
        const key = pathKey(currentPath)
        const previous = list.model && list.model[playingIndex]
        const focused = previous && pathKey(previous.path) === key && list.model[list.currentIndex]
        const scroll = list.contentY - list.originY
        playingIndex = rows.findIndex(row => pathKey(row.path) === key)
        if (playingIndex < 0) { dismiss(); return }
        const selected = focused ? rows.findIndex(row => row.path === focused.path) : -1
        list.model = rows
        list.currentIndex = selected >= 0 ? selected : playingIndex
        if (selected >= 0) {
            // A progress update can arrive while the user is browsing another season.
            list.forceLayout()
            list.contentY = list.originY + Math.min(scroll, Math.max(0, list.contentHeight - list.height))
        } else {
            list.forceActiveFocus()
            Qt.callLater(() => { if (visible) list.positionViewAtIndex(list.currentIndex, ListView.Center) })
        }
    }
    function choose(index) {
        const row = list.model[index]
        if (!row || row.missing) return
        if (index !== playingIndex) app.playEpisode(row.path, current.showId, !!row.finished)
        dismiss()
    }
    onVisibleChanged: {
        if (visible) refresh()
        else list.model = []
    }
    onCurrentPathChanged: if (visible) refresh()
    Connections {
        target: app
        function onContinueShowsChanged() { picker.refresh() }
        function onSpoilersChanged() { picker.refresh() }
    }
    MouseArea { anchors.fill: parent }
    Text {
        x: 16; y: 12
        text: picker.tr('Выбрать серию')
        font.family: T.family; font.pixelSize: 16; font.bold: true
        color: app.theme.colors.ink
    }
    ListView {
        id: list
        objectName: 'cinema-episodes'
        anchors.fill: parent
        anchors.margins: 6
        anchors.topMargin: 44
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar {}
        Keys.onReturnPressed: picker.choose(currentIndex)
        Keys.onEnterPressed: picker.choose(currentIndex)
        delegate: UiButton {
            required property int index
            required property var modelData
            objectName: 'cinema-episode-' + index
            width: list.width - 10
            height: 46
            alignStart: true
            flatStyle: true
            checked: index === picker.playingIndex
            enabled: !modelData.missing
            glyph: checked ? 'play_arrow' : modelData.finished ? 'check' : 'movie'
            text: [modelData.label, modelData.offline ? picker.tr('Папка недоступна')
                     : modelData.missing ? picker.tr('Нет на диске') : '',
                   modelData.episodeTitle || modelData.filename].filter(Boolean).join(' · ')
            onClicked: picker.choose(index)
        }
    }
}
