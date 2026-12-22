import QtQuick
import 'theme.js' as T

Item {
    id: card
    property var show: ({})

    readonly property var pr: show && show.progress ? show.progress : null
    readonly property string title: show ? String(show.displayTitle || show.folder || '') : ''
    readonly property string artPath: show ? String(show.posterUrl || '') : ''
    readonly property bool isAnime: show ? show.kind === 'anime' : false
    readonly property bool isFinished: !!show && show.episodeCount > 0 && show.watchedCount === show.episodeCount
    readonly property string topRightText: isAnime ? 'Аниме' : (isFinished ? 'Просмотрено' : '')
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
            anchors.topMargin: 10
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
            fraction: card.pr ? Number(card.pr.percentBar || 0) / 100.0 : 0
            fillColor: card.pr && card.pr.barGreen ? app.theme.colors.green : app.theme.colors.accent
        }
    }

    Text {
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

    MouseArea {
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: app.openShow(card.show.id)
    }
}
