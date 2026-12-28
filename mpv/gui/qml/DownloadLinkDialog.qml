import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

Popup {
    id: dialog
    parent: Overlay.overlay
    anchors.centerIn: parent
    width: Math.min(540, parent ? parent.width - 40 : 540)
    padding: 22
    modal: true
    focus: true
    closePolicy: Popup.CloseOnEscape
    property string showKey: ''
    function tr(key) { return app.translations[key] || key }
    function openFor(key) {
        showKey = key
        field.text = app.titleDownloadUrl(key) || ''
        open()
        field.forceActiveFocus()
    }
    function save(value) {
        if (app.setTitleDownloadUrl(showKey, value)) close()
    }
    Overlay.modal: Rectangle { color: app.theme.colors.overlay }
    background: Rectangle {
        color: app.theme.colors.panelAlt
        radius: 22
        border.color: app.theme.colors.raisedHover
    }
    contentItem: ColumnLayout {
        spacing: 12
        Text {
            text: dialog.tr('Ссылка для скачивания')
            color: app.theme.colors.ink
            font.family: T.family
            font.bold: true
            font.pixelSize: 22
            Layout.fillWidth: true
            elide: Text.ElideRight
        }
        Text {
            text: dialog.tr('Ввести ссылку http(s)://… или оставить поле пустым для поиска по умолчанию.')
            color: app.theme.colors.muted
            font.family: T.family
            font.pixelSize: 14
            Layout.fillWidth: true
            wrapMode: Text.Wrap
        }
        TextField {
            id: field
            objectName: 'download-url-field'
            Layout.fillWidth: true
            Layout.preferredHeight: 44
            placeholderText: 'https://…'
            Accessible.name: dialog.tr('Ссылка для скачивания')
            color: app.theme.colors.ink
            placeholderTextColor: app.theme.colors.muted
            font.family: T.family
            font.pixelSize: 15
            selectByMouse: true
            maximumLength: 2048
            onAccepted: dialog.save(text)
            background: Rectangle {
                radius: 12
                color: app.theme.colors.bg
                border.color: field.activeFocus ? app.theme.colors.accent : app.theme.colors.raised
            }
        }
        RowLayout {
            Layout.fillWidth: true
            UiButton {
                objectName: 'download-url-reset'
                text: dialog.tr('Вернуть поиск')
                flatStyle: true
                onClicked: dialog.save('')
            }
            Item { Layout.fillWidth: true }
            UiButton {
                text: dialog.tr('Отмена')
                flatStyle: true
                onClicked: dialog.close()
            }
            UiButton {
                objectName: 'download-url-save'
                text: dialog.tr('Сохранить')
                primary: true
                onClicked: dialog.save(field.text)
            }
        }
    }
}
