import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

Rectangle {
    id: picker
    readonly property var panel: app.playerPanel
    readonly property var trMap: app.translations
    width: Math.min(600, parent.width - 36)
    height: 56 + 36 * Math.min(6, Math.max(audio.tracks.length, subs.tracks.length))
    radius: T.radiusLg
    color: app.theme.colors.panel
    border.color: app.theme.colors.line
    MouseArea { anchors.fill: parent }

    function tr(source) { return trMap[source] || source }

    component Choices: ColumnLayout {
        id: choices
        required property string heading
        required property bool subtitles
        required property var tracks
        Layout.fillWidth: true
        Layout.fillHeight: true
        Layout.preferredWidth: 1
        Layout.minimumWidth: 0
        spacing: 6
        Text {
            Layout.leftMargin: 10
            text: choices.heading
            font.family: T.family
            font.weight: Font.Bold
            font.pixelSize: 14
            color: app.theme.colors.ink
        }
        ListView {
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            model: choices.tracks
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
            Text {
                visible: !choices.tracks.length
                x: 10; y: 8
                text: picker.tr('Аудиодорожки не найдены')
                font.family: T.family
                font.pixelSize: 13
                color: app.theme.colors.muted
            }
            delegate: Button {
                id: option
                required property var modelData
                readonly property bool off: modelData.id === 'no'
                readonly property bool selected: off ? !picker.panel.subsAnySelected || !picker.panel.subVisibility
                        : !!modelData.selected && (!choices.subtitles || !!picker.panel.subVisibility)
                objectName: (choices.subtitles ? 'sub-' : 'audio-') + modelData.id
                width: ListView.view.width - 8
                height: 36
                padding: 10
                hoverEnabled: true
                text: off ? picker.tr('Выкл') : [modelData.langLabel, modelData.name].filter(Boolean).join(' · ')
                Accessible.name: text
                Accessible.checked: selected
                readonly property bool labelTruncated: trackLabel.truncated
                ToolTip.visible: (hovered || visualFocus) && labelTruncated
                ToolTip.delay: 450
                ToolTip.text: text
                background: Rectangle {
                    radius: T.radius
                    color: option.down ? app.theme.colors.raised : option.hovered ? app.theme.colors.hover : option.selected ? app.theme.colors.tint : T.transparent
                    border.color: option.visualFocus ? app.theme.colors.accent : T.transparent
                }
                contentItem: RowLayout {
                    Text {
                        id: trackLabel
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        textFormat: Text.PlainText
                        elide: Text.ElideRight
                        text: option.text
                        color: option.selected ? app.theme.colors.accent : app.theme.colors.ink
                        font.family: T.family
                        font.pixelSize: 13
                        font.weight: option.selected ? Font.Bold : Font.Medium
                    }
                    UiIcon { glyph: 'check'; size: 17; color: app.theme.colors.accent; visible: option.selected }
                }
                onClicked: {
                    if (choices.subtitles) app.selectSubtitle(String(modelData.id))
                    else app.selectAudio(Number(modelData.id))
                }
            }
        }
    }

    RowLayout {
        anchors.fill: parent
        anchors.margins: 12
        spacing: 8
        Choices {
            id: audio
            heading: picker.tr('Аудио')
            subtitles: false
            tracks: picker.panel.audioTracks || []
        }
        Rectangle { Layout.fillHeight: true; width: 1; color: app.theme.colors.line }
        Choices {
            id: subs
            heading: picker.tr('Субтитры')
            subtitles: true
            tracks: [{ id: 'no' }].concat(picker.panel.subTracks || [])
        }
    }
}
