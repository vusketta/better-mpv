import QtQuick
import QtQuick.Controls.Basic
import 'theme.js' as T

Item {
    id: card
    property var show: ({})
    property bool libraryPoster: false
    property int metadataSpace: 17
    property bool hovered: false
    objectName: 'poster-card'
    activeFocusOnTab: !!show && !!show.id
    Accessible.ignored: !show || !show.id
    Accessible.role: Accessible.Button
    Accessible.name: win.tr('Открыть: ') + title + (isFinished ? ' · ' + watchedLabel : '')
    Keys.onReturnPressed: activate()
    Keys.onEnterPressed: activate()
    Keys.onSpacePressed: activate()

    function activate() {
        if (card.show && card.show.id) app.openShow(card.show.id)
    }

    readonly property var pr: show && show.progress ? show.progress : null
    readonly property string title: show ? String(show.displayTitle || show.folder || '') : ''
    readonly property string artPath: show ? String(show.posterUrl || '') : ''
    readonly property bool isFinished: !!show && !!show.completed
    readonly property string watchedLabel: win.tr('Просмотрено')
    readonly property string unwatchedLabel: win.tr('Не просмотрено')
    // Pass through to the existing card click area; only the tooltip differs on the badge.
    readonly property bool watchedHovered: watchedBadge.visible && mouseArea.containsMouse &&
        mouseArea.mouseX >= art.x + watchedBadge.x && mouseArea.mouseX < art.x + watchedBadge.x + watchedBadge.width &&
        mouseArea.mouseY >= art.y + watchedBadge.y && mouseArea.mouseY < art.y + watchedBadge.y + watchedBadge.height

    // Library rows reserve two title lines and a common link baseline.
    // Useful metadata follows the links; absent metadata never separates
    // the title from its actions.
    implicitHeight: libraryPoster ? subText.y + metadataSpace : linkButtons.y + linkButtons.height + 4
    implicitWidth: 182

    function secondLine() {
        if (!show) return ''
        if (app.navSection === 'recent') {
            var latest = app.features.spoilers && show.newestUnfinished ? (show.newestSpoilerLabel || show.kindLabel)
                       : show.newestTitle ? [show.newestLabel, show.newestTitle].filter(Boolean).join(' · ')
                                           : (show.newestLabel || show.kindLabel)
            return show.addedText + '   ·   ' + latest
        }
        return show.secondaryText !== undefined ? String(show.secondaryText)
                                                : app.libraryRows.posterSubtitle(show)
    }

    Poster {
        id: art
        gridPoster: card.libraryPoster
        width: parent.width
        height: width * 1.5
        path: card.artPath
        title: card.title
        imageRadius: T.radiusLg

        Tag {
            id: rating
            objectName: 'poster-rating'
            visible: !!(card.show && card.show.hasRating)
            x: 10
            y: 10
            width: Math.min(implicitWidth, Math.max(0, art.width - x - (card.isFinished ? watchedBadge.width + 14 : 10)))
            glyph: 'star'
            text: card.show ? String(card.show.ratingText || '') : ''
            ink: win.themeColors.gold
        }
        Rectangle {
            id: watchedBadge
            objectName: 'poster-watched'
            visible: card.isFinished
            width: 28
            height: 26
            radius: 6
            color: win.themeColors.tagBg
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.rightMargin: 10
            anchors.topMargin: 10

            UiIcon {
                anchors.centerIn: parent
                glyph: 'visibility'
                size: 18
                color: win.themeColors.green
            }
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
            fillColor: card.pr && card.pr.barGreen ? win.themeColors.green : win.themeColors.accent
        }
        Loader {
            active: !!(card.show && card.show.missing)
            anchors.left: parent.left
            anchors.bottom: parent.bottom
            anchors.leftMargin: 8
            anchors.bottomMargin: 9
            sourceComponent: Tag {
                text: card.show && card.show.offline
                    ? win.tr('Папка недоступна')
                    : win.tr('Нет на диске')
                ink: win.themeColors.ink
            }
        }
    }

    Text {
        id: titleText
        objectName: 'poster-title'
        textFormat: Text.PlainText
        width: parent.width
        y: art.height + (card.libraryPoster ? 5 : 10)
        text: card.title
        color: win.themeColors.ink
        font.family: T.family
        font.pixelSize: card.libraryPoster ? 15 : 17
        font.weight: Font.Bold
        elide: Text.ElideRight
        wrapMode: card.libraryPoster ? Text.Wrap : Text.NoWrap
        maximumLineCount: card.libraryPoster ? 2 : 1
        // Fixed line spacing is only for compact grid titles.
        lineHeightMode: card.libraryPoster ? Text.FixedHeight : Text.ProportionalHeight
        lineHeight: card.libraryPoster ? 19 : 1
        height: card.libraryPoster ? 40 : implicitHeight
        verticalAlignment: Text.AlignTop
    }

    Text {
        id: subText
        height: card.libraryPoster ? card.metadataSpace : implicitHeight
        objectName: 'poster-subtext'
        textFormat: Text.PlainText
        width: parent.width
        y: card.libraryPoster ? linkButtons.y + linkButtons.height : art.height + 36
        text: card.secondLine()
        color: win.themeColors.muted
        font.family: T.family
        font.pixelSize: card.libraryPoster ? 12 : 14
        elide: Text.ElideRight
        maximumLineCount: 1
    }

    Rectangle {
        anchors.fill: parent
        radius: T.radiusLg
        color: T.transparent
        border.width: 2
        border.color: win.themeColors.accent
        visible: card.activeFocus
        z: 10
    }

    MouseArea {
        id: mouseArea
        objectName: 'poster-card-hit'
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onEntered: card.hovered = true
        onExited: card.hovered = false
        onClicked: card.activate()
        readonly property string tooltipText: card.watchedHovered ? card.watchedLabel
            : card.title + (subText.text ? '\n' + subText.text : '')
        ToolTip.visible: card.hovered && tooltipText.length > 0
        ToolTip.text: tooltipText
        ToolTip.delay: 500
    }

    CardLinks {
        id: linkButtons
        y: card.libraryPoster ? titleText.y + titleText.height : subText.text ? subText.y + subText.implicitHeight + 4 : art.height + 34
        compact: card.libraryPoster
        show: card.show
        z: 11
    }

    Loader {
        // Only deferred cards need a priority menu. Hidden delegates otherwise
        // instantiate controls and repeatedly serialize the whole watchlist.
        active: app.page === 'watchlist' && !!card.show && !!card.show.id &&
                !!card.Window.window && !!card.Window.window.bookmarks[card.show.id]
        visible: active
        anchors.left: art.left
        anchors.bottom: art.bottom
        anchors.leftMargin: 8
        anchors.bottomMargin: card.show && card.show.missing ? 46 : 10
        width: 34
        height: 34
        sourceComponent: BacklogPriority {
            showKey: card.show && card.show.id || ''
            implicitWidth: 34
            implicitHeight: 34
        }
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
