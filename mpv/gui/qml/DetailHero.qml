import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import 'theme.js' as T

// A detail-specific, self-contained pre-play surface. The shared discovery
// HeroBanner retains its compact layout for home and library previews.
Rectangle {
    id: root
    required property var show
    property bool showRatingChartAction: false
    property bool inlineChart: false
    property alias personalActions: personalFlow.data
    signal ratingChartRequested()
    readonly property var pr: show.progress || null
    readonly property string title: String(show.displayTitle || show.folder || '')
    readonly property string posterPath: String(show.posterUrl || '')
    readonly property string backgroundPath: String(show.backdropUrl || show.posterUrl || '')
    readonly property bool cinematic: !!show.backdropUrl
    readonly property bool compact: width < 1000
    readonly property int inset: compact ? 20 : 32
    readonly property int gap: compact ? 18 : 32
    readonly property int posterWidth: Math.round(Math.max(144, Math.min(280, width * (compact ? 0.235 : 0.22))))
    readonly property bool linkable: !!show.manual || !!show.linkedId
    readonly property bool detach: !!show.linkedId || !!show.pendingLink
    readonly property bool unavailable: !!show.missing || !!show.offline
    readonly property bool playable: !show.manual && !unavailable && !!(pr ? pr.primaryPath : show.primaryPath)
    property bool expandedOverview: false
    onTitleChanged: expandedOverview = false
    readonly property string summary: String(show.overview || (app.metaFetching && !show.metaAvailable
        ? tr('Загружаем описание и постер…') : ''))
    function tr(key) { return app.translations[key] || key }
    function cap(s) {
        s = String(s || '')
        return s.charAt(0).toUpperCase() + s.slice(1)
    }

    implicitHeight: Math.max(root.compact ? (root.inlineChart ? 370 : 340) : 400, Math.max(posterWidth * 1.5, contentCol.implicitHeight) + inset * 2)
    color: app.theme.colors.panel
    radius: T.radiusLg
    clip: true

    Image {
        objectName: 'detail-poster-backdrop'
        anchors.fill: parent
        source: root.backgroundPath
        visible: status === Image.Ready
        fillMode: Image.PreserveAspectCrop
        asynchronous: true
        cache: true
        smooth: true
        // Detailed backdrop when cached; tiny poster decode for a soft fallback.
        sourceSize: root.cinematic ? Qt.size(768, -1) : Qt.size(56, 84)
        opacity: 0.62
        horizontalAlignment: Image.AlignRight
    }
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0; color: T.alpha(app.theme.colors.bg, 0.40) }
            GradientStop { position: 0.36; color: T.alpha(app.theme.colors.bg, 0.81) }
            GradientStop { position: 0.68; color: T.alpha(app.theme.colors.bg, 0.77) }
            GradientStop { position: 1.0; color: T.alpha(app.theme.colors.bg, root.compact ? 0.75 : 0.29) }
        }
    }
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0; color: T.alpha(app.theme.colors.bg, 0.12) }
            GradientStop { position: 0.62; color: T.alpha(app.theme.colors.bg, 0.04) }
            GradientStop { position: 1; color: T.alpha(app.theme.colors.bg, 0.92) }
        }
    }
    Rectangle {
        anchors.fill: parent
        radius: root.radius
        color: T.transparent
        border.color: app.theme.colors.line
    }

    RowLayout {
        anchors.fill: parent
        anchors.margins: root.inset
        spacing: root.gap
        Poster {
            objectName: 'detail-foreground-poster'
            Layout.preferredWidth: root.posterWidth
            Layout.preferredHeight: Math.round(root.posterWidth * 1.5)
            Layout.alignment: Qt.AlignTop
            path: root.posterPath
            title: root.title
            imageRadius: T.radiusLg
            maxSourceWidth: 500
        }

        ColumnLayout {
            id: contentCol
            Layout.fillWidth: true
            Layout.maximumWidth: 700
            Layout.alignment: Qt.AlignVCenter
            spacing: 10

            Flow {
                Layout.fillWidth: true
                spacing: 8
                Tag {
                    text: String(root.show.kindLabel || '')
                    ink: app.theme.colors.accent
                }
                Tag {
                    visible: !!root.show.manual || root.unavailable
                    text: root.show.manual ? root.tr('Без файла') : root.show.offline
                        ? root.tr('Папка недоступна') : root.tr('Нет на диске')
                    glyph: root.show.manual ? 'folder_open' : 'error_outline'
                    ink: root.show.manual ? app.theme.colors.ink : app.theme.colors.danger
                }
                Tag {
                    visible: !!root.show.seasonCountText && root.show.kind !== 'movie' && !root.show.manual
                    text: String(root.show.seasonCountText || '')
                }
                Tag {
                    visible: !!root.show.episodeCountText && root.show.kind !== 'movie' && !root.show.manual
                    text: String(root.show.episodeCountText || '')
                }
            }

            Text {
                objectName: 'show-title'
                Layout.fillWidth: true
                text: root.title
                color: app.theme.colors.ink
                textFormat: Text.PlainText
                font.family: T.family
                font.pixelSize: root.compact ? 34 : 50
                font.weight: Font.Bold
                font.letterSpacing: -0.8
                minimumPixelSize: 24
                fontSizeMode: Text.HorizontalFit
                wrapMode: Text.Wrap
                maximumLineCount: 2
                elide: Text.ElideRight
                HoverHandler { id: titleHover }
                ToolTip.visible: titleHover.hovered && truncated
                ToolTip.text: text
            }
            Text {
                Layout.fillWidth: true
                visible: text.length > 0
                text: root.show.originalTitle && root.show.originalTitle !== root.title ? String(root.show.originalTitle) : ''
                textFormat: Text.PlainText
                elide: Text.ElideRight
                color: app.theme.colors.muted
                font.family: T.family
                font.pixelSize: 15
            }
            Flow {
                Layout.fillWidth: true
                visible: !!root.show.hasRating || !!root.show.hasYear || !!root.show.genresText
                spacing: 8
                Tag {
                    visible: !!root.show.hasRating
                    glyph: 'star'
                    text: String(root.show.ratingText || '')
                    ink: app.theme.colors.gold
                }
                Tag {
                    visible: !!root.show.hasYear
                    text: String(root.show.yearText || '')
                }
                Tag {
                    width: Math.min(implicitWidth, parent.width)
                    visible: text.length > 0
                    text: String(root.show.genresText || '')
                }
            }

            Text {
                id: synopsis
                objectName: 'detail-synopsis'
                Layout.fillWidth: true
                Layout.maximumWidth: 640
                visible: root.summary.length > 0
                text: root.summary
                textFormat: Text.PlainText
                color: app.theme.colors.ink2
                font.family: T.family
                font.pixelSize: 15
                lineHeight: 1.32
                wrapMode: Text.Wrap
                maximumLineCount: root.expandedOverview ? 10000 : root.compact ? 3 : 5
                elide: Text.ElideRight
            }
            UiButton {
                objectName: 'expand-detail-synopsis'
                visible: root.expandedOverview || synopsis.truncated
                implicitHeight: 30
                flatStyle: true
                alignStart: true
                glyph: root.expandedOverview ? 'expand_less' : 'expand_more'
                text: root.expandedOverview ? root.tr('Свернуть описание') : root.tr('Читать описание')
                onClicked: root.expandedOverview = !root.expandedOverview
            }

            ColumnLayout {
                Layout.fillWidth: true
                Layout.maximumWidth: 470
                visible: root.pr !== null
                spacing: 5
                RowLayout {
                    Layout.fillWidth: true
                    visible: !!root.pr && !!root.pr.remainingLabel
                    ProgressLine {
                        Layout.fillWidth: true
                        fraction: root.pr ? Number(root.pr.percentBar || 0) / 100 : 0
                        fillColor: root.pr && root.pr.barGreen ? app.theme.colors.green : app.theme.colors.accent
                    }
                    Text {
                        text: root.pr ? root.cap(root.pr.remainingLabel) : ''
                        color: root.pr && root.pr.barGreen ? app.theme.colors.green : app.theme.colors.ink
                        font.family: T.family
                        font.pixelSize: 13
                        font.weight: Font.DemiBold
                    }
                }
                Text {
                    Layout.fillWidth: true
                    visible: text.length > 0
                    text: root.pr ? String(root.pr.caption || '') : ''
                    color: app.theme.colors.muted
                    font.family: T.family
                    font.pixelSize: 13
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                }
            }

            Flow {
                objectName: 'detail-playback-actions'
                Layout.fillWidth: true
                Layout.topMargin: 3
                spacing: 8
                UiButton {
                    objectName: 'detail-play'
                    width: Math.min(implicitWidth, parent.width)
                    visible: !root.show.manual && !root.unavailable
                    primary: true
                    glyph: 'play_arrow'
                    text: !app.features.resume && root.pr && root.pr.resumeKind === 'continue'
                        ? root.tr('Сначала') : String((root.pr ? root.pr.primaryLabel : root.show.primaryLabel) || root.tr('Смотреть'))
                    enabled: root.playable
                    onClicked: app.playShow(root.show.id)
                }
                UiButton {
                    objectName: 'manual-link'
                    width: Math.min(implicitWidth, parent.width)
                    visible: root.linkable
                    primary: !!root.show.manual && !root.detach
                    glyph: root.detach ? 'link_off' : 'link'
                    enabled: !app.scanActive
                    text: root.detach ? root.tr('Отменить связывание') : root.tr('Связать с файлом')
                    onClicked: {
                        if (root.detach) app.unlinkManual(root.show.linkedId || root.show.id)
                        else picker.choose(root.show.id)
                    }
                }
                UiButton {
                    width: Math.min(implicitWidth, parent.width)
                    visible: !!(root.pr && root.pr.showNext) && !root.unavailable
                    glyph: 'skip_next'
                    text: !root.compact && root.pr && root.pr.nextLabel
                        ? root.tr('Следующая серия · ') + root.pr.nextLabel : root.tr('Следующая серия')
                    onClicked: app.playShowNext(root.show.id)
                }
                UiButton {
                    width: Math.min(implicitWidth, parent.width)
                    visible: !!root.show.restartLabel && !!root.pr && !root.unavailable
                        && (app.features.resume || root.pr.resumeKind !== 'continue')
                    glyph: 'restart_alt'
                    text: String(root.show.restartLabel || '')
                    onClicked: app.playEpisode(root.pr.activePath, root.show.id, true)
                }
                UiButton {
                    objectName: 'open-episode-heatmap'
                    visible: root.showRatingChartAction
                    width: Math.min(implicitWidth, parent.width)
                    glyph: 'bar_chart'
                    text: root.tr('Оценки серий')
                    onClicked: root.ratingChartRequested()
                }
            }
            Text {
                Layout.fillWidth: true
                visible: text.length > 0
                text: root.show.pendingLink ? root.tr('Связанный файл недоступен')
                    : root.show.linkedId ? root.tr('Ручная запись') + (root.show.manualWatched
                        ? ' · ' + root.tr('Просмотрено') : '') + ' · ' + root.show.manualTitle : ''
                textFormat: Text.PlainText
                elide: Text.ElideRight
                color: app.theme.colors.ink2
                font.family: T.family
                font.pixelSize: 13
            }

            Flow {
                id: personalFlow
                objectName: 'detail-personal-actions'
                Layout.fillWidth: true
                spacing: 8
            }
        }
        Item { Layout.fillWidth: true; Layout.preferredWidth: 1; Layout.maximumWidth: root.compact ? 0 : 10000; visible: !root.compact }
    }

    ManualLinkDialog { id: picker }
}

