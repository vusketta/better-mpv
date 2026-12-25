import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

Popup {
    id: box
    parent: Overlay.overlay
    anchors.centerIn: parent
    property string showKey: ''
    property string editing: ''
    property string deleting: ''
    readonly property var names: Object.keys(app.collections).sort()
    width: 510; height: 470; padding: 24
    focus: true; modal: true
    onOpened: reset()
    function reset() { editing = ''; deleting = ''; name.clear() }
    function submit() {
        let value = name.text.trim()
        if (!value || !app.editCollection(editing ? 'rename' : 'create', editing, value)) return
        if (!editing && showKey) app.editCollection('toggle', value, showKey)
        reset()
    }
    background: Rectangle { color: app.theme.colors.panelAlt; radius: 22; border.color: app.theme.colors.raisedHover }
    Overlay.modal: Rectangle { color: app.theme.colors.overlay }
    contentItem: ColumnLayout {
        spacing: 12
        RowLayout {
            Text {
                Layout.fillWidth: true
                text: (app.translations['Коллекции'] || 'Коллекции'); font.family: T.family; font.pixelSize: 25; font.bold: true; color: app.theme.colors.ink
            }
            IconButton { glyph: 'close'; hint: (app.translations['Закрыть'] || 'Закрыть'); flatStyle: true; onClicked: box.close() }
        }
        Text {
            text: box.showKey ? (app.translations['Выберите коллекции'] || 'Выберите коллекции') : (app.translations['Выберите коллекцию, чтобы открыть её в библиотеке'] || 'Выберите коллекцию, чтобы открыть её в библиотеке')
            color: app.theme.colors.muted; font.family: T.family; font.pixelSize: 15
        }
        ListView {
            id: list
            Layout.fillWidth: true; Layout.fillHeight: true; clip: true; spacing: 5
            model: box.names
            ScrollBar.vertical: ScrollBar {}
            Text {
                visible: !list.count; anchors.centerIn: parent
                text: (app.translations['Создайте первую коллекцию'] || 'Создайте первую коллекцию'); color: app.theme.colors.muted; font.family: T.family; font.pixelSize: 17
            }
            delegate: RowLayout {
                required property string modelData
                readonly property var members: app.collections[modelData] || []
                width: list.width - 8
                UiButton {
                    Layout.fillWidth: true; Layout.minimumWidth: 0
                    alignStart: true; checked: !!box.showKey && parent.members.includes(box.showKey)
                    text: modelData + '   ·   ' + parent.members.length
                    glyph: box.showKey ? (checked ? 'check_circle' : 'radio_button_unchecked') : 'folder'
                    onClicked: {
                        if (box.showKey) app.editCollection('toggle', modelData, box.showKey)
                        else { app.setFilter('collection', modelData); box.close() }
                    }
                }
                IconButton {
                    flatStyle: true; glyph: 'edit'; hint: (app.translations['Переименовать'] || 'Переименовать')
                    onClicked: { box.reset(); box.editing = modelData; name.text = modelData; name.forceActiveFocus() }
                }
                IconButton {
                    flatStyle: true; glyph: 'delete'; hint: (app.translations['Удалить коллекцию'] || 'Удалить коллекцию')
                    onClicked: { box.reset(); box.deleting = modelData }
                }
            }
        }
        Text {
            visible: !!box.deleting || !!box.editing
            Layout.fillWidth: true; elide: Text.ElideRight; textFormat: Text.PlainText
            color: app.theme.colors.ink; font.family: T.family; font.pixelSize: 14
            text: box.deleting ? (app.translations['Удалить коллекцию «'] || 'Удалить коллекцию «') + box.deleting + (app.translations['»? Файлы останутся.'] || '»? Файлы останутся.') : (app.translations['Новое название'] || 'Новое название')
        }
        RowLayout {
            TextField {
                id: name
                visible: !box.deleting
                Layout.fillWidth: true; Layout.preferredHeight: 44; leftPadding: 14
                font.family: T.family; font.pixelSize: 15; color: app.theme.colors.ink
                placeholderText: (app.translations['Название коллекции'] || 'Название коллекции'); placeholderTextColor: app.theme.colors.muted
                maximumLength: 60; selectByMouse: true
                background: Rectangle { radius: 12; color: app.theme.colors.bg; border.color: name.activeFocus ? app.theme.colors.accent : app.theme.colors.raised }
                onAccepted: box.submit()
            }
            UiButton {
                visible: !!box.editing || !!box.deleting
                text: (app.translations['Отмена'] || 'Отмена'); onClicked: box.reset()
            }
            UiButton {
                text: box.deleting ? (app.translations['Удалить'] || 'Удалить') : box.editing ? (app.translations['Сохранить'] || 'Сохранить') : (app.translations['Создать'] || 'Создать')
                enabled: !!box.deleting || !!name.text.trim()
                primary: true
                onClicked: {
                    if (box.deleting) { app.editCollection('delete', box.deleting, ''); box.reset() }
                    else box.submit()
                }
            }
        }
    }
}
