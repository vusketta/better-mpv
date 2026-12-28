import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

UiButton {
    id: control
    required property real rate
    readonly property var host: Window.window
    readonly property var trMap: app.translations
    function tr(text) { return trMap[text] || text }
    function choose(value) {
        if (Number.isFinite(value) && value >= 0.5 && value <= 3) {
            app.setSpeed(value)
            picker.close()
        }
    }
    objectName: "playback-speed"
    text: (Math.round(rate * 100) / 100) + '×'
    Accessible.name: tr('Скорость воспроизведения') + ': ' + text
    flatStyle: true
    implicitWidth: 58
    implicitHeight: 34
    onClicked: picker.open()
    onEnabledChanged: if (!enabled) picker.close()
    onVisibleChanged: if (!visible) picker.close()
    Popup {
        id: picker
        objectName: "speed-picker"
        readonly property bool compact: control.host && control.host.height <= 260
        width: compact ? Math.min(288, control.host.width - 16) : 224
        padding: compact ? 8 : 10
        margins: 8
        x: control.width - width
        y: -height - 6
        popupType: Qt.platform.pluginName === 'windows' ? Popup.Window : Popup.Item
        focus: true
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        onOpened: {
            if (control.host) {
                control.host.speedMenuOpen = true
                control.host.tracksOpen = false
                control.host.episodesOpen = false
                control.host.pictureOpen = false
            }
            customRate.text = String(Math.round(control.rate * 100) / 100)
            customRate.forceActiveFocus()
            customRate.selectAll()
        }
        onClosed: if (control.host) control.host.speedMenuOpen = false
        Component.onDestruction: if (opened && control.host) control.host.speedMenuOpen = false
        background: Rectangle {
            radius: T.radius
            color: app.theme.colors.panel
            border.color: app.theme.colors.line
        }
        contentItem: ColumnLayout {
            spacing: picker.compact ? 4 : 5
            Text {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                text: control.tr('Скорость воспроизведения')
                color: app.theme.colors.ink
                font.family: T.family
                font.pixelSize: 14
            }
            GridLayout {
                columns: picker.compact ? 4 : 3
                rowSpacing: picker.compact ? 4 : 5
                columnSpacing: 4
                Layout.fillWidth: true
                Repeater {
                    model: [0.5, 0.75, 1, 1.25, 1.5, 2, 2.5, 3]
                    UiButton {
                        required property real modelData
                        Layout.fillWidth: true
                        Layout.preferredWidth: 52
                        implicitHeight: picker.compact ? 28 : 32
                        objectName: 'speed-rate-' + modelData
                        text: modelData + '×'
                        checked: Math.abs(control.rate - modelData) < 0.001
                        onClicked: control.choose(modelData)
                    }
                }
            }
            RowLayout {
                Layout.fillWidth: true
                TextField {
                    id: customRate
                    objectName: 'custom-playback-rate'
                    Layout.fillWidth: true
                    color: app.theme.colors.ink
                    placeholderTextColor: app.theme.colors.muted
                    selectionColor: app.theme.colors.accent
                    selectedTextColor: app.theme.colors.accentInk
                    font.family: T.family
                    font.pixelSize: 14
                    implicitHeight: picker.compact ? 30 : 36
                    topPadding: 4
                    bottomPadding: 4
                    background: Rectangle {
                        radius: T.radius
                        color: app.theme.colors.bg
                        border.color: customRate.activeFocus ? app.theme.colors.accent : app.theme.colors.line
                    }
                    selectByMouse: true
                    placeholderText: '0.5–3'
                    Accessible.name: control.tr('Скорость воспроизведения')
                    validator: RegularExpressionValidator { regularExpression: /[0-9]{0,2}([.,][0-9]{0,2})?/ }
                    readonly property real value: Number(text.replace(',', '.'))
                    readonly property bool validRate: Number.isFinite(value) && value >= 0.5 && value <= 3
                    onAccepted: if (validRate) control.choose(value)
                }
                UiButton {
                    text: 'OK'
                    enabled: customRate.validRate
                    implicitHeight: picker.compact ? 30 : 32
                    onClicked: control.choose(customRate.value)
                }
            }
        }
    }
}
