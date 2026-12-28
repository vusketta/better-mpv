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
        let suffix = votes > 0 ? ' · ' + votes + ' ' + T.plural(votes, (app.translations['голос'] || 'голос'), (app.translations['голоса'] || 'голоса'), (app.translations['голосов'] || 'голосов')) : ''
        let source = String(root.ep.ratingSource || 'TMDB')
        let label = source === 'IMDb' ? (app.translations['Рейтинг IMDb (OMDb)'] || 'Рейтинг IMDb (OMDb)') : (app.translations['Рейтинг '] || 'Рейтинг ') + source
        return label + ' · ' + String(root.ep.ratingText || '') + suffix
    }
    readonly property bool isCurrent: currentPath.length > 0 && pathKey(ep.path) === pathKey(currentPath)
    readonly property bool partial: !!ep.partial && !isCurrent
    readonly property bool finished: !!ep.finished && !isCurrent

    enabled: !ep.missing
    readonly property string stateText: ep.offline ? (app.translations['Папка недоступна'] || 'Папка недоступна')
        : ep.missing ? (app.translations['Нет на диске'] || 'Нет на диске')
        : isCurrent
        ? (paused ? (app.translations['На паузе'] || 'На паузе') : (app.translations['Сейчас в плеере'] || 'Сейчас в плеере'))
        : (finished ? (app.translations['Просмотрено'] || 'Просмотрено') : (partial ? String(ep.stateLabel || '') : (app.translations['Не начато'] || 'Не начато')))
    readonly property color stateInk: isCurrent || finished ? app.theme.colors.green : (partial ? app.theme.colors.accent : app.theme.colors.muted)

    implicitHeight: 66
    radius: 12
    color: isCurrent ? app.theme.colors.selected : app.theme.colors.panel
    border.width: isCurrent ? 1:0
    border.color: app.theme.colors.accentBorder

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
            color: app.theme.colors.panelAlt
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
                color: app.theme.colors.faint
            }
            Rectangle {
                visible: root.isCurrent
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                height: 3
                color: app.theme.colors.accent
            }
        }

        Text {
            textFormat: Text.PlainText
            Layout.preferredWidth: 64
            Layout.alignment: Qt.AlignVCenter
            text: root.ep.label || ''
            elide: Text.ElideRight
            maximumLineCount: 1
            color: app.theme.colors.ink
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
                text: root.spoilerHidden ? (app.translations['Сведения скрыты'] || 'Сведения скрыты') : titleText.hasTitle ? String(root.ep.episodeTitle) : String(root.ep && root.ep.filename || '')
                color: titleText.hasTitle ? app.theme.colors.ink : app.theme.colors.ink2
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
                    ? (root.paused ? (app.translations['Воспроизведение приостановлено'] || 'Воспроизведение приостановлено')
                                   : (app.translations['Воспроизводится сейчас'] || 'Воспроизводится сейчас'))
                    : (root.partial ? String(root.ep.progressText || '') : '')
                readonly property string countText: root.completedWatchCount > 0
                    ? (app.translations['Досмотрено до конца: '] || 'Досмотрено до конца: ') + root.completedWatchCount : ''
                text: [playbackText, countText].filter(Boolean).join(' · ')
                color: app.theme.colors.muted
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
                ? (app.translations['Показать сведения о серии'] || 'Показать сведения о серии')
                : (app.translations['Скрыть сведения о серии'] || 'Скрыть сведения о серии')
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
            ink: app.theme.colors.gold
            Accessible.name: visible
                ? ((root.ep.ratingSource === 'IMDb' ? (app.translations['Рейтинг IMDb '] || 'Рейтинг IMDb ') : (app.translations['Рейтинг TMDB '] || 'Рейтинг TMDB ')) + text)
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
            text: (app.translations['Сначала'] || 'Сначала')
            onClicked: app.playEpisode(root.ep.path, root.showId, true)
        }
        UiButton {
            Layout.alignment: Qt.AlignVCenter
            visible: root.partial
            primary: true
            glyph: 'play_arrow'
            text: app.features.resume ? (app.translations['Продолжить'] || 'Продолжить') : (app.translations['Сначала'] || 'Сначала')
            onClicked: app.playEpisode(root.ep.path, root.showId, false)
        }
        UiButton {
            Layout.alignment: Qt.AlignVCenter
            visible: !root.isCurrent && !root.partial
            glyph: 'play_arrow'
            text: (app.translations['Смотреть'] || 'Смотреть')
            onClicked: app.playEpisode(root.ep.path, root.showId, true)
        }
    }
}
