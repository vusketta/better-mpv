import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

Popup {
    id: dialog
    parent: Overlay.overlay
    anchors.centerIn: parent
    width: Math.min(540, parent ? parent.width - 48 : 540)
    padding: 24
    focus: true
    modal: true
    closePolicy: Popup.CloseOnEscape
    property string entryId: ''
    property bool isEdit: false
    property bool addToBacklog: false
    property bool fromSearch: false
    signal addedFromSearch(string title, string mediaKind)
    property string kind: 'series'
    property bool watched: false
    property bool confirmDelete: false
    property var info: ({})
    property var suggestions: []
    property int suggestionIndex: 0
    property bool suggestionsOpen: false
    property string suggestionQuery: ''
    property string suggestionKind: ''

    function clearSuggestions() {
        suggestionTimer.stop()
        suggestions = []
        suggestionIndex = 0
        suggestionsOpen = false
        suggestionQuery = ''
        suggestionKind = ''
    }

    function requestSuggestions() {
        var text = titleField.text.trim()
        clearSuggestions()
        if (text.length < 1 || !visible) return
        suggestionTimer.restart()
    }

    function applySuggestion(index) {
        if (index < 0 || index >= suggestions.length) return
        var item = suggestions[index]
        if (!item || !item.title) return
        var name = String(item.title)
        var year = String(item.year || '')
        if (addToBacklog && /^(18|19|20|21)\d{2}$/.test(year) && !name.endsWith(year) && !name.endsWith('(' + year + ')'))
            name += ' (' + year + ')'
        titleField.text = name
        titleField.cursorPosition = titleField.text.length
        confirmDelete = false
        clearSuggestions()
        titleField.forceActiveFocus()
    }

    function openFor(id, backlogMode, searchTitle, searchKind) {
        addToBacklog = !!backlogMode
        clearSuggestions()
        entryId = String(id || '')
        var entry = entryId ? (app.manualEntry(entryId) || ({})) : ({})
        info = entry
        isEdit = !!entry.id
        fromSearch = !isEdit && !addToBacklog && !!String(searchTitle || '').trim()
        kind = entry.kind || (fromSearch && ['movie', 'series', 'anime'].includes(searchKind) ? searchKind : 'series')
        watched = !!entry.watched
        titleField.text = entry.title || (fromSearch ? String(searchTitle).trim() : '')
        titleField.cursorPosition = fromSearch ? titleField.text.length : 0
        urlField.text = entry.url || ''
        urlField.cursorPosition = 0
        confirmDelete = false
        open()
    }

    onOpened: {
        if (fromSearch) {
            titleField.forceActiveFocus()
            requestSuggestions()
        }
    }
    onClosed: clearSuggestions()

    function save() {
        var saved = addToBacklog ? app.saveBacklogEntry(kind, titleField.text, urlField.text, watched)
                                 : app.saveManualEntry(entryId, kind, titleField.text, urlField.text, watched)
        if (saved) {
            close()
            if (fromSearch) addedFromSearch(titleField.text.trim(), kind)
        }
    }

    function remove() {
        if (!confirmDelete) {
            confirmDelete = true
            return
        }
        if (app.deleteManualEntry(entryId)) close()
    }

    Timer {
        id: suggestionTimer
        interval: 220
        repeat: false
        onTriggered: {
            var text = titleField.text.trim()
            if (!dialog.visible || !text.length) {
                dialog.clearSuggestions()
                return
            }
            dialog.suggestionQuery = text
            dialog.suggestionKind = dialog.kind
            app.requestTitleSuggestions(text, dialog.kind)
        }
    }
    Connections {
        target: app
        function onTitleSuggestionsReady(query, kind, items) {
            if (!dialog.visible || query !== dialog.suggestionQuery || kind !== dialog.suggestionKind) return
            if (titleField.text.trim() !== query || dialog.kind !== kind) return
            var list = []
            var source = items || []
            for (var i = 0; i < source.length; i++) {
                var item = source[i] || ({})
                list.push({
                    title: String(item.title || ''),
                    year: String(item.year || ''),
                    originalTitle: String(item.originalTitle || ''),
                })
            }
            dialog.suggestions = list
            dialog.suggestionIndex = 0
            dialog.suggestionsOpen = list.length > 0
        }
    }
    Overlay.modal: Rectangle { color: app.theme.colors.overlay }
    background: Rectangle {
        color: app.theme.colors.panelAlt
        radius: 22
        border.color: app.theme.colors.raisedHover
    }
    contentItem: ColumnLayout {
        spacing: 14
        RowLayout {
            Layout.fillWidth: true
            Text {
                Layout.fillWidth: true
                text: dialog.isEdit ? (app.translations['Изменить запись'] || 'Изменить запись') : (app.translations['Добавить без файла'] || 'Добавить без файла')
                color: app.theme.colors.ink
                font.family: T.family
                font.pixelSize: 25
                font.bold: true
                textFormat: Text.PlainText
                elide: Text.ElideRight
            }
            IconButton {
                glyph: 'close'; hint: (app.translations['Закрыть'] || 'Закрыть'); flatStyle: true
                onClicked: dialog.close()
            }
        }
        Text {
            Layout.fillWidth: true
            text: (app.translations['Запись без видеофайла: отметка просмотра и ссылка сохраняются локально.'] || 'Запись без видеофайла: отметка просмотра и ссылка сохраняются локально.')
            color: app.theme.colors.muted
            font.family: T.family
            font.pixelSize: 13
            wrapMode: Text.WordWrap
        }
        RowLayout {
            spacing: 8
            Repeater {
                model: [
                    { value: 'series', label: (app.translations['Сериал'] || 'Сериал') },
                    { value: 'anime', label: (app.translations['Аниме'] || 'Аниме') },
                    { value: 'movie', label: (app.translations['Фильм'] || 'Фильм') }
                ]
                UiButton {
                    required property var modelData
                    objectName: 'manual-kind-' + modelData.value
                    text: modelData.label
                    checked: dialog.kind === modelData.value
                    onClicked: {
                        if (dialog.kind === modelData.value) return
                        dialog.kind = modelData.value
                        dialog.confirmDelete = false
                        dialog.requestSuggestions()
                    }
                }
            }
        }
        TextField {
            id: titleField
            Layout.fillWidth: true
            Layout.preferredHeight: 44
            leftPadding: 14
            placeholderText: (app.translations['Название'] || 'Название')
            font.family: T.family
            font.pixelSize: 15
            color: app.theme.colors.ink
            placeholderTextColor: app.theme.colors.muted
            maximumLength: 200
            selectByMouse: true
            onTextEdited: {
                dialog.confirmDelete = false
                dialog.requestSuggestions()
            }
            onAccepted: {
                if (dialog.suggestionsOpen && dialog.suggestions.length > 0) {
                    dialog.applySuggestion(dialog.suggestionIndex)
                } else {
                    dialog.save()
                }
            }
            Keys.onPressed: function(event) {
                if (event.key === Qt.Key_Down && dialog.suggestionsOpen && dialog.suggestions.length > 0) {
                    dialog.suggestionIndex = Math.min(dialog.suggestions.length - 1, dialog.suggestionIndex + 1)
                    event.accepted = true
                } else if (event.key === Qt.Key_Up && dialog.suggestionsOpen && dialog.suggestions.length > 0) {
                    dialog.suggestionIndex = Math.max(0, dialog.suggestionIndex - 1)
                    event.accepted = true
                } else if (event.key === Qt.Key_Tab && dialog.suggestionsOpen && dialog.suggestions.length > 0) {
                    dialog.applySuggestion(dialog.suggestionIndex)
                    event.accepted = true
                } else if (event.key === Qt.Key_Escape) {
                    if (dialog.suggestionsOpen) {
                        dialog.clearSuggestions()
                        event.accepted = true
                    } else {
                        dialog.close()
                    }
                }
            }
            background: Rectangle {
                radius: 12
                color: app.theme.colors.bg
                border.color: titleField.activeFocus ? app.theme.colors.accent : app.theme.colors.raised
            }
        }
        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: visible ? suggestionColumn.implicitHeight + 8 : 0
            visible: dialog.suggestionsOpen && dialog.suggestions.length > 0
            radius: 12
            color: app.theme.colors.panel
            border.color: app.theme.colors.raised
            clip: true
            Column {
                id: suggestionColumn
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.margins: 4
                spacing: 2
                Repeater {
                    model: dialog.suggestions
                    delegate: Rectangle {
                        id: suggestionRow
                        required property int index
                        required property var modelData
                        width: suggestionColumn.width
                        height: 42
                        radius: 8
                        color: index === dialog.suggestionIndex ? app.theme.colors.raised : "transparent"
                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 10
                            anchors.rightMargin: 10
                            spacing: 8
                            Text {
                                Layout.fillWidth: true
                                text: String(modelData.title || '')
                                color: app.theme.colors.ink
                                font.family: T.family
                                font.pixelSize: 14
                                elide: Text.ElideRight
                                textFormat: Text.PlainText
                            }
                            Text {
                                visible: !!modelData.year
                                text: String(modelData.year || '')
                                color: app.theme.colors.muted
                                font.family: T.family
                                font.pixelSize: 12
                            }
                        }
                        MouseArea {
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onEntered: dialog.suggestionIndex = suggestionRow.index
                            onClicked: dialog.applySuggestion(suggestionRow.index)
                        }
                    }
                }
            }
        }
        TextField {
            id: urlField
            Layout.fillWidth: true
            Layout.preferredHeight: 44
            leftPadding: 14
            placeholderText: (app.translations['Ссылка для установки (необязательно)'] || 'Ссылка для установки (необязательно)')
            font.family: T.family
            font.pixelSize: 15
            color: app.theme.colors.ink
            placeholderTextColor: app.theme.colors.muted
            maximumLength: 2048
            selectByMouse: true
            onTextEdited: dialog.confirmDelete = false
            onAccepted: dialog.save()
            Keys.onEscapePressed: dialog.close()
            background: Rectangle {
                radius: 12
                color: app.theme.colors.bg
                border.color: urlField.activeFocus ? app.theme.colors.accent : app.theme.colors.raised
            }
        }
        UiButton {
            Layout.fillWidth: true
            glyph: dialog.watched ? 'check_circle' : 'radio_button_unchecked'
            text: dialog.watched ? (app.translations['Просмотрено'] || 'Просмотрено') : (app.translations['Не просмотрено'] || 'Не просмотрено')
            checked: dialog.watched
            onClicked: dialog.watched = !dialog.watched
        }
        RowLayout {
            Layout.fillWidth: true
            spacing: 10
            UiButton {
                visible: dialog.isEdit
                flatStyle: true
                glyph: dialog.confirmDelete ? 'delete' : 'delete_outline'
                text: dialog.confirmDelete ? (app.translations['Подтвердить удаление'] || 'Подтвердить удаление') : (app.translations['Удалить'] || 'Удалить')
                onClicked: dialog.remove()
            }
            Item { Layout.fillWidth: true }
            UiButton { flatStyle: true; text: (app.translations['Отмена'] || 'Отмена'); onClicked: dialog.close() }
            UiButton {
                primary: true
                text: dialog.isEdit ? (app.translations['Сохранить'] || 'Сохранить') : (app.translations['Добавить'] || 'Добавить')
                enabled: titleField.text.trim().length > 0
                onClicked: dialog.save()
            }
        }
    }
}
