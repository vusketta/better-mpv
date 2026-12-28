import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

Rectangle {
    id: root
    property var show: ({})
    objectName: 'resume-card'
    activeFocusOnTab: true
    Accessible.role: Accessible.Button
    Accessible.name: (app.translations['Продолжить: '] || 'Продолжить: ') + title
        + (shortLeft() ? ' · ' + shortLeft() : '')
    Keys.onReturnPressed: activate()
    Keys.onEnterPressed: activate()
    Keys.onSpacePressed: activate()

    function activate() {
        if (root.show && root.show.id) app.playShow(root.show.id)
    }

    readonly property var pr: show && show.progress ? show.progress : ({})
    readonly property string title: show ? String(show.displayTitle || show.folder || '') : ''
    readonly property string artPath: show ? String(show.posterUrl || show.backdropUrl || '') : ''
    readonly property real artHeight: Math.round(width * 1.48)

    function shortLeft() {
        let pr = root.pr
        if (!pr) return ''
        if (Number(pr.remainingSeconds || 0) > 0) {
            let mins = Math.max(1, Math.ceil(Number(pr.remainingSeconds) / 60))
            return mins + (app.translations[' мин'] || ' мин')
        }
        return String(pr.remainingLabel || '')
    }

    implicitHeight: artHeight + 88
    radius: T.radiusLg
    color: T.transparent

    Poster {
        id: art
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        height: root.artHeight
        path: root.artPath
        title: root.title
        imageRadius: T.radiusLg
    }

    // Клик по изображению — продолжить просмотр.
    MouseArea {
        id: artMouse
        anchors.fill: art
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: app.playShow(root.show.id)
    }

    UiIcon {
        anchors.centerIn: art
        visible: artMouse.containsMouse
        glyph: 'play_circle'
        size: 56
        color: app.theme.colors.accent
    }

    ProgressLine {
        anchors.left: art.left
        anchors.right: art.right
        anchors.bottom: art.bottom
        anchors.leftMargin: 1
        anchors.rightMargin: 1
        anchors.bottomMargin: 1
        fraction: Number(root.pr.percentBar || 0) / 100.0
        fillColor: root.pr.barGreen ? app.theme.colors.green : app.theme.colors.accent
    }

    Tag {
        id: remaining
        objectName: 'resume-remaining'
        anchors.right: art.right
        anchors.bottom: art.bottom
        anchors.rightMargin: 12
        anchors.bottomMargin: 14
        width: Math.min(implicitWidth, Math.max(0, art.width - 24))
        visible: !!(root.show && root.show.id)
        text: root.shortLeft()
        ink: app.theme.colors.ink
        HoverHandler { id: remainingHover }
        ToolTip.visible: remainingHover.hovered && remaining.width < remaining.implicitWidth
        ToolTip.delay: 450
        ToolTip.text: remaining.text
    }

    RowLayout {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: art.bottom
        anchors.bottom: parent.bottom
        anchors.leftMargin: 16
        anchors.rightMargin: 10
        anchors.topMargin: 9
        anchors.bottomMargin: 8
        spacing: 8

        ColumnLayout {
            Layout.fillWidth: true
            spacing: 3

            Text {
                textFormat: Text.PlainText
                Layout.fillWidth: true
                text: root.title
                color: app.theme.colors.ink
                font.family: T.family
                font.pixelSize: 15
                font.weight: Font.Bold
                elide: Text.ElideRight
                maximumLineCount: 1

                TapHandler { onTapped: app.openShow(root.show.id) }
            }
            Text {
                textFormat: Text.PlainText
                Layout.fillWidth: true
                text: {
                    let parts = []
                    if (root.pr.activeLabel) parts.push(String(root.pr.activeLabel))
                    if (root.pr.caption) parts.push(String(root.pr.caption))
                    else if (root.show && root.show.kindLabel) parts.push(String(root.show.kindLabel))
                    return parts.join(' · ')
                }
                color: app.theme.colors.muted
                font.family: T.family
                font.pixelSize: 14
                elide: Text.ElideRight
                maximumLineCount: 1
            }
        }

        IconButton {
            glyph: 'info'
            hint: (app.translations['Подробнее'] || 'Подробнее')
            flatStyle: true
            onClicked: app.openShow(root.show.id)
        }
    }

    Rectangle {
        anchors.fill: parent
        anchors.margins: -3
        radius: T.radiusLg + 3
        color: T.transparent
        border.width: 2
        border.color: app.theme.colors.accent
        visible: root.activeFocus
        z: 10
    }
}
