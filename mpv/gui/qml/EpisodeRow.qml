import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

Rectangle {
    id: root
    property var ep: ({})
    property string showId: ''
    property string currentPath: ''
    property bool paused: false
    readonly property bool spoilerHidden: !!ep.spoilerHidden
    property int completedWatchCount: 0

    function pathKey(value) { return String(value || '').replace(/\\/g, '/').toLowerCase() }
    function ratingHint() {
        if (!root.ep || !root.ep.hasRating) return ''
        let votes = Number(root.ep.ratingVotes) || 0
        let suffix = votes > 0 ? ' · ' + votes + ' ' + T.plural(votes, win.tr('голос'), win.tr('голоса'), win.tr('голосов')) : ''
        let source = String(root.ep.ratingSource || 'TMDB')
        let label = source === 'IMDb' ? win.tr('Рейтинг IMDb (OMDb)') : win.tr('Рейтинг ') + source
        return label + ' · ' + String(root.ep.ratingText || '') + suffix
    }
    readonly property bool isCurrent: currentPath.length > 0 && pathKey(ep.path) === pathKey(currentPath)
    readonly property bool partial: !!ep.partial && !isCurrent
    readonly property bool finished: !!ep.finished && !isCurrent

    enabled: !ep.missing
    readonly property string stateText: ep.offline ? win.tr('Папка недоступна')
        : ep.missing ? win.tr('Нет на диске')
        : isCurrent
        ? (paused ? win.tr('На паузе') : win.tr('Сейчас в плеере'))
        : (finished ? win.tr('Просмотрено') : (partial ? String(ep.stateLabel || '') : win.tr('Не начато')))
    readonly property color stateInk: isCurrent || finished ? win.themeColors.green : (partial ? win.themeColors.accent : win.themeColors.muted)

    implicitHeight: 66
    radius: 12
    color: isCurrent ? win.themeColors.selected : win.themeColors.panel
    border.width: isCurrent ? 1:0
    border.color: win.themeColors.accentBorder

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: 16
        anchors.rightMargin: 12
        spacing: 14

        Rectangle {
            id: thumb
            Layout.preferredWidth: 96
            Layout.preferredHeight: 54
            Layout.alignment: Qt.AlignVCenter
            radius: 8
            color: win.themeColors.panelAlt
            clip: true

            Image {
                id: still
                anchors.fill: parent
                source: root.ep && root.ep.stillUrl ? String(root.ep.stillUrl) : ''
                fillMode: Image.PreserveAspectCrop
                asynchronous: true
                cache: true
                smooth: true
                sourceSize.width: 192
                sourceSize.height: 108
                visible: status === Image.Ready
                opacity: status === Image.Ready ? 1 : 0
                Behavior on opacity { NumberAnimation { duration: T.speedSlow } }
            }
            UiIcon {
                visible: still.status !== Image.Ready
                anchors.centerIn: parent
                glyph: 'play_circle'
                size: 24
                color: win.themeColors.faint
            }
            Rectangle {
                visible: root.isCurrent
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                height: 3
                color: win.themeColors.accent
            }
        }

        Text {
            textFormat: Text.PlainText
            Layout.preferredWidth: 64
            Layout.alignment: Qt.AlignVCenter
            text: root.ep.label || ''
            elide: Text.ElideRight
            maximumLineCount: 1
            color: win.themeColors.ink
            font.family: T.family
            font.pixelSize: 17
            font.weight: Font.DemiBold
        }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignVCenter
            spacing: 2

            Text {
                id: titleText
                readonly property bool hasTitle: !!(root.ep && root.ep.episodeTitle)
                textFormat: Text.PlainText
                Layout.fillWidth: true
                text: root.spoilerHidden ? win.tr('Сведения скрыты') : titleText.hasTitle ? String(root.ep.episodeTitle) : String(root.ep && root.ep.filename || '')
                color: titleText.hasTitle ? win.themeColors.ink : win.themeColors.ink2
                font.family: T.family
                font.pixelSize: titleText.hasTitle ? 15 : 14
                font.weight: titleText.hasTitle ? Font.DemiBold : Font.Normal
                elide: titleText.hasTitle ? Text.ElideRight : Text.ElideMiddle
                maximumLineCount: 1
                HoverHandler { id: titleHover }
                ToolTip.visible: titleHover.hovered && titleText.hasTitle && !root.spoilerHidden
                ToolTip.delay: 600
                ToolTip.text: root.spoilerHidden ? '' : [root.ep.label, root.ep.episodeTitle, root.ep.filename].filter(Boolean).join(' · ')
            }
            Text {
                textFormat: Text.PlainText
                Layout.fillWidth: true
                objectName: 'episode-completed-watches'
                visible: root.partial || root.isCurrent || root.completedWatchCount > 0
                readonly property string playbackText: root.isCurrent
                    ? (root.paused ? win.tr('Воспроизведение приостановлено')
                                   : win.tr('Воспроизводится сейчас'))
                    : (root.partial ? String(root.ep.progressText || '') : '')
                readonly property string countText: root.completedWatchCount > 0
                    ? win.tr('Досмотрено до конца: ') + root.completedWatchCount : ''
                text: [playbackText, countText].filter(Boolean).join(' · ')
                color: win.themeColors.muted
                font.family: T.family
                font.pixelSize: 12
                elide: Text.ElideRight
                maximumLineCount: 1
            }
        }

        IconButton {
            objectName: 'episode-spoiler-toggle'
            visible: !!root.ep.spoilerAvailable
            Layout.alignment: Qt.AlignVCenter
            flatStyle: true
            glyph: root.spoilerHidden ? 'visibility' : 'visibility_off'
            hint: root.spoilerHidden
                ? win.tr('Показать сведения о серии')
                : win.tr('Скрыть сведения о серии')
            onClicked: app.toggleEpisodeSpoilers(root.ep.path)
        }
        MarkButton {
            visible: app.features.marks
            showKey: root.showId
            path: root.ep.path || ''
            title: root.ep.episodeTitle ? [root.ep.label, root.ep.episodeTitle].filter(Boolean).join(' · ') : (root.ep.label || '')
            done: !!root.ep.finished
        }
        Tag {
            id: ratingTag
            visible: !!(root.ep && root.ep.hasRating)
            Layout.alignment: Qt.AlignVCenter
            glyph: 'star'
            text: root.ep ? String(root.ep.ratingText || '') : ''
            ink: win.themeColors.gold
            Accessible.name: visible
                ? ((root.ep.ratingSource === 'IMDb' ? win.tr('Рейтинг IMDb ') : win.tr('Рейтинг TMDB ')) + text)
                : ''
            HoverHandler { id: ratingHover }
            ToolTip.visible: ratingHover.hovered && visible
            ToolTip.delay: 450
            ToolTip.text: root.ratingHint()
        }

        Tag {
            Layout.alignment: Qt.AlignVCenter
            text: root.stateText
            ink: root.stateInk
        }

        UiButton {
            Layout.alignment: Qt.AlignVCenter
            visible: root.isCurrent || (root.partial && app.features.resume)
            glyph: 'restart_alt'
            text: win.tr('Сначала')
            onClicked: app.playEpisode(root.ep.path, root.showId, true)
        }
        UiButton {
            Layout.alignment: Qt.AlignVCenter
            visible: root.partial
            primary: true
            glyph: 'play_arrow'
            text: app.features.resume ? win.tr('Продолжить') : win.tr('Сначала')
            onClicked: app.playEpisode(root.ep.path, root.showId, false)
        }
        UiButton {
            Layout.alignment: Qt.AlignVCenter
            visible: !root.isCurrent && !root.partial
            glyph: 'play_arrow'
            text: win.tr('Смотреть')
            onClicked: app.playEpisode(root.ep.path, root.showId, true)
        }
    }
}
