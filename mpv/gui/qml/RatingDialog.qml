import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

Popup {
    id: rating
    parent: Overlay.overlay
    anchors.centerIn: parent
    modal: true
    focus: true
    padding: 24
    function tr(source) { return app.translations[source] || source }
    property string key: ''
    property string title: ''
    function ask(key, title) {
        rating.key = key
        rating.title = title
        open()
    }
    background: Rectangle {
        radius: T.radius
        color: app.theme.colors.panelAlt
        border.color: app.theme.colors.raisedHover
    }
    Overlay.modal: Rectangle { color: app.theme.colors.overlay }
    contentItem: ColumnLayout {
        spacing: 14
        Text {
            Layout.fillWidth: true
            Layout.preferredWidth: 0
            text: rating.title
            textFormat: Text.PlainText
            font.family: T.family
            font.pixelSize: 20
            font.bold: true
            color: app.theme.colors.ink
            wrapMode: Text.Wrap
            maximumLineCount: 2
            elide: Text.ElideRight
        }
        Text {
            text: rating.tr('Моя оценка')
            font.family: T.family
            font.pixelSize: 15
            color: app.theme.colors.ink
        }
        GridLayout {
            columns: 5
            Repeater {
                model: 10
                UiButton {
                    required property int index
                    objectName: 'pick-rating-' + (index + 1)
                    implicitWidth: 44
                    text: String(index + 1)
                    checked: app.myRatings[rating.key] === index + 1
                    onClicked: {
                        if (app.rateTitle(rating.key, index + 1)) rating.close()
                    }
                }
            }
        }
        RowLayout {
            Layout.alignment: Qt.AlignRight
            UiButton {
                visible: !!app.myRatings[rating.key]
                text: rating.tr('Сбросить')
                onClicked: { if (app.rateTitle(rating.key, 0)) rating.close() }
            }
            UiButton {
                text: rating.tr('Без оценки')
                onClicked: rating.close()
            }
        }
    }
}
