import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

Item {
    id: root
    signal foldersRequested()

    implicitHeight: 92
    readonly property bool libraryPage: ['continue', 'recent', 'movie', 'series', 'anime', 'library'].includes(app.page)
    readonly property string trackerQueryText: {
        let query = app.search.trim()
        if (query.length > 0) return query
        if (app.page === 'show' && app.selectedShow && app.selectedShow.id)
            return String(app.selectedShow.displayTitle || app.selectedShow.folder || '')
        if (app.page === 'player' && app.playerPanel && app.playerPanel.current)
            return String(app.playerPanel.current.showTitle || app.playerPanel.current.episodeTitle || '')
        return ''
    }
    readonly property string trackerHintText: trackerQueryText.length > 0
        ? 'Искать «' + trackerQueryText + '» на RuTracker'
        : 'Открыть поиск на RuTracker'

    function openTracker() {
        if (app.search.trim().length > 0) {
            app.openTrackerSearch(app.search)
            return
        }
        if (app.page === 'show' && app.selectedShow && app.selectedShow.id) {
            app.openTrackerForShow(app.selectedShow.id)
            return
        }
        if (app.page === 'player' && app.playerPanel && app.playerPanel.current) {
            app.openTrackerForCurrent()
            return
        }
        app.openTrackerSearch('')
    }

    RowLayout {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        spacing: 12

        IconButton {
            visible: app.page === 'show'
            glyph: 'arrow_back'
            hint: 'Назад'
            flatStyle: true
            onClicked: app.goBack()
        }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.minimumWidth: 120
            spacing: 2

            Text {
                textFormat: Text.PlainText
                Layout.fillWidth: true
                text: app.page === 'library' && app.search.trim().length > 0 ? 'Поиск' : app.headerTitle
                color: app.theme.colors.ink
                font.family: T.family
                font.pixelSize: 26
                font.weight: Font.Bold
                font.letterSpacing: -0.5
                elide: Text.ElideRight
                maximumLineCount: 1
            }
            Text {
                textFormat: Text.PlainText
                Layout.fillWidth: true
                text: app.headerSubtitle
                color: app.theme.colors.muted
                font.family: T.family
                font.pixelSize: 13
                elide: Text.ElideRight
                maximumLineCount: 1
            }
        }

        UiButton {
            visible: ['library', 'recent', 'movie', 'series', 'anime', 'status', 'continue'].includes(app.page)
            glyph: 'folder_open'
            text: 'Папки библиотеки'
            implicitHeight: 42
            onClicked: root.foldersRequested()
        }

        UiButton {
            id: trackerButton
            visible: root.libraryPage
            Layout.preferredHeight: 42
            implicitHeight: 42
            glyph: 'open_in_new'
            text: 'RuTracker'
            Accessible.name: root.trackerHintText
            ToolTip.visible: hovered
            ToolTip.delay: 450
            ToolTip.text: root.trackerHintText
            onClicked: root.openTracker()
        }

        // Поиск по всей библиотеке
        Rectangle {
            id: searchBox
            visible: root.libraryPage
            Layout.preferredWidth: Math.min(278, Math.max(170, root.width * 0.28))
            Layout.preferredHeight: 42
            Layout.alignment: Qt.AlignVCenter
            radius: T.radius
            color: app.theme.colors.panel
            border.width: 1
            border.color: searchField.activeFocus ? app.theme.colors.accent : app.theme.colors.raised
            Behavior on border.color { ColorAnimation { duration: T.speed } }

            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 12
                anchors.rightMargin: 4
                spacing: 6

                UiIcon {
                    glyph: 'search'
                    size: 20
                    color: searchField.activeFocus ? app.theme.colors.ink : app.theme.colors.muted
                    Layout.alignment: Qt.AlignVCenter
                }
                TextField {
                    id: searchField
                    Component.onCompleted: text = app.search
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    leftPadding: 0
                    rightPadding: 0
                    topPadding: 0
                    bottomPadding: 0
                    background: Item {}
                    color: app.theme.colors.ink
                    placeholderText: 'Поиск по библиотеке'
                    placeholderTextColor: app.theme.colors.muted
                    font.family: T.family
                    font.pixelSize: 15
                    selectByMouse: true
                    selectionColor: app.theme.colors.accent
                    selectedTextColor: app.theme.colors.bg
                    verticalAlignment: TextInput.AlignVCenter
                    onTextEdited: app.setSearch(text)
                    Keys.onEscapePressed: {
                        if (app.search.length > 0) {
                            app.clearSearch()
                            focus = false
                        }
                    }
                }
                IconButton {
                    visible: app.search.length > 0
                    Layout.preferredWidth: 34
                    Layout.preferredHeight: 34
                    implicitWidth: 34
                    implicitHeight: 34
                    glyph: 'close'
                    hint: 'Очистить поиск'
                    flatStyle: true
                    onClicked: app.clearSearch()
                }
            }
        }

        IconButton {
            spinning: app.refreshBusy
            glyph: app.refreshBusy ? 'autorenew' : 'refresh'
            hint: app.refreshBusy ? 'Обновляю…' : 'Обновить данные'
            visible: root.libraryPage
            enabled: !app.refreshBusy
            onClicked: app.manualRefresh()
        }
    }

    Connections {
        target: app
        function onSearchChanged() {
            if (searchField.text !== app.search)
                searchField.text = app.search
        }
    }
}
