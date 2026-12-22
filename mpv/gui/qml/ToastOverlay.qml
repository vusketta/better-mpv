import QtQuick
import QtQuick.Layouts
import 'theme.js' as T

Item {
    id: root
    property string message: ''
    property string kind: 'info'
    property bool shown: false

    function show(text, toastKind) {
        root.message = String(text || '')
        root.kind = String(toastKind || 'info')
        root.shown = true
        hideTimer.restart()
    }

    width: card.width
    height: card.height
    opacity: shown ? 1 : 0
    visible: opacity > 0.01
    Behavior on opacity { NumberAnimation { duration: T.speed } }

    Timer {
        id: hideTimer
        interval: root.kind === 'error' ? 4200 : 2800
        onTriggered: root.shown = false
    }

    Rectangle {
        id: card
        width: Math.min(620, Math.max(200, root.message.length * 7.2 + 94))
        height: Math.max(46, toastText.implicitHeight + 24)
        radius: 12
        color: app.theme.colors.hover
        border.width: 1
        border.color: root.kind === 'error' ? app.theme.colors.dangerBorder : (root.kind === 'success' ? app.theme.colors.greenBorder : app.theme.colors.raised)

        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 16
            anchors.rightMargin: 16
            spacing: 10

            UiIcon {
                Layout.alignment: Qt.AlignVCenter
                glyph: root.kind === 'error' ? 'error_outline' : (root.kind === 'success' ? 'check_circle' : 'info')
                size: 19
                color: root.kind === 'error' ? app.theme.colors.danger : (root.kind === 'success' ? app.theme.colors.green : app.theme.colors.accent)
            }
            Text {
                textFormat: Text.PlainText
                id: toastText
                Layout.fillWidth: true
                Layout.alignment: Qt.AlignVCenter
                text: root.message
                color: app.theme.colors.ink
                font.family: T.family
                font.pixelSize: 15
                lineHeight: 1.2
                wrapMode: Text.WordWrap
                maximumLineCount: 2
                elide: Text.ElideRight
            }
        }
    }
}
