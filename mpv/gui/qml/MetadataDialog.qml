import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

Popup {
    id: dialog
    objectName: 'metadata-dialog'
    parent: Overlay.overlay
    anchors.centerIn: parent
    property string showKey: ''
    property var info: ({})
    property var results: []
    property bool searched: false
    property string searchText: ''
    property string titleText: ''
    property int searchRequest: 0
    property int bindRequest: 0
    property bool searching: false
    property bool binding: false
    readonly property bool busy: searching || binding
    property string errorText: ''
    width: 560
    height: Math.min(parent ? parent.height - 48 : 620, 620)
    padding: 24
    focus: true
    modal: true
    onOpened: reload()
    onClosed: cancelBusy()
    onShowKeyChanged: if (visible) close()
    Component.onDestruction: {
        const number = searchRequest || bindRequest
        if (number && typeof app !== 'undefined' && app)
            app.cancelMetadataRequests(number)
    }

    function tr(s) { return app.translations[s] || s }

    function cancelBusy() {
        const number = searchRequest || bindRequest
        if (number) app.cancelMetadataRequests(number)
        searchRequest = 0
        bindRequest = 0
        searching = false
        binding = false
        errorText = ''
    }

    function reload() {
        dialog.info = app.metadataInfo(showKey) || ({})
        titleField.text = dialog.info.displayTitle || dialog.info.title || ''
        titleField.cursorPosition = 0
        dialog.titleText = titleField.text
    }

    function openFor() {
        dialog.cancelBusy()
        dialog.reload()
        searchField.text = dialog.info.baseTitle || dialog.info.displayTitle || ''
        searchField.cursorPosition = 0
        dialog.searchText = searchField.text
        dialog.results = []
        dialog.searched = false
        dialog.open()
    }

    function findTitles() {
        const query = searchField.text.trim()
        if (!query || binding || (searching && query === searchText)) return
        searchText = query
        results = []
        searched = false
        errorText = ''
        searching = true
        searchRequest = app.requestMetadataSearch(showKey, query)
        if (!searchRequest) {
            searching = false
            errorText = tr('Не удалось выполнить поиск в TMDB')
        }
    }

    function selectResult(tmdbId) {
        if (busy) return
        errorText = ''
        binding = true
        bindRequest = app.requestMetadataBind(showKey, tmdbId, '')
        if (!bindRequest) {
            binding = false
            errorText = tr('Не удалось обновить метаданные')
        }
    }

    function editSearch(text) {
        if (searching) cancelBusy()
        searchText = text.trim()
        results = []
        searched = false
        errorText = ''
    }

    Connections {
        target: app
        function onMetadataSearchReady(number, showId, query, rows, error) {
            if (!dialog.visible || number !== dialog.searchRequest || showId !== dialog.showKey
                    || query !== searchField.text.trim()) return
            dialog.searching = false
            dialog.searchRequest = 0
            dialog.errorText = error
            dialog.results = rows
            dialog.searched = !error
        }
        function onMetadataBindReady(number, showId, success, error) {
            if (!dialog.visible || number !== dialog.bindRequest || showId !== dialog.showKey) return
            dialog.binding = false
            dialog.bindRequest = 0
            dialog.errorText = error
            if (success) dialog.reload()
        }
    }

    function saveTitle() {
        dialog.titleText = titleField.text.trim()
        if (app.saveMetadataTitle(showKey, dialog.titleText))
            dialog.reload()
    }

    background: Rectangle {
        color: app.theme.colors.panelAlt
        radius: 22
        border.color: app.theme.colors.raisedHover
    }
    Overlay.modal: Rectangle { color: app.theme.colors.overlay }
    contentItem: ColumnLayout {
        spacing: 12
        RowLayout {
            Text {
                Layout.fillWidth: true
                text: (app.translations['Метаданные'] || 'Метаданные')
                font.family: T.family; font.pixelSize: 25; font.bold: true
                color: app.theme.colors.ink
            }
            IconButton { glyph: 'close'; hint: (app.translations['Закрыть'] || 'Закрыть'); flatStyle: true; onClicked: dialog.close() }
        }
        Text {
            Layout.fillWidth: true
            text: dialog.info.hasOverride ? (app.translations['Ручная привязка TMDB'] || 'Ручная привязка TMDB') : (app.translations['Автоматический выбор TMDB'] || 'Автоматический выбор TMDB')
            color: app.theme.colors.muted
            font.family: T.family; font.pixelSize: 14
        }
        RowLayout {
            spacing: 8
            TextField {
                id: searchField
                Layout.fillWidth: true; Layout.preferredHeight: 44; leftPadding: 14
                font.family: T.family; font.pixelSize: 15; color: app.theme.colors.ink
                placeholderText: (app.translations['Название для поиска в TMDB'] || 'Название для поиска в TMDB')
                placeholderTextColor: app.theme.colors.muted
                maximumLength: 200; selectByMouse: true
                background: Rectangle {
                    radius: 12; color: app.theme.colors.bg
                    border.color: searchField.activeFocus ? app.theme.colors.accent : app.theme.colors.raised
                }
                enabled: !dialog.binding
                onTextEdited: dialog.editSearch(text)
                onAccepted: dialog.findTitles()
            }
            UiButton {
                objectName: 'metadata-search'
                text: dialog.tr('Найти'); glyph: 'search'; primary: true
                enabled: !dialog.binding && !!searchField.text.trim()
                         && (!dialog.searching || searchField.text.trim() !== dialog.searchText)
                onClicked: dialog.findTitles()
            }
        }
        RowLayout {
            visible: dialog.busy || !!dialog.errorText
            Layout.fillWidth: true
            spacing: 8
            BusyIndicator {
                visible: dialog.busy
                running: dialog.busy
                implicitWidth: 24; implicitHeight: 24
            }
            Text {
                objectName: 'metadata-status'
                Layout.fillWidth: true
                wrapMode: Text.Wrap
                textFormat: Text.PlainText
                text: dialog.searching ? dialog.tr('Поиск…') :
                      dialog.binding ? dialog.tr('Загрузка…') : dialog.errorText
                color: dialog.errorText ? app.theme.colors.gold : app.theme.colors.muted
                font.family: T.family; font.pixelSize: 13
            }
            UiButton {
                objectName: 'metadata-cancel'
                visible: dialog.busy
                text: dialog.tr('Отмена')
                onClicked: dialog.cancelBusy()
            }
        }
        Text {
            visible: dialog.results.length === 0
            opacity: dialog.busy || dialog.errorText ? 0 : 1
            Layout.fillWidth: true; Layout.fillHeight: true
            horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
            wrapMode: Text.Wrap
            text: !dialog.searched ? (app.translations['Введите название и нажмите «Найти»'] || 'Введите название и нажмите «Найти»') : (app.translations['Ничего не найдено'] || 'Ничего не найдено')
            color: app.theme.colors.muted
            font.family: T.family; font.pixelSize: 15
        }
        ListView {
            id: resultsList
            visible: dialog.results.length > 0
            Layout.fillWidth: true; Layout.fillHeight: true
            clip: true; spacing: 8
            model: dialog.results
            ScrollBar.vertical: ScrollBar {}
            delegate: Rectangle {
                required property var modelData
                width: resultsList.width - 8
                implicitHeight: card.implicitHeight + 24
                radius: 14
                color: app.theme.colors.panel
                border.color: app.theme.colors.raised
                ColumnLayout {
                    id: card
                    anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 12
                    spacing: 4
                    RowLayout {
                        Layout.fillWidth: true; spacing: 8
                        Text {
                            Layout.fillWidth: true
                            text: String(modelData.title || '')
                            elide: Text.ElideRight; textFormat: Text.PlainText
                            font.family: T.family; font.pixelSize: 16; font.bold: true
                            color: app.theme.colors.ink
                        }
                        Text {
                            visible: !!modelData.year
                            text: String(modelData.year || '')
                            font.family: T.family; font.pixelSize: 14
                            color: app.theme.colors.muted
                        }
                    }
                    Text {
                        visible: !!modelData.originalTitle && modelData.originalTitle !== modelData.title
                        Layout.fillWidth: true
                        text: String(modelData.originalTitle || '')
                        elide: Text.ElideRight; textFormat: Text.PlainText
                        font.family: T.family; font.pixelSize: 13
                        color: app.theme.colors.muted
                    }
                    Text {
                        visible: !!modelData.overview
                        Layout.fillWidth: true
                        text: String(modelData.overview || '')
                        wrapMode: Text.Wrap; maximumLineCount: 2; elide: Text.ElideRight
                        font.family: T.family; font.pixelSize: 13
                        color: app.theme.colors.muted
                    }
                    RowLayout {
                        Layout.fillWidth: true; Layout.topMargin: 4
                        Item { Layout.fillWidth: true }
                        UiButton {
                            objectName: 'metadata-select'
                            text: dialog.tr('Выбрать'); primary: true
                            enabled: !dialog.busy
                            onClicked: dialog.selectResult(modelData.id)
                        }
                    }
                }
            }
        }
        RowLayout {
            spacing: 8
            TextField {
                id: titleField
                Layout.fillWidth: true; Layout.preferredHeight: 44; leftPadding: 14
                font.family: T.family; font.pixelSize: 15; color: app.theme.colors.ink
                placeholderText: (app.translations['Название для отображения'] || 'Название для отображения')
                placeholderTextColor: app.theme.colors.muted
                maximumLength: 200; selectByMouse: true
                background: Rectangle {
                    radius: 12; color: app.theme.colors.bg
                    border.color: titleField.activeFocus ? app.theme.colors.accent : app.theme.colors.raised
                }
                enabled: !dialog.busy
                onTextEdited: dialog.titleText = text
                onAccepted: dialog.saveTitle()
            }
            UiButton {
                text: (app.translations['Сохранить название'] || 'Сохранить название')
                enabled: !dialog.busy
                onClicked: dialog.saveTitle()
            }
        }
        RowLayout {
            spacing: 8
            UiButton {
                visible: !!dialog.info.hasOverride
                enabled: !dialog.busy
                text: (app.translations['Сбросить привязку'] || 'Сбросить привязку'); glyph: 'restart_alt'
                onClicked: {
                    if (app.resetMetadata(dialog.showKey))
                        dialog.close()
                }
            }
            Item { Layout.fillWidth: true }
            UiButton { text: (app.translations['Готово'] || 'Готово'); primary: true; onClicked: dialog.close() }
        }
    }
}
