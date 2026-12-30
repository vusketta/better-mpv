import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

// A small, poster-first library item. The geometry is identical while loading,
// when artwork is missing, and after the thumbnail arrives.
Item {
    id: card
    property var entry: null
    property string posterPath: ''
    property bool busy: false
    property bool showAge: false
    readonly property string ageBand: entry ? entry.ageRating || '' : ''
    readonly property string ageRegion: entry ? entry.ageRatingRegion || '' : ''
    readonly property string ageLabel: entry ? entry.ageRatingLabel || '' : ''
    readonly property string ageCaption: !showAge || !entry ? '' :
        ageBand === 'unknown' || !ageBand ? tr('Не указан') :
        ageRegion && ageRegion !== 'RU' ? '≈' + ageBand : ageBand
    readonly property string ageSourceCaption: ageCaption && ageRegion && ageRegion !== 'RU' ?
        tr('Приблизительный возраст: ') + ageCaption + ' (' + ageRegion +
        (ageLabel ? ' ' + ageLabel : '') + ')' : ageCaption
    readonly property bool available: !!entry && !busy
    readonly property bool external: !!entry && !!entry.url
    readonly property bool bookmarked: !!entry && !external && !!Window.window &&
                                       !!Window.window.bookmarks[entry.key]
    readonly property string cardIdentity: entry ? entry.identity || '' : ''
    readonly property string titleText: entry ? entry.title || '' : ''
    // Keep card actions and keyboard tab order unchanged. The page consumes
    // these states, not pointer motion or a network request.
    readonly property bool previewHovered: available && cardHover.hovered
    readonly property bool previewFocused: available && (bookmark.activeFocus || primary.activeFocus ||
                                                          more.activeFocus || menu.opened)
    property bool previewed: false
    signal openRequested()
    signal addRequested(bool watched, bool bookmark)
    signal dismissRequested()
    signal skipRequested()
    signal revealRequested(var item)
    onAvailableChanged: if (!available && menu.opened) menu.close()
    onCardIdentityChanged: if (menu.opened) menu.close()
    function tr(s) { return app.translations[s] || s }
    function reasonText() {
        if (!entry) return ''
        if (entry.reason === 'similar' && entry.reasonTitle)
            return tr('Похоже на: ') + entry.reasonTitle
        if (entry.reason === 'favorite' && entry.reasonGenre)
            return tr('Любимый жанр: ') + entry.reasonGenre
        if (entry.reason === 'ratings' && entry.reasonGenre)
            return tr('По вашей истории: ') + entry.reasonGenre
        return entry.reason === 'popular' ? tr('Популярное в TMDB') : tr('Ещё не смотрели')
    }
    // All caption rows use fixed heights. The shelf can size the art to
    // the available viewport height without depending on its own rowHeight.
    readonly property int captionHeight: 3 * content.spacing + 38 + 17 + 18
    implicitHeight: content.implicitHeight
    opacity: busy && entry ? 0.62 : 1

    HoverHandler { id: cardHover; blocking: false }

    Column {
        id: content
        width: parent.width
        spacing: 5
        // The focused menu button may move only when Column lays out the
        // caption, after the shelf and card heights have already changed.
        onPositioningComplete: {
            if (bookmark.activeFocus) card.revealRequested(bookmark)
            else if (primary.activeFocus) card.revealRequested(primary)
            else if (more.activeFocus) card.revealRequested(more)
        }
        Poster {
            id: art
            objectName: 'pick-art'
            width: parent.width
            height: Math.round(width * 1.5)
            path: card.posterPath
            title: card.titleText
            imageRadius: T.radius
            maxSourceWidth: 342
            Item {
                // A stage for missing art rather than showing the previous film.
                visible: !art.path
                anchors.fill: parent
                clip: true
                Rectangle {
                    anchors.fill: parent
                    gradient: Gradient {
                        GradientStop { position: 0; color: app.theme.colors.panelAlt }
                        GradientStop { position: 1; color: app.theme.colors.selected }
                    }
                }
                Repeater {
                    model: 3
                    Rectangle {
                        required property int index
                        width: art.width * (1.05 - index * 0.17)
                        height: width
                        radius: width / 2
                        x: art.width * 0.57 + index * 12
                        y: -width * 0.48 + index * 7
                        color: 'transparent'
                        border.width: 1
                        border.color: app.theme.colors.selectedBorder
                        opacity: 0.32
                    }
                }
                UiIcon {
                    anchors.centerIn: parent
                    visible: !card.entry
                    glyph: 'movie'
                    size: 32
                    color: app.theme.colors.faint
                }
                Text {
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    anchors.margins: 16
                    text: card.titleText
                    textFormat: Text.PlainText
                    color: app.theme.colors.ink2
                    font.family: T.display
                    font.pixelSize: Math.min(28, art.width / 7.6)
                    maximumLineCount: 4
                    wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                    elide: Text.ElideRight
                }
            }
            MouseArea {
                id: coverHover
                anchors.fill: parent
                enabled: card.available
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: card.openRequested()
            }
            Rectangle {
                visible: card.previewed
                anchors.fill: parent
                radius: T.radius
                color: T.transparent
                border.width: 1
                border.color: app.theme.colors.accent
            }
            Tag {
                visible: !!card.entry && !!card.entry.rating
                x: 8; y: 8
                glyph: 'star'
                text: card.entry ? card.entry.rating || '' : ''
                ink: app.theme.colors.gold
            }
            IconButton {
                id: bookmark
                objectName: 'pick-bookmark'
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.margins: 7
                visible: !!card.entry
                enabled: card.available
                implicitWidth: 34; implicitHeight: 34
                glyph: card.bookmarked ? 'bookmark' : 'bookmark_border'
                checked: card.bookmarked
                hint: card.tr(card.bookmarked ? 'Убрать из отложенного' : 'Отложить')
                onActiveFocusChanged: if (activeFocus) card.revealRequested(bookmark)
                onClicked: if (card.available) card.addRequested(false, true)
            }
            UiButton {
                id: primary
                objectName: 'pick-primary'
                anchors.left: parent.left; anchors.bottom: parent.bottom
                anchors.margins: 7
                visible: !!card.entry && !card.external
                enabled: card.available
                glyph: 'arrow_forward'
                readonly property string actionText: card.tr('Открыть')
                text: hovered || visualFocus ? actionText : ''
                width: text ? Math.min(implicitWidth, art.width - 14) : 33
                height: 32
                Accessible.name: actionText + ': ' + card.titleText
                ToolTip.visible: hovered
                ToolTip.text: card.titleText
                onActiveFocusChanged: if (activeFocus) card.revealRequested(primary)
                onClicked: if (card.available) card.openRequested()
            }
        }
        RowLayout {
            width: parent.width; height: 38
            spacing: 3
            Item {
                Layout.fillWidth: true; Layout.fillHeight: true
                Rectangle {
                    visible: !card.entry
                    width: parent.width * 0.74; height: 10; y: 7
                    radius: 4; color: app.theme.colors.raised
                }
                Text {
                    objectName: 'pick-title'
                    anchors.fill: parent
                    text: card.titleText
                    textFormat: Text.PlainText
                    color: app.theme.colors.ink
                    font.family: T.family
                    font.pixelSize: 15
                    font.weight: Font.Bold
                    lineHeightMode: Text.FixedHeight
                    lineHeight: 19
                    maximumLineCount: 2
                    wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                    elide: Text.ElideRight
                    HoverHandler { id: titleHover }
                    ToolTip.visible: truncated && titleHover.hovered
                    ToolTip.text: text
                }
            }
            IconButton {
                id: more
                objectName: 'pick-more'
                Layout.preferredWidth: 31; Layout.preferredHeight: 30
                Layout.alignment: Qt.AlignTop
                visible: !!card.entry
                enabled: card.available
                flatStyle: true
                hint: card.tr('Действия')
                glyph: 'more_horiz'
                onActiveFocusChanged: if (activeFocus) card.revealRequested(more)
                onClicked: menu.open()
                Popup {
                    id: menu
                    parent: more
                    x: more.width - width; y: -height - 5
                    width: 248
                    padding: 8; margins: 8
                    modal: true; focus: true
                    onOpened: watchedAction.forceActiveFocus()
                    onClosed: if (more.visible && more.enabled) more.forceActiveFocus()
                    background: Rectangle {
                        radius: T.radius
                        color: app.theme.colors.panelAlt
                        border.color: app.theme.colors.raisedHover
                    }
                    contentItem: ColumnLayout {
                        spacing: 3
                        UiButton {
                            objectName: 'pick-add'
                            visible: card.external
                            Layout.fillWidth: true
                            flatStyle: true; alignStart: true
                            glyph: 'add'; text: card.tr('Добавить в библиотеку')
                            onClicked: { menu.close(); if (card.available) card.addRequested(false, false) }
                        }
                        UiButton {
                            id: watchedAction
                            objectName: 'pick-watched'
                            Layout.fillWidth: true
                            flatStyle: true; alignStart: true
                            glyph: 'visibility'; text: card.tr('Уже смотрел')
                            onClicked: { menu.close(); if (card.available) card.addRequested(true, false) }
                        }
                        UiButton {
                            objectName: 'pick-skip'
                            Layout.fillWidth: true
                            flatStyle: true; alignStart: true
                            glyph: 'skip_next'; text: card.tr('Пропустить')
                            onClicked: { menu.close(); if (card.available) card.skipRequested() }
                        }
                        UiButton {
                            objectName: 'pick-hidden'
                            Layout.fillWidth: true
                            flatStyle: true; alignStart: true
                            glyph: 'visibility_off'; text: card.tr('Не интересно')
                            onClicked: { menu.close(); if (card.available) card.dismissRequested() }
                        }
                        UiButton {
                            visible: card.external
                            Layout.fillWidth: true
                            flatStyle: true; alignStart: true
                            glyph: 'open_in_new'; text: 'TMDB'
                            onClicked: { menu.close(); if (card.available) card.openRequested() }
                        }
                    }
                }
            }
        }
        Text {
            width: parent.width; height: 17
            objectName: 'pick-meta'
            text: card.entry ? [card.ageCaption, card.entry.year, card.entry.genres].filter(Boolean).join(' · ') : ''
            textFormat: Text.PlainText
            font.family: T.family; font.pixelSize: 12
            color: app.theme.colors.muted
            elide: Text.ElideRight
            HoverHandler { id: metaHover }
            ToolTip.visible: (truncated || card.ageSourceCaption !== card.ageCaption) && metaHover.hovered
            ToolTip.text: card.ageSourceCaption !== card.ageCaption
                ? [card.ageSourceCaption, card.entry.year, card.entry.genres].filter(Boolean).join(' · ') : text
        }
        RowLayout {
            width: parent.width; height: 18
            spacing: 5
            UiIcon {
                visible: !!card.entry
                glyph: card.entry && card.entry.reason === 'similar' ? 'grain' : 'auto_awesome'
                size: 14
                color: app.theme.colors.accent
            }
            Text {
                objectName: 'pick-reason'
                Layout.fillWidth: true
                text: card.reasonText()
                textFormat: Text.PlainText
                font.family: T.family; font.pixelSize: 12
                color: app.theme.colors.ink2
                elide: Text.ElideRight
                HoverHandler { id: whyHover }
                ToolTip.visible: truncated && whyHover.hovered
                ToolTip.text: text
            }
        }
    }
}
