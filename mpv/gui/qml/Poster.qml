import QtQuick
import 'theme.js' as T

Rectangle {
    id: box
    property string path: ''
    property string title: ''
    property bool showTitle: true
    property real imageRadius: 0
    property int maxSourceWidth: 0

    radius: imageRadius
    clip: imageRadius > 0
    color: app.theme.colors.panelAlt

    Text {
        visible: box.showTitle && photo.status !== Image.Ready && box.title.length > 0
        width: Math.max(0, parent.width - 28)
        anchors.centerIn: parent
        color: app.theme.colors.ink
        font.family: T.display
        font.pixelSize: Math.min(24, Math.max(15, width / 9))
        textFormat: Text.PlainText
        text: box.title
        maximumLineCount: 3
        wrapMode: Text.Wrap
        elide: Text.ElideRight
        horizontalAlignment: Text.AlignHCenter
    }
    Image {
        id: photo
        anchors.fill: parent
        fillMode: Image.PreserveAspectCrop
        asynchronous: true
        cache: true
        smooth: true
        horizontalAlignment: box.width > box.height ? Image.AlignRight : Image.AlignHCenter
        source: (box.path && box.path.length > 0) ? box.path : ''
        // Декодируем под плотность экрана. Ступени уменьшают число
        // повторных загрузок при изменении размеров окна.
        readonly property real scaleFactor: Math.min(2, Screen.devicePixelRatio)
        readonly property int targetWidth: Math.max(128, Math.ceil(box.width * scaleFactor / 64) * 64)
        sourceSize: box.maxSourceWidth > 0 && targetWidth >= box.maxSourceWidth
                    ? Qt.size(box.maxSourceWidth, -1)
                    : Qt.size(targetWidth, Math.max(96, Math.ceil(box.height * scaleFactor / 64) * 64))
        visible: status === Image.Ready
    }
}
