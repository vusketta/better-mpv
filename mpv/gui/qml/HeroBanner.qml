import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import 'theme.js' as T

Rectangle {
    id: root
    property var show: ({})
    property bool detail: false
    property bool showRatingChartAction: false
    signal ratingChartRequested()

    readonly property var pr: show && show.progress ? show.progress : null
    readonly property string title: show ? String(show.displayTitle || show.folder || '') : ''
    readonly property string bgPath: show ? String(detail ? (show.posterUrl || '') : (show.backdropUrl || show.posterUrl || '')) : ''
    readonly property string posterPath: show ? String(show.posterUrl || '') : ''
    readonly property int posterWidth: root.width < 970 ? 132 : 156
    readonly property real detailInfoWidth: Math.max(100, root.width - root.posterWidth - 80)

    function cap(text) {
        var s = String(text || '')
        return s.length > 0 ? s.charAt(0).toUpperCase() + s.slice(1) : s
    }
    function kickerText() {
        if (!show || !show.id) return ''
        if (show.manual) return String(show.kindLabel || (app.translations['Сериал'] || 'Сериал')) + (app.translations[' · без файла'] || ' · без файла')
        if (show.kind === 'movie') return (app.translations['Фильм'] || 'Фильм')
        if (detail) return show.seasonCountText + ' · ' + show.episodeCountText
        if (pr && pr.activeLabel) return String(pr.activeLabel) + ' · ' + String(show.kindLabel || (app.translations['Сериал'] || 'Сериал'))
        return String(show.kindLabel || (app.translations['Сериал'] || 'Сериал'))
    }

    readonly property int baseHeight: detail ? 368 : Math.max(352, Math.min(430, width * 0.40))

    radius: root.detail ? T.radiusLg : 0
    color: app.theme.colors.panel
    clip: true
    // Высота следует за содержимым: на узком окне описание и кнопки могут занять больше строк.
    implicitHeight: Math.max(baseHeight, contentCol.implicitHeight + 46)

    // Фон: кадр из TMDB (или постер), затем градиентное затемнение.
    Poster {
        visible: !root.detail
        anchors.fill: parent
        path: root.detail ? "" : root.bgPath
        // Match the TMDB download widths; let Qt scale the decoded image when painting.
        maxSourceWidth: root.show && root.show.backdropUrl ? 1280 : 500
        title: root.title
        showTitle: false
        imageRadius: 0
    }
    Image {
        objectName: 'detail-poster-backdrop'
        visible: root.detail && status === Image.Ready
        anchors.fill: parent
        source: root.detail ? root.bgPath : ''
        asynchronous: true
        cache: true
        smooth: true
        fillMode: Image.PreserveAspectCrop
        // Decode a tiny static image and upscale for a soft, inexpensive background.
        sourceSize: Qt.size(48, 72)
        opacity: 0.52
    }
    Rectangle {
        visible: root.detail
        anchors.fill: parent
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0; color: T.alpha(app.theme.colors.bg, 0.16) }
            GradientStop { position: 0.31; color: T.alpha(app.theme.colors.bg, 0.68) }
            GradientStop { position: 1; color: T.alpha(app.theme.colors.bg, 0.88) }
        }
    }
    Rectangle {
        visible: !root.detail
        anchors.fill: parent
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0.0; color: T.alpha(app.theme.colors.bg, 1.0) }
            GradientStop { position: 0.45; color: T.alpha(app.theme.colors.bg, 0.90) }
            GradientStop { position: 0.64; color: T.alpha(app.theme.colors.bg, 0.71) }
            GradientStop { position: 0.81; color: T.alpha(app.theme.colors.bg, 0.13) }
            GradientStop { position: 1.0; color: T.alpha(app.theme.colors.bg, 0.03) }
        }
    }
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0.0; color: T.alpha(app.theme.colors.bg, root.detail ? 0.22 : 0.10) }
            GradientStop { position: 0.55; color: T.alpha(app.theme.colors.bg, 0.0) }
            GradientStop { position: 1.0; color: T.alpha(app.theme.colors.bg, 1.0) }
        }
    }

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: root.width < 820 ? 22 : 30
        anchors.rightMargin: root.width < 820 ? 22 : 30
        anchors.topMargin: 22
        anchors.bottomMargin: 24
        spacing: root.width < 820 ? 20 : 28

        Poster {
            Layout.preferredWidth: root.posterWidth
            visible: root.detail || (root.posterPath.length > 0 && !root.show.backdropUrl)
            objectName: 'detail-foreground-poster'
            Layout.preferredHeight: Math.round(root.posterWidth * 1.5)
            Layout.alignment: Qt.AlignVCenter
            path: visible ? root.posterPath : ""
            maxSourceWidth: 500
            title: root.title
            imageRadius: 12
        }

        ColumnLayout {
            id: contentCol
            Layout.fillWidth: true
            Layout.alignment: Qt.AlignVCenter
            spacing: 0

            Text {
                textFormat: Text.PlainText
                Layout.fillWidth: true
                Layout.maximumWidth: root.detail ? root.detailInfoWidth : Math.min(root.width * 0.53, 740)
                text: root.kickerText().toUpperCase()
                color: app.theme.colors.accent
                font.family: T.family
                font.pixelSize: 14
                font.weight: Font.DemiBold
                font.letterSpacing: 1.4
                elide: Text.ElideRight
                maximumLineCount: 1
            }

            Text {
                textFormat: Text.PlainText
                Layout.fillWidth: true
                Layout.maximumWidth: root.detail ? root.detailInfoWidth : Math.min(root.width * 0.53, 740)
                Layout.topMargin: 10
                objectName: 'show-title'
                text: root.title
                color: app.theme.colors.ink
                font.family: T.family
                font.pixelSize: root.detail && root.width < 760 ? 32 : root.width < 950 ? 38 : 52
                font.weight: Font.Bold
                font.letterSpacing: -1.0
                lineHeight: 0.98
                wrapMode: Text.Wrap
                verticalAlignment: Text.AlignVCenter
                fontSizeMode: Text.HorizontalFit
                minimumPixelSize: 28
                maximumLineCount: root.detail ? 3 : 2
                elide: Text.ElideRight
                HoverHandler { id: titleHover }
                ToolTip.visible: titleHover.hovered && truncated
                ToolTip.text: text
            }

            Flow {
                Layout.fillWidth: true
                Layout.maximumWidth: root.detail ? root.detailInfoWidth : Math.min(root.width * 0.53, 740)
                Layout.topMargin: 14
                spacing: 8

                Tag {
                    width: Math.min(implicitWidth, parent.width)
                    visible: !!(root.show && root.show.missing)
                    text: root.show && root.show.offline
                        ? (app.translations['Папка недоступна'] || 'Папка недоступна')
                        : (app.translations['Нет на диске'] || 'Нет на диске')
                    ink: app.theme.colors.danger
                }
                Tag {
                    width: Math.min(implicitWidth, parent.width)
                    visible: !!(root.show && root.show.hasRating)
                    glyph: 'star'
                    text: root.show ? String(root.show.ratingText || '') : ''
                    ink: app.theme.colors.gold
                }
                Tag {
                    width: Math.min(implicitWidth, parent.width)
                    visible: !!(root.show && root.show.hasYear)
                    text: root.show ? String(root.show.yearText || '') : ''
                    ink: app.theme.colors.ink
                }
                Tag {
                    width: Math.min(implicitWidth, parent.width)
                    visible: !!(root.show && root.show.genresText && root.show.genresText.length > 0)
                    text: root.show ? String(root.show.genresText || '') : ''
                    ink: app.theme.colors.ink
                }
                Tag {
                    width: Math.min(implicitWidth, parent.width)
                    visible: !(root.show && root.show.kind === "movie") && !(root.show && root.show.manual) && !(root.show && root.show.genresText && root.show.genresText.length > 0)
                    text: root.show ? String(root.show.episodeCountText || '') : ''
                    ink: app.theme.colors.ink
                }
            }

            Text {
                textFormat: Text.PlainText
                Layout.fillWidth: true
                Layout.maximumWidth: root.detail ? root.detailInfoWidth : Math.min(root.width * 0.43, 545)
                Layout.topMargin: 14
                visible: text.length > 0
                text: {
                    if (!root.show) return ''
                    var ov = String(root.show.overview || '')
                    if (ov.length > 0) return ov
                    if (app.metaFetching && !root.show.metaAvailable) return (app.translations['Загружаем описание и постер…'] || 'Загружаем описание и постер…')
                    return ''
                }
                color: app.theme.colors.ink2
                font.family: T.family
                font.pixelSize: 16
                lineHeight: 1.28
                wrapMode: Text.Wrap
                maximumLineCount: root.detail ? 4 : 3
                elide: Text.ElideRight
            }

            ColumnLayout {
                visible: root.pr !== null
                Layout.fillWidth: true
                Layout.maximumWidth: root.detail ? root.detailInfoWidth : Math.min(456, root.width * 0.45)
                Layout.topMargin: 15
                spacing: 7

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 14
                    visible: !!root.pr && !!root.pr.remainingLabel

                    ProgressLine {
                        Layout.fillWidth: true
                        fraction: root.pr ? Number(root.pr.percentBar || 0) / 100.0 : 0
                        fillColor: root.pr && root.pr.barGreen ? app.theme.colors.green : app.theme.colors.accent
                    }
                    Text {
                        textFormat: Text.PlainText
                        text: root.pr ? root.cap(root.pr.remainingLabel || '') : ''
                        color: root.pr && root.pr.barGreen ? app.theme.colors.green : app.theme.colors.ink
                        font.family: T.family
                        font.pixelSize: 14
                        font.weight: Font.DemiBold
                    }
                }
                Text {
                    textFormat: Text.PlainText
                    Layout.fillWidth: true
                    visible: text.length > 0
                    text: root.pr ? String(root.pr.caption || '') : ''
                    color: app.theme.colors.muted
                    font.family: T.family
                    font.pixelSize: 13
                    elide: Text.ElideRight
                    maximumLineCount: 1
                }
            }

            Flow {
                Layout.fillWidth: true
                Layout.topMargin: 18
                spacing: 10

                UiButton {
                    width: Math.min(implicitWidth, parent.width)
                    visible: !(root.show && root.show.manual) && !(root.show && root.show.missing)
                    primary: true
                    glyph: 'play_arrow'
                    text: !app.features.resume && root.pr && root.pr.resumeKind === 'continue' ? (app.translations['Сначала'] || 'Сначала') : root.pr ? (root.pr.primaryLabel || 'Смотреть') : (root.show ? (root.show.primaryLabel || 'Смотреть') : (app.translations['Смотреть'] || 'Смотреть'))
                    enabled: !!(root.show && !root.show.missing && (root.pr ? root.pr.primaryPath : root.show.primaryPath))
                    onClicked: app.playShow(root.show.id)
                }
                UiButton {
                    width: Math.min(implicitWidth, parent.width)
                    visible: !!(root.pr && root.pr.showNext) && !(root.show && root.show.missing)
                    glyph: 'skip_next'
                    text: root.width >= 970 && root.pr && root.pr.nextLabel ? (app.translations['Следующая серия · '] || 'Следующая серия · ') + root.pr.nextLabel : (app.translations['Следующая серия'] || 'Следующая серия')
                    onClicked: app.playShowNext(root.show.id)
                }
                UiButton {
                    width: Math.min(implicitWidth, parent.width)
                    visible: !!(root.show && root.show.restartLabel && root.show.restartLabel.length > 0)
                             && !(root.show && root.show.missing)
                             && (root.detail || (root.show.kind === 'movie' && root.pr && root.pr.resumeKind === 'continue'))
                             && (app.features.resume || !root.pr || root.pr.resumeKind !== 'continue')
                    glyph: 'restart_alt'
                    text: root.show ? String(root.show.restartLabel || '') : ''
                    onClicked: app.playEpisode(root.pr.activePath, root.show.id, true)
                }
                UiButton {
                    objectName: 'open-episode-heatmap'
                    visible: root.detail && root.showRatingChartAction
                    width: Math.min(implicitWidth, parent.width)
                    glyph: 'bar_chart'
                    Accessible.name: app.translations['Оценки серий'] || 'Оценки серий'
                    ToolTip.visible: hovered || activeFocus
                    ToolTip.text: Accessible.name
                    onClicked: root.ratingChartRequested()
                }
                MarkButton {
                    width: Math.min(implicitWidth, parent.width)
                    visible: !root.detail && app.features.marks && !!root.show && root.show.kind === 'movie'
                             && !!root.pr && !root.pr.finished
                    title: (app.translations['Отметить просмотренным'] || 'Отметить просмотренным')
                    showKey: root.show ? String(root.show.id || '') : ''
                    done: false
                }
                UiButton {
                    width: Math.min(implicitWidth, parent.width)
                    visible: !root.detail
                    glyph: 'info'
                    text: (app.translations['Подробнее'] || 'Подробнее')
                    onClicked: app.openShow(root.show.id)
                }
            }
        }
    }
}
