import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

RowLayout {
    id: tabs
    required property string prefix
    required property string current
    signal selected(string kind)
    spacing: 16
    Repeater {
        model: ['all', 'movie', 'series', 'anime']
        delegate: Button {
            id: tab
            required property string modelData
            required property int index
            readonly property string label: ['Все', 'Фильмы', 'Сериалы', 'Аниме'][index]
            objectName: tabs.prefix + '-kind-' + modelData
            text: app.translations[label] || label
            checked: tabs.current === modelData
            hoverEnabled: true
            focusPolicy: Qt.StrongFocus
            implicitHeight: 40
            padding: 5
            onClicked: tabs.selected(modelData)
            contentItem: Text {
                text: tab.text
                font.family: T.family
                font.pixelSize: 15
                font.weight: Font.DemiBold
                color: tab.checked || tab.hovered ? app.theme.colors.accent : app.theme.colors.ink2
                verticalAlignment: Text.AlignVCenter
            }
            background: Rectangle {
                radius: T.radius
                color: tab.hovered ? app.theme.colors.hover : T.transparent
                border.color: tab.visualFocus ? app.theme.colors.accent : T.transparent
                Rectangle {
                    anchors.bottom: parent.bottom
                    width: parent.width; height: 3; radius: 2
                    visible: tab.checked
                    color: app.theme.colors.accent
                }
            }
        }
    }
}
