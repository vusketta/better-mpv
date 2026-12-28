import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

Rectangle {
    id: card
    property var entry: null
    property bool busy: false
    property real artWidth: 200
    readonly property bool available: !!entry && !busy
    readonly property bool external: !!entry && !!entry.url
    readonly property bool bookmarked: !!entry && !external && !!app.watchlist[entry.key]
    signal openRequested()
    signal addRequested(bool watched, bool bookmark)
    signal dismissRequested()
    signal revealRequested(var item)
    function tr(source) { return app.translations[source] || source }

    radius: T.radiusLg
    color: app.theme.colors.panel
    border.color: activeFocus ? app.theme.colors.accent : app.theme.colors.raised
    implicitHeight: content.implicitHeight + 20
    activeFocusOnTab: !!entry
    Accessible.role: Accessible.Button
    Accessible.name: entry ? entry.title : tr('Загрузка…')
    onActiveFocusChanged: if (activeFocus) revealRequested(card)
    Keys.onReturnPressed: if (available) external ? addRequested(false, false) : openRequested()
    Keys.onEnterPressed: if (available) external ? addRequested(false, false) : openRequested()
    Keys.onSpacePressed: if (available) external ? addRequested(false, false) : openRequested()

    function reasonText() {
        if (!entry) return ""
        if (entry.reason === "favorite")
            return tr("Любимый жанр: ") + entry.reasonGenre
        if (entry.reason === "ratings")
            return tr("По вашей истории: ") + entry.reasonGenre
        return entry.reason === "popular" ? tr("Популярное в TMDB") : tr("Из библиотеки")
    }

    ColumnLayout {
        id: content
        width: Math.max(0, card.width - 20)
        anchors.top: parent.top
        anchors.topMargin: 10
        anchors.horizontalCenter: parent.horizontalCenter
        spacing: 7

        Poster {
            id: art
            Layout.alignment: Qt.AlignHCenter
            Layout.preferredWidth: Math.min(content.width, card.artWidth)
            Layout.preferredHeight: Layout.preferredWidth * 1.5
            path: card.entry ? card.entry.poster : ""
            title: card.entry ? card.entry.title : ""
            imageRadius: T.radius
            Tag {
                visible: !!card.entry && !!card.entry.rating
                x: 8; y: 8
                glyph: "star"
                text: card.entry ? card.entry.rating : ""
                ink: app.theme.colors.gold
            }
            MouseArea {
                anchors.fill: parent
                enabled: card.available
                cursorShape: Qt.PointingHandCursor
                onClicked: card.openRequested()
            }
        }
        Text {
            objectName: 'pick-title'
            Layout.fillWidth: true
            Layout.preferredHeight: 44
            lineHeightMode: Text.FixedHeight
            lineHeight: 20
            verticalAlignment: Text.AlignVCenter
            text: card.entry ? card.entry.title : ""
            textFormat: Text.PlainText
            color: app.theme.colors.ink
            font.family: T.family
            font.pixelSize: 17
            font.bold: true
            maximumLineCount: 2
            wrapMode: Text.WrapAtWordBoundaryOrAnywhere
            elide: Text.ElideRight
            ToolTip.visible: truncated && titleHover.hovered
            ToolTip.text: text
            HoverHandler { id: titleHover }
        }
        Text {
            Layout.fillWidth: true
            text: card.entry ? [card.entry.year, card.entry.genres].filter(Boolean).join(" · ") : ""
            textFormat: Text.PlainText
            color: app.theme.colors.muted
            font.family: T.family
            font.pixelSize: 13
            elide: Text.ElideRight
            HoverHandler { id: metaHover }
            ToolTip.visible: truncated && metaHover.hovered
            ToolTip.text: text
        }
        Text {
            objectName: 'pick-reason'
            Layout.fillWidth: true
            text: card.reasonText()
            textFormat: Text.PlainText
            color: app.theme.colors.accent
            font.family: T.family
            font.pixelSize: 13
            elide: Text.ElideRight
            ToolTip.visible: truncated && whyHover.hovered
            ToolTip.text: text
            HoverHandler { id: whyHover }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 5
            UiButton {
                id: primaryAction
                objectName: 'pick-primary'
                onActiveFocusChanged: if (activeFocus) card.revealRequested(primaryAction)
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                enabled: card.available
                primary: true
                text: card.external ? card.tr("Добавить") : card.tr("Открыть")
                ToolTip.visible: hovered && card.external
                ToolTip.text: card.tr("Добавить в библиотеку")
                onClicked: card.external ? card.addRequested(false, false) : card.openRequested()
            }
            UiButton {
                id: bookmarkAction
                objectName: 'pick-bookmark'
                onActiveFocusChanged: if (activeFocus) card.revealRequested(bookmarkAction)
                Layout.preferredWidth: 44
                enabled: card.available
                glyph: card.bookmarked ? 'bookmark' : 'bookmark_border'
                checked: card.bookmarked
                Accessible.name: card.tr("Отложить")
                ToolTip.visible: hovered
                ToolTip.text: card.tr("Отложить")
                onClicked: card.addRequested(false, true)
            }
            UiButton {
                id: more
                objectName: 'pick-more'
                onActiveFocusChanged: if (activeFocus) card.revealRequested(more)
                Layout.preferredWidth: 44
                enabled: card.available
                glyph: 'more_horiz'
                Accessible.name: card.tr("Действия")
                ToolTip.visible: hovered && !menu.visible
                ToolTip.text: card.tr("Действия")
                onClicked: menu.open()
                Popup {
                    id: menu
                    parent: more
                    x: more.width - width
                    y: -height - 5
                    width: 218
                    padding: 8
                    margins: 10
                    modal: true
                    focus: true
                    onOpened: watchedAction.forceActiveFocus()
                    onClosed: if (more.visible) more.forceActiveFocus()
                    background: Rectangle {
                        radius: T.radius
                        color: app.theme.colors.panelAlt
                        border.color: app.theme.colors.raisedHover
                    }
                    contentItem: ColumnLayout {
                        spacing: 3
                        UiButton {
                            id: watchedAction
                            objectName: 'pick-watched'
                            Layout.fillWidth: true
                            flatStyle: true
                            alignStart: true
                            glyph: "visibility"
                            text: card.tr("Уже смотрел")
                            onClicked: { menu.close(); card.addRequested(true, false) }
                        }
                        UiButton {
                            objectName: 'pick-hidden'
                            Layout.fillWidth: true
                            flatStyle: true
                            alignStart: true
                            glyph: "visibility_off"
                            text: card.tr("Не интересно")
                            onClicked: { menu.close(); card.dismissRequested() }
                        }
                        UiButton {
                            Layout.fillWidth: true
                            visible: card.external
                            flatStyle: true
                            alignStart: true
                            glyph: "open_in_new"
                            text: "TMDB"
                            onClicked: { menu.close(); card.openRequested() }
                        }
                    }
                }
            }
        }
    }
}
