import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import 'theme.js' as T

Rectangle {
    id: picker
    readonly property var panel: app.playerPanel
    readonly property var installed: panel.picturePresets || []
    readonly property var trMap: app.translations
    width: Math.min(380, parent ? Math.max(0, parent.width - 36) : 380)
    property real maxHeight: 10000
    height: Math.min(maxHeight, choices.implicitHeight + 24)
    implicitWidth: 380
    implicitHeight: choices.implicitHeight + 24
    color: app.theme.colors.panel
    border.color: app.theme.colors.line
    radius: 12
    MouseArea { anchors.fill: parent }
    function tr(source) { return trMap[source] || source }

    Flickable {
        id: viewport
        objectName: "picture-settings-scroll"
        anchors.fill: parent
        anchors.margins: 12
        contentWidth: width
        contentHeight: choices.implicitHeight
        clip: true
        interactive: contentHeight > height
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
        ColumnLayout {
            id: choices
            width: Math.max(0, viewport.width - 8)
            spacing: 5
            RowLayout {
                Layout.fillWidth: true
                Text {
                    Layout.fillWidth: true
                    text: picker.tr('Изображение')
                    font.family: T.family
                    font.pixelSize: 16
                    font.weight: Font.Bold
                    color: app.theme.colors.ink
                }
                IconButton {
                    objectName: 'picture-close'
                    glyph: 'close'
                    hint: picker.tr('Закрыть')
                    implicitWidth: 30
                    implicitHeight: 30
                    flatStyle: true
                    onClicked: Window.window.pictureOpen = false
                }
            }
            Repeater {
                model: [
                    { preset: 'off', label: picker.tr('Исходное') },
                    { preset: 'soft', label: 'Anime4K · ' + picker.tr('Мягкий') },
                    { preset: 'sharp', label: 'Anime4K · ' + picker.tr('Резкий') },
                    { preset: 'upscale', label: 'ArtCNN C4F32' }
                ]
                UiButton {
                    required property var modelData
                    objectName: 'picture-' + modelData.preset
                    Layout.fillWidth: true
                    implicitHeight: 34
                    text: modelData.label
                    alignStart: true
                    flatStyle: true
                    enabled: !app.playerBusy && !!picker.panel.pictureSupported
                             && (modelData.preset === 'off' || picker.installed.indexOf(modelData.preset) !== -1)
                    checked: picker.panel.picturePreset === modelData.preset
                    onClicked: app.setPicturePreset(modelData.preset)
                }
            }
            Rectangle {
                Layout.fillWidth: true
                height: 1
                color: app.theme.colors.line
            }
            UiButton {
                objectName: 'picture-deband'
                Layout.fillWidth: true
                implicitHeight: 34
                text: 'Debanding'
                alignStart: true
                checked: !!picker.panel.pictureDeband
                enabled: !app.playerBusy && !!picker.panel.pictureSupported
                onClicked: app.setPictureDeband(!picker.panel.pictureDeband)
            }
            Text {
                Layout.fillWidth: true
                visible: picker.installed.length < 3
                text: picker.tr('Установите шейдеры в папку shaders/better-mpv конфигурации mpv.')
                font.family: T.family
                font.pixelSize: 12
                color: app.theme.colors.muted
                wrapMode: Text.Wrap
            }
            Text {
                Layout.fillWidth: true
                text: picker.panel.current && picker.panel.current.inLibrary && picker.panel.current.kind === 'anime'
                    ? picker.tr('Для аниме выбор запоминается отдельно.') : picker.tr('Изменения действуют до смены файла.')
                font.family: T.family
                font.pixelSize: 12
                color: app.theme.colors.muted
                wrapMode: Text.Wrap
            }
        }
    }
}
