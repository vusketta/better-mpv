import QtQuick
import QtQuick.Controls.Basic
import 'theme.js' as T

Item {
    id: card
    property var show: ({})
    property bool hovered: false
    objectName: 'poster-card'
    activeFocusOnTab: true
    Accessible.role: Accessible.Button
    Accessible.name: (app.translations['Открыть: '] || 'Открыть: ') + title
    Keys.onReturnPressed: activate()
    Keys.onEnterPressed: activate()
    Keys.onSpacePressed: activate()

    function activate() {
        if (card.show && card.show.id) app.openShow(card.show.id)
    }

    readonly property var pr: show && show.progress ? show.progress : null
    readonly property string title: show ? String(show.displayTitle || show.folder || '') : ''
    readonly property string artPath: show ? String(show.posterUrl || '') : ''
    readonly property bool isAnime: show ? show.kind === 'anime' : false
    readonly property bool isFinished: !!show && !!show.completed
    readonly property string topRightText: isAnime ? (app.translations['Аниме'] || 'Аниме') : (isFinished ? (app.translations['Просмотрено'] || 'Просмотрено') : '')
    readonly property color topRightInk: isAnime ? app.theme.colors.ink : app.theme.colors.green

    implicitHeight: art.height + 64
    implicitWidth: 182

    function secondLine() {
        if (!show) return ''
        if (app.page === 'recent') {
            var latest = show.newestTitle ? [show.newestLabel, show.newestTitle].filter(Boolean).join(' · ')
                                           : (show.newestLabel || show.kindLabel)
            return show.addedText + '   ·   ' + latest
        }
        if (show.manual) return String(show.manualStatus || '') + (show.manualUrl ? (app.translations['   ·   ссылка'] || '   ·   ссылка') : '')
        if (pr) return String(pr.cardStatus || '')
        var parts = []
        if (show.hasYear) parts.push(String(show.yearText || ''))
        if (show.episodeCountText) parts.push(String(show.episodeCountText))
        return parts.join(' · ')
    }

    Poster {
        id: art
        width: parent.width
        height: width * 1.5
        path: card.artPath
        title: card.title
        imageRadius: T.radiusLg

        Tag {
            id: rating
            visible: !!(card.show && card.show.hasRating)
            x: 10
            y: 10
            glyph: 'star'
            text: card.show ? String(card.show.ratingText || '') : ''
            ink: app.theme.colors.gold
        }
        Tag {
            visible: card.topRightText.length > 0
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.rightMargin: 10
            anchors.topMargin: rating.visible && rating.width + width + 26 > art.width
                ? rating.y + rating.height + 5 : 10
            text: card.topRightText
            ink: card.topRightInk
        }
        ProgressLine {
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            anchors.leftMargin: 1
            anchors.rightMargin: 1
            anchors.bottomMargin: 1
            implicitHeight: 4
            visible: !!card.pr && !!card.pr.remainingLabel
            fraction: card.pr ? Number(card.pr.percentBar || 0) / 100.0 : 0
            fillColor: card.pr && card.pr.barGreen ? app.theme.colors.green : app.theme.colors.accent
        }
        Tag {
            visible: !!(card.show && card.show.missing)
            anchors.left: parent.left
            anchors.bottom: parent.bottom
            anchors.leftMargin: 8
            anchors.bottomMargin: 9
            text: card.show && card.show.offline
                ? (app.translations['Папка недоступна'] || 'Папка недоступна')
                : app.translations['Нет на диске'] || 'Нет на диске'
            ink: app.theme.colors.ink
        }
    }

    Text {
        id: titleText
        textFormat: Text.PlainText
        width: parent.width
        y: art.height + 10
        text: card.title
        color: app.theme.colors.ink
        font.family: T.family
        font.pixelSize: 17
        font.weight: Font.Bold
        elide: Text.ElideRight
        maximumLineCount: 1
    }

    Text {
        id: subText
        textFormat: Text.PlainText
        width: parent.width
        y: art.height + 36
        text: card.secondLine()
        color: app.theme.colors.muted
        font.family: T.family
        font.pixelSize: 14
        elide: Text.ElideRight
        maximumLineCount: 1
    }

    Rectangle {
        anchors.fill: parent
        radius: T.radiusLg
        color: T.transparent
        border.width: 2
        border.color: app.theme.colors.accent
        visible: card.activeFocus
        z: 10
    }

    MouseArea {
        id: mouseArea
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onEntered: card.hovered = true
        onExited: card.hovered = false
        onClicked: card.activate()
        ToolTip.visible: card.hovered && card.title.length > 0
        ToolTip.text: card.title + (subText.text ? '\n' + subText.text : '')
        ToolTip.delay: 500
    }

    WatchlistButton {
        showKey: card.show && card.show.id || ''
        anchors.right: art.right
        anchors.bottom: art.bottom
        anchors.rightMargin: 8
        anchors.bottomMargin: card.show && card.show.missing ? 46 : 10
        implicitWidth: 34
        implicitHeight: 34
    }
}
