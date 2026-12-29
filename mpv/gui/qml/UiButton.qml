import QtQuick
import QtQuick.Controls.Basic
import 'theme.js' as T

Button {
    id: ctl
    property string glyph: ''
    property bool primary: false
    property bool spinning: false
    property bool flatStyle: false
    property bool alignStart: false
    property color ink: primary ? win.themeColors.accentInk : checked ? win.themeColors.accent : win.themeColors.ink
    property int rounding: T.radius

    implicitHeight: 44
    implicitWidth: contentItem.implicitWidth + 32
    opacity: enabled ? 1 : 0.45
    padding: 0
    hoverEnabled: true
    focusPolicy: Qt.StrongFocus
    font.family: T.family
    font.pixelSize: 15
    font.weight: Font.DemiBold
    Accessible.name: text

    background: Rectangle {
        radius: ctl.rounding
        border.width: ctl.visualFocus ? 2 : 1
        border.color: ctl.visualFocus ? win.themeColors.ink : ctl.checked ? win.themeColors.selectedBorder : T.transparent
        color: {
            if (ctl.down) return ctl.primary ? win.themeColors.accentHover : win.themeColors.hover
            if (ctl.primary) return ctl.hovered ? win.themeColors.accentHover : win.themeColors.accent
            if (ctl.checked) return win.themeColors.selected
            if (ctl.hovered) return ctl.flatStyle ? win.themeColors.hover : win.themeColors.raisedHover
            return ctl.flatStyle ? T.transparent : win.themeColors.raised
        }
        Behavior on color { ColorAnimation { duration: T.speed } }
    }

    contentItem: Item {
        implicitWidth: measure.advanceWidth + (ctl.glyph ? (ctl.text ? 31 : 22) : 0)
        TextMetrics { id: measure; text: ctl.text; font: controlText.font }
        implicitHeight: line.implicitHeight

        Row {
            id: line
            property real budget: Math.max(0, ctl.width - (ctl.glyph ? 46 : 20))
            x: ctl.alignStart ? 12 : Math.round((parent.width - width) / 2)
            y: Math.round((parent.height - height) / 2)
            spacing: 9

            UiIcon {
                visible: ctl.glyph !== ''
                glyph: ctl.glyph
                RotationAnimator on rotation {
                    running: ctl.spinning && ctl.visible
                    from: 0
                    to: 360
                    duration: 900
                    loops: Animation.Infinite
                }
                size: 22
                color: ctl.ink
                anchors.verticalCenter: parent.verticalCenter
            }
            Text {
                visible: ctl.text !== ''
                width: Math.min(implicitWidth, line.budget)
                elide: Text.ElideRight
                textFormat: Text.PlainText
                id: controlText
                text: ctl.text
                color: ctl.ink
                font.family: T.family
                font.pixelSize: ctl.alignStart ? 14 : 15
                font.weight: ctl.alignStart ? Font.Medium : Font.DemiBold
                anchors.verticalCenter: parent.verticalCenter
            }
        }
    }
}
