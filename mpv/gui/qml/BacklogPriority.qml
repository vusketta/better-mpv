import QtQuick
import QtQuick.Controls.Basic

IconButton {
    id: button
    required property string showKey
    readonly property var host: Window.window
    readonly property string priority: host && host.bookmarkPriorities
                                       ? (host.bookmarkPriorities[showKey] || 'normal') : 'normal'
    readonly property var values: ['low', 'normal', 'high']
    readonly property var captions: ['Низкий', 'Обычный', 'Высокий']
    readonly property var glyphs: ['keyboard_arrow_down', 'remove', 'keyboard_arrow_up']
    function tr(key) { return app.translations[key] || key }
    objectName: 'backlog-priority-' + showKey
    glyph: glyphs[values.indexOf(priority)]
    hint: tr('Приоритет') + ': ' + tr(captions[values.indexOf(priority)])
    ink: priority === 'high' ? app.theme.colors.gold : app.theme.colors.ink2
    enabled: !!host && !!host.bookmarks && !!host.bookmarks[showKey]
    ToolTip.visible: (hovered || visualFocus) && !picker.visible
    onClicked: picker.open()
    onShowKeyChanged: if (picker.opened) picker.close()
    onVisibleChanged: if (!visible && picker.opened) picker.close()
    Popup {
        id: picker
        y: button.height + 5
        width: 184
        padding: 8
        margins: 10
        modal: true
        focus: true
        background: Rectangle {
            radius: 16
            color: app.theme.colors.panel
            border.color: app.theme.colors.raisedHover
        }
        onOpened: choices.itemAt(button.values.indexOf(button.priority)).forceActiveFocus()
        contentItem: Column {
            spacing: 4
            Repeater {
                id: choices
                model: button.values
                UiButton {
                    required property string modelData
                    required property int index
                    objectName: 'backlog-set-' + modelData
                    width: parent.width
                    glyph: button.glyphs[index]
                    text: button.tr(button.captions[index])
                    checked: button.priority === modelData
                    flatStyle: true
                    alignStart: true
                    onClicked: {
                        picker.close()
                        app.setWatchlistPriority(button.showKey, modelData)
                    }
                }
            }
        }
    }
}
