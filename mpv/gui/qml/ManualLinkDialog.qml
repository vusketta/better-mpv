import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

Popup {
    id: dialog
    parent: Overlay.overlay
    anchors.centerIn: parent
    width: Math.min(640, parent ? parent.width - 48 : 640)
    padding: 20
    modal: true
    focus: true
    closePolicy: Popup.CloseOnEscape
    property string entry
    property var candidates: []
    function tr(source) { return app.translations[source] || source }
    function choose(key) {
        entry = key
        candidates = app.linkCandidates(key)
        open()
    }
    onOpened: {
        if (list.count) {
            list.currentIndex = 0
            list.forceActiveFocus(Qt.TabFocusReason)
        } else cancel.forceActiveFocus(Qt.TabFocusReason)
    }
    background: Rectangle {
        color: app.theme.colors.panelAlt
        radius: 22
        border.color: app.theme.colors.raisedHover
    }
    contentItem: ColumnLayout {
        spacing: 12
        Text {
            text: dialog.tr('Связать с файлом')
            font.family: T.family
            font.pixelSize: 22
            font.bold: true
            color: app.theme.colors.ink
        }
        Text {
            visible: !list.count
            text: dialog.tr('Нет доступных файлов этой категории')
            font.family: T.family
            color: app.theme.colors.ink2
        }
        ListView {
            id: list
            objectName: "manual-link-list"
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(350, count * 70)
            visible: count > 0
            clip: true
            model: dialog.candidates
            activeFocusOnTab: true
            ScrollBar.vertical: ScrollBar {}
            function link(index) {
                if (index >= 0 && app.linkManual(dialog.entry, dialog.candidates[index].key))
                    dialog.close()
            }
            Keys.onReturnPressed: link(currentIndex)
            Keys.onEnterPressed: link(currentIndex)
            delegate: Rectangle {
                required property var modelData
                required property int index
                width: list.width - 12
                height: 68
                radius: T.radius
                color: mouse.containsMouse ? app.theme.colors.hover : app.theme.colors.raised
                border.width: 2
                border.color: ListView.isCurrentItem && list.activeFocus ? app.theme.colors.ink : T.transparent
                Accessible.role: Accessible.Button
                Accessible.name: modelData.title + ' ' + modelData.path
                Accessible.onPressAction: list.link(index)
                Column {
                    anchors.fill: parent
                    anchors.margins: 10
                    spacing: 4
                    Text {
                        width: parent.width
                        font.family: T.family
                        font.pixelSize: 16
                        color: app.theme.colors.ink
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        text: modelData.title
                    }
                    Text {
                        width: parent.width
                        font.family: T.family
                        font.pixelSize: 13
                        color: app.theme.colors.ink2
                        textFormat: Text.PlainText
                        elide: Text.ElideMiddle
                        text: modelData.path
                    }
                }
                MouseArea {
                    id: mouse
                    anchors.fill: parent
                    hoverEnabled: true
                    onClicked: list.link(index)
                }
            }
        }
        UiButton {
            id: cancel
            Layout.alignment: Qt.AlignRight
            text: dialog.tr('Отмена')
            onClicked: dialog.close()
        }
    }
}
