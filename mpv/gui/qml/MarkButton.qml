import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

UiButton {
    id: button
    required property string title
    required property string showKey
    required property bool done
    property string path: ''
    property int season: -1
    text: path ? '' : title
    glyph: done ? 'check_circle' : 'radio_button_unchecked'
    flatStyle: !!path
    ink: done ? win.themeColors.green : win.themeColors.ink2
    Accessible.name: win.tr('Изменить прогресс · ') + title
    ToolTip.visible: hovered
    ToolTip.text: Accessible.name
    onClicked: {
        confirmation.active = true
        confirmation.item.open()
    }
    Loader {
        id: confirmation
        active: false
        sourceComponent: Popup {
            id: dialog
            parent: Overlay.overlay; anchors.centerIn: parent; focus: true; modal: true
            width: 500; padding: 24
            background: Rectangle { color: win.themeColors.panel; radius: 20; border.color: win.themeColors.raisedHover }
            contentItem: ColumnLayout {
                spacing: 18
                RowLayout {
                    Text {
                        Layout.fillWidth: true; textFormat: Text.PlainText; elide: Text.ElideRight
                        text: button.title; color: win.themeColors.ink; font.family: T.family; font.pixelSize: 22; font.bold: true
                    }
                    IconButton { glyph: 'close'; hint: win.tr('Закрыть'); flatStyle: true; onClicked: dialog.close() }
                }
                Text {
                    Layout.fillWidth: true; wrapMode: Text.Wrap
                    text: win.tr('Сохранённая позиция будет сброшена. История и время просмотра сохранятся.')
                    color: win.themeColors.muted; font.family: T.family; font.pixelSize: 15
                }
                RowLayout {
                    Repeater {
                        model: [win.tr('Не просмотрено'),win.tr('Просмотрено')]
                        UiButton {
                            required property string modelData
                            required property int index
                            Layout.fillWidth: true; primary: !!index !== button.done
                            text: modelData
                            onClicked: {
                                dialog.close()
                                app.markProgress(button.showKey, button.path, button.season, !!index)
                            }
                        }
                    }
                }
            }
        }
    }
}
