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
    property string kind: 'series'
    property bool watched: false
    property bool confirmDelete: false
    property var info: ({})

    function openFor(id) {
        entryId = String(id || '')
        var entry = entryId ? (app.manualEntry(entryId) || ({})) : ({})
        info = entry
        isEdit = !!entry.id
        kind = entry.kind || 'series'
        watched = !!entry.watched
        titleField.text = entry.title || ''
        titleField.cursorPosition = 0
        urlField.text = entry.url || ''
        urlField.cursorPosition = 0
        confirmDelete = false
        open()
    }

    function save() {
        if (app.saveManualEntry(entryId, kind, titleField.text, urlField.text, watched)) {
            close()
        }
    }

    function remove() {
        if (!confirmDelete) {
            confirmDelete = true
            return
        }
        if (app.deleteManualEntry(entryId)) close()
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
                text: dialog.isEdit ? 'Изменить запись' : 'Добавить без файла'
                color: app.theme.colors.ink
                font.family: T.family
                font.pixelSize: 25
                font.bold: true
                textFormat: Text.PlainText
                elide: Text.ElideRight
            }
            IconButton {
                glyph: 'close'; hint: 'Закрыть'; flatStyle: true
                onClicked: dialog.close()
            }
        }
        Text {
            Layout.fillWidth: true
            text: 'Запись без видеофайла: отметка просмотра и ссылка сохраняются локально.'
            color: app.theme.colors.muted
            font.family: T.family
            font.pixelSize: 13
            wrapMode: Text.WordWrap
        }
        RowLayout {
            spacing: 8
            Repeater {
                model: [
                    { value: 'series', label: 'Сериал' },
                    { value: 'anime', label: 'Аниме' },
                    { value: 'movie', label: 'Фильм' }
                ]
                UiButton {
                    required property var modelData
                    text: modelData.label
                    checked: dialog.kind === modelData.value
                    onClicked: dialog.kind = modelData.value
                }
            }
        }
        TextField {
            id: titleField
            Layout.fillWidth: true
            Layout.preferredHeight: 44
            leftPadding: 14
            placeholderText: 'Название'
            font.family: T.family
            font.pixelSize: 15
            color: app.theme.colors.ink
            placeholderTextColor: app.theme.colors.muted
            maximumLength: 200
            selectByMouse: true
            onTextEdited: dialog.confirmDelete = false
            onAccepted: dialog.save()
            Keys.onEscapePressed: dialog.close()
            background: Rectangle {
                radius: 12
                color: app.theme.colors.bg
                border.color: titleField.activeFocus ? app.theme.colors.accent : app.theme.colors.raised
            }
        }
        TextField {
            id: urlField
            Layout.fillWidth: true
            Layout.preferredHeight: 44
            leftPadding: 14
            placeholderText: 'Ссылка для установки (необязательно)'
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
            text: dialog.watched ? 'Просмотрено' : 'Не просмотрено'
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
                text: dialog.confirmDelete ? 'Подтвердить удаление' : 'Удалить'
                onClicked: dialog.remove()
            }
            Item { Layout.fillWidth: true }
            UiButton { flatStyle: true; text: 'Отмена'; onClicked: dialog.close() }
            UiButton {
                primary: true
                text: dialog.isEdit ? 'Сохранить' : 'Добавить'
                enabled: titleField.text.trim().length > 0
                onClicked: dialog.save()
            }
        }
    }
}
