import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Dialogs as Dialogs
import 'theme.js' as T

Item {
    id: root
    signal foldersRequested()
    Dialogs.FileDialog {
        id: csvPicker
        title: root.tr('Сохранить статистику')
        fileMode: Dialogs.FileDialog.SaveFile
        nameFilters: ['CSV (*.csv)']
        defaultSuffix: 'csv'
        onAccepted: app.exportStatisticsCsv(selectedFile.toString())
    }


    implicitHeight: 92
    readonly property bool libraryPage: ['continue', 'recent', 'movie', 'series', 'anime', 'library'].includes(app.page)
    readonly property bool searchFocused: searchField.activeFocus
    readonly property var trMap: app.translations
    function tr(source) { return trMap[source] || source }
    component Category: Button {
        id: category
        required property string section
        property int count: -1
        readonly property bool chosen: app.navSection === section ||
            (app.page === 'show' && !app.navSection && section === 'library')
        visible: section === 'continue' ? app.features.continuePage : app.features[section] !== false
        focusPolicy: Qt.StrongFocus
        hoverEnabled: true
        padding: 6
        implicitHeight: 42
        onClicked: app.navigate(section)
        Accessible.name: text + (count >= 0 ? ' (' + count + ')' : '')
        ToolTip.visible: hovered && count >= 0
        ToolTip.text: Accessible.name
        contentItem: Text {
            text: parent.text
            color: parent.hovered ? app.theme.colors.accent :
                (parent.chosen ? app.theme.colors.ink : app.theme.colors.ink2)
            font.family: T.family
            font.pixelSize: root.width < 980 ? 14 : 16
            font.weight: parent.chosen ? Font.Bold : Font.DemiBold
            verticalAlignment: Text.AlignVCenter
            horizontalAlignment: Text.AlignHCenter
        }
        background: Rectangle {
            color: T.transparent
            radius: T.radius
            border.width: parent.visualFocus ? 2 : 0
            border.color: app.theme.colors.accent
            Rectangle {
                anchors.horizontalCenter: parent.horizontalCenter
                anchors.bottom: parent.bottom
                width: 26
                height: 3
                radius: 2
                visible: category.chosen
                color: app.theme.colors.accent
            }
        }
    }

    RowLayout {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.topMargin: root.height < 120 ? 7 : 12
        spacing: root.width < 980 ? 8 : 18
        Category { section: 'continue'; text: root.tr('Главная'); count: app.counts.continue }
        Category { section: 'movie'; text: root.tr('Фильмы'); count: app.counts.movie }
        Category { section: 'series'; text: root.tr('Сериалы'); count: app.counts.series }
        Category { section: 'anime'; text: root.tr('Аниме'); count: app.counts.anime }
        Category { section: 'watchlist'; text: root.tr('Отложено') }
        Category { section: 'library'; text: root.tr('Вся библиотека'); count: app.counts.all }
        Item { Layout.fillWidth: true }
        Rectangle {
            id: searchBox
            visible: root.libraryPage || app.page === 'watchlist'
            Layout.preferredWidth: Math.min(278, Math.max(210, root.width - 620))
            Layout.preferredHeight: 42
            Layout.alignment: Qt.AlignVCenter
            radius: height / 2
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
                    placeholderText: app.page === 'watchlist' ? root.tr('Поиск в отложенном') : root.tr('Поиск по библиотеке')
                    placeholderTextColor: app.theme.colors.muted
                    font.family: T.family
                    font.pixelSize: 15
                    selectByMouse: true
                    selectionColor: app.theme.colors.accent
                    selectedTextColor: app.theme.colors.bg
                    verticalAlignment: TextInput.AlignVCenter
                    // Bound updates to one per frame. Further edits don't restart the timer.
                    Timer {
                        id: searchUpdate
                        interval: 16
                        onTriggered: searchField.applySearch()
                    }
                    function applySearch() {
                        searchUpdate.stop()
                        if (text !== app.search) app.setSearch(text)
                    }
                    onTextEdited: searchUpdate.start()
                    onAccepted: applySearch()
                    Keys.onEscapePressed: {
                        if (text.length > 0 || app.search.length > 0) {
                            searchUpdate.stop()
                            text = ''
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
                    hint: root.tr('Очистить поиск')
                    flatStyle: true
                    onClicked: app.clearSearch()
                }
            }
        }

    }

    RowLayout {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.bottomMargin: root.height < 120 ? 6 : 12
        spacing: 12

        IconButton {
            visible: app.page === 'show'
            glyph: 'arrow_back'
            hint: root.tr('Назад')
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
                objectName: "pageHeaderTitle"
                text: app.page === 'show' ? root.tr('Карточка') : app.page === 'library' && app.search.trim().length > 0 ? root.tr('Поиск') : app.headerTitle
                color: app.theme.colors.ink
                font.family: T.family
                font.pixelSize: app.page === 'show' ? 16 : root.width < 960 ? 22 : 26
                font.weight: Font.Bold
                font.letterSpacing: -0.5
                elide: Text.ElideRight
                maximumLineCount: 1
            }
            Text {
                textFormat: Text.PlainText
                Layout.fillWidth: true
                visible: app.page !== 'show'
                text: app.headerSubtitle
                color: app.theme.colors.muted
                font.family: T.family
                font.pixelSize: 13
                elide: Text.ElideRight
                maximumLineCount: 1
            }
        }

        UiButton {
            visible: ['library', 'recent', 'movie', 'series', 'anime', 'status', 'continue', 'storage'].includes(app.page)
            glyph: 'folder_open'
            text: root.tr('Папки библиотеки')
            implicitHeight: 42
            onClicked: root.foldersRequested()
        }

        UiButton {
            visible: app.page === 'stats'
            text: root.tr('Экспортировать CSV')
            glyph: 'file_download'
            onClicked: csvPicker.open()
        }
        RowLayout {
            visible: app.page === 'player' && app.playerPanel.running
            Rectangle {
                width: 9; height: 9; radius: 5
                color: app.playerPanel.connected ? app.theme.colors.accent : app.theme.colors.danger
            }
            Text {
                text: app.playerPanel.connected ? root.tr('IPC подключён') : root.tr('нет связи')
                font.family: T.family; font.pixelSize: 14; color: app.theme.colors.ink2
            }
        }
        ExternalSearch {
            visible: root.libraryPage
            Layout.preferredHeight: 42
            compact: root.width < 1020 || (root.width < 1120 && app.page === 'continue')
        }

        IconButton {
            spinning: app.refreshBusy
            glyph: app.refreshBusy ? 'autorenew' : 'refresh'
            hint: app.refreshBusy ? root.tr('Обновляю…') : root.tr('Обновить данные')
            visible: root.libraryPage
            enabled: !app.refreshBusy
            onClicked: app.manualRefresh()
        }
    }

    Connections {
        target: app
        // A pending edit must not reopen the library after navigation.
        function syncSearch() {
            searchUpdate.stop()
            if (searchField.text !== app.search)
                searchField.text = app.search
        }
        function onPageChanged() { syncSearch() }
        function onSearchChanged() { syncSearch() }
    }
}
