import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

Rectangle {
    id: root
    objectName: 'episode-heatmap'
    required property string showId
    required property var overview
    required property int spoilerRevision
    property int seasonOffset: 0
    property int episodeOffset: 0
    property var report: ({})
    property string requested: ''
    // Fixed logical cell dimensions on every window and DPI. One bounded
    // five-season page stays readable without stretching even a single season.
    readonly property int cellWidth: 58
    readonly property int cellHeight: 34
    readonly property int cellGap: 6
    readonly property int labelWidth: 39
    readonly property int panelInset: 12
    readonly property real matrixWidth: labelWidth + seasons.length * (cellWidth + cellGap)
    property bool showAverages: false
    readonly property var seasonAverages: report.seasonAverages || []
    readonly property bool averagesAvailable: seasonAverages.some(a => !!a.text)
    property bool expanded: true
    property bool modalChart: false
    signal closeRequested()
    signal metadataRequested()
    readonly property var labels: app.translations
    readonly property var seasons: report.seasons || []
    readonly property var rows: report.rows || []
    readonly property int seasonCount: report.seasonCount || 0
    readonly property int episodeCount: report.episodeCount || 0
    readonly property bool hasKnownCells: rows.some(row =>
        (row.cells || []).some(cell => cell.state !== 'unknown' && cell.state !== 'absent'))
    readonly property bool hasRatedCells: rows.some(row =>
        (row.cells || []).some(cell => cell.state === 'rated'))
    readonly property bool hasHiddenCells: rows.some(row =>
        (row.cells || []).some(cell => cell.state === 'hidden'))
    readonly property var bands: [
        {label: '9+', meaning: 'Отлично', tone: '#186b4d', ink: '#ffffff'},
        {label: '8–8.9', meaning: 'Хорошо', tone: '#46b874', ink: '#102d1c'},
        {label: '7–7.9', meaning: 'Неплохо', tone: '#eed05c', ink: '#342600'},
        {label: '6–6.9', meaning: 'Слабо', tone: '#ec9b4e', ink: '#3a1c04'},
        {label: '<6', meaning: 'Плохо', tone: '#ba4261', ink: '#ffffff'}
    ]
    color: app.theme.colors.panel
    border.color: app.theme.colors.line
    radius: T.radiusLg
    implicitWidth: labelWidth + 5 * (cellWidth + cellGap) + panelInset * 2
    implicitHeight: body.implicitHeight + panelInset * 2

    function tr(text) { return labels[text] || text }
    function refresh() {
        if (!showId || !visible) return
        report = app.selectedRatingHeatmap(seasonOffset, episodeOffset)
        seasonOffset = Number(report.seasonOffset || 0)
        episodeOffset = Number(report.episodeOffset || 0)
        const key = showId + '/' + seasons.join(',')
        if (expanded && seasons.length && key !== requested) {
            requested = key
            app.requestRatingHeatmap(seasonOffset)
        }
    }
    function reset() {
        seasonOffset = 0
        episodeOffset = 0
        requested = ''
        expanded = true
        showAverages = false
        Qt.callLater(refresh)
    }
    onShowIdChanged: reset()
    onOverviewChanged: Qt.callLater(refresh)
    onSpoilerRevisionChanged: Qt.callLater(refresh)
    onVisibleChanged: if (visible) refresh()
    Component.onCompleted: Qt.callLater(refresh)

    function cellText(cell) {
        switch (cell.state) {
        case 'rated': return cell.text
        case 'future': return '–'
        case 'unrated': return '?'
        case 'unknown': return '·'
        default: return ''
        }
    }
    function band(score) {
        return bands[score >= 9 ? 0 : score >= 8 ? 1 : score >= 7 ? 2 : score >= 6 ? 3 : 4]
    }
    function cellTone(cell) {
        return cell.state === 'rated' ? band(Number(cell.rating)).tone
            : cell.state === 'absent' ? T.transparent : app.theme.colors.raised
    }
    function cellInk(cell) {
        return cell.state === 'rated' ? band(Number(cell.rating)).ink : app.theme.colors.muted
    }
    function description(cell, season, episode) {
        let title = 'S' + season + ' · E' + episode + ' · '
        switch (cell.state) {
        case 'rated': return title + cell.text + '/10 · ' + cell.source +
                             (cell.votes > 0 ? ' · ' + cell.votes + ' ' + tr('голосов') : '')
        case 'future': return title + tr('Ещё не вышла') + ' · ' + cell.date
        case 'hidden': return title + tr('Оценка скрыта защитой от спойлеров')
        case 'unrated': return title + tr('Нет оценки')
        case 'absent': return title + tr('Нет такой серии')
        default: return title + tr('Нет данных')
        }
    }

    component Pager: UiButton {
        implicitWidth: 34; implicitHeight: 28; flatStyle: true
        ToolTip.visible: hovered || activeFocus
        ToolTip.text: Accessible.name
    }
    component Caption: Text {
        font.family: T.family; font.pixelSize: 13
        color: app.theme.colors.muted; textFormat: Text.PlainText
    }
    ColumnLayout {
        id: body
        anchors.fill: parent; anchors.margins: root.panelInset
        spacing: 5
        RowLayout {
            Layout.fillWidth: true
            Text {
                Layout.fillWidth: true
                text: root.tr('Оценки серий')
                color: app.theme.colors.ink
                font.family: T.family; font.pixelSize: 18; font.weight: Font.DemiBold
                wrapMode: Text.Wrap
            }
            Pager {
                objectName: root.modalChart ? 'close-heatmap' : 'toggle-heatmap'
                glyph: root.modalChart ? 'close' : root.expanded ? 'expand_less' : 'expand_more'
                Accessible.name: root.modalChart ? root.tr('Закрыть') : root.expanded ? root.tr('Свернуть график') : root.tr('Развернуть график')
                onClicked: {
                    if (root.modalChart) root.closeRequested()
                    else { root.expanded = !root.expanded; if (root.expanded) root.refresh() }
                }
            }
        }
        ColumnLayout {
            Layout.fillWidth: true
            visible: root.expanded
            spacing: 7
            Caption {
                Layout.fillWidth: true
                text: root.tr('Оценки зрителей · IMDb / TMDB')
                font.pixelSize: 12
                wrapMode: Text.Wrap
            }
            RowLayout {
                Layout.fillWidth: true
                visible: root.seasonCount > 5
                Pager {
                    objectName: 'heatmap-season-previous'
                    glyph: 'chevron_left'; enabled: root.seasonOffset > 0
                    Accessible.name: root.tr('Предыдущие сезоны')
                    onClicked: { root.seasonOffset -= 5; root.episodeOffset = 0; root.refresh() }
                }
                Caption {
                    Layout.fillWidth: true; horizontalAlignment: Text.AlignHCenter
                    text: (root.seasonOffset + 1) + '–' + Math.min(root.seasonOffset + 5, root.seasonCount) + ' / ' + root.seasonCount
                }
                Pager {
                    objectName: 'heatmap-season-next'
                    glyph: 'chevron_right'; enabled: root.seasonOffset + 5 < root.seasonCount
                    Accessible.name: root.tr('Следующие сезоны')
                    onClicked: { root.seasonOffset += 5; root.episodeOffset = 0; root.refresh() }
                }
            }
            Caption {
                objectName: 'heatmap-empty'
                visible: !root.hasKnownCells
                Layout.fillWidth: true
                text: !app.features.online ? root.tr('Онлайн-метаданные отключены. Включите их в настройках.')
                    : !root.seasons.length ? root.tr('Нет данных о сезонах. Уточните сериал в TMDB.')
                    : root.tr('Оценки серий ещё не загружены или отсутствуют в источнике.')
                wrapMode: Text.Wrap
            }
            UiButton {
                objectName: 'heatmap-empty-action'
                visible: !root.hasKnownCells
                Layout.fillWidth: true
                implicitHeight: 34
                glyph: !app.features.online ? 'settings' : !root.seasons.length ? 'search' : 'refresh'
                text: !app.features.online ? root.tr('Настройки')
                    : !root.seasons.length ? root.tr('Метаданные') : root.tr('Обновить оценки')
                onClicked: {
                    if (!app.features.online) {
                        if (root.modalChart) root.closeRequested()
                        app.navigate('settings')
                    } else if (!root.seasons.length) {
                        root.metadataRequested()
                    } else {
                        // Explicit retry through the same bounded/cache-aware
                        // backend as the automatic page request; never force.
                        app.requestRatingHeatmap(root.seasonOffset)
                        root.refresh()
                    }
                }
            }
            Caption {
                Layout.fillWidth: true
                visible: root.hasKnownCells && !root.hasRatedCells && !root.hasHiddenCells
                text: root.tr('На этой странице пока нет опубликованных оценок.')
                wrapMode: Text.Wrap
            }
            Flow {
                Layout.fillWidth: true
                visible: root.hasKnownCells
                spacing: 5
                Repeater {
                    model: root.bands
                    Rectangle {
                        required property var modelData
                        implicitWidth: legendText.implicitWidth + 12; implicitHeight: 20; radius: 4
                        color: modelData.tone
                        Accessible.role: Accessible.StaticText
                        Accessible.name: modelData.label + ' · ' + root.tr(modelData.meaning)
                        HoverHandler { id: legendHover }
                        ToolTip.visible: legendHover.hovered
                        ToolTip.text: Accessible.name
                        Caption { id: legendText; anchors.centerIn: parent; text: modelData.label; color: modelData.ink }
                    }
                }
            }
            UiButton {
                objectName: 'heatmap-average-toggle'
                visible: root.averagesAvailable && root.hasKnownCells
                implicitHeight: 28
                text: root.tr('Среднее по сезонам')
                glyph: root.showAverages ? 'check_box' : 'check_box_outline_blank'
                checked: root.showAverages
                flatStyle: true
                Accessible.checkable: true
                Accessible.checked: checked
                onClicked: root.showAverages = !root.showAverages
                ToolTip.visible: hovered || activeFocus
                ToolTip.text: root.tr('Среднее по имеющимся оценкам')
            }
            // The matrix never participates in row/column fill sizing. If a
            // container is narrower than its logical width, it scrolls rather
            // than squeezing the numeric cells.
            Flickable {
                id: matrixViewport
                objectName: 'heatmap-matrix-viewport'
                Layout.fillWidth: true
                Layout.preferredHeight: matrix.implicitHeight
                visible: root.hasKnownCells
                clip: true
                contentWidth: Math.max(width, root.matrixWidth)
                contentHeight: height
                flickableDirection: Flickable.HorizontalFlick
                boundsBehavior: Flickable.StopAtBounds
                interactive: contentWidth > width
                ScrollBar.horizontal: ScrollBar { policy: ScrollBar.AsNeeded }
                Column {
                    id: matrix
                    objectName: 'heatmap-matrix'
                    x: Math.max(0, (matrixViewport.contentWidth - width) / 2)
                    spacing: root.cellGap
                    Row {
                        spacing: root.cellGap
                        Item { width: root.labelWidth; height: 22 }
                        Repeater {
                            model: root.seasons
                            Caption {
                                required property int modelData
                                width: root.cellWidth; height: 22
                                horizontalAlignment: Text.AlignHCenter
                                verticalAlignment: Text.AlignVCenter
                                text: 'S' + modelData
                                font.weight: Font.DemiBold
                                color: app.theme.colors.ink2
                            }
                        }
                    }
                    Row {
                        visible: root.showAverages && root.averagesAvailable
                        spacing: root.cellGap
                        Caption {
                            width: root.labelWidth; height: 26
                            text: root.tr('Ср.')
                            verticalAlignment: Text.AlignVCenter
                            font.pixelSize: 12
                        }
                        Repeater {
                            model: root.seasons
                            Rectangle {
                                required property int index
                                required property int modelData
                                readonly property var average: root.seasonAverages[index] || ({})
                                objectName: 'heatmap-average-' + modelData
                                width: root.cellWidth; height: 26; radius: 5
                                color: average.text ? root.band(Number(average.rating)).tone : app.theme.colors.raised
                                Accessible.role: Accessible.StaticText
                                Accessible.name: 'S' + modelData + ' · ' + root.tr('Среднее по имеющимся оценкам') + ': ' + (average.text || '–')
                                activeFocusOnTab: !!average.text
                                Caption {
                                    anchors.centerIn: parent
                                    text: parent.average.text || '–'
                                    font.weight: Font.DemiBold
                                    color: parent.average.text ? root.band(Number(parent.average.rating)).ink : app.theme.colors.muted
                                }
                                HoverHandler { id: avgHover }
                                ToolTip.visible: avgHover.hovered || activeFocus
                                ToolTip.text: Accessible.name
                            }
                        }
                    }
                    Repeater {
                        model: root.rows
                        Row {
                            id: row
                            required property var modelData
                            spacing: root.cellGap
                            Caption {
                                text: 'E' + row.modelData.episode
                                width: root.labelWidth; height: root.cellHeight
                                horizontalAlignment: Text.AlignRight
                                verticalAlignment: Text.AlignVCenter
                                rightPadding: 5
                            }
                            Repeater {
                                model: row.modelData.cells || []
                                Rectangle {
                                    id: cell
                                    required property int index
                                    required property var modelData
                                    objectName: 'heatmap-cell-' + root.seasons[index] + '-' + row.modelData.episode
                                    width: root.cellWidth; height: root.cellHeight; radius: 5
                                    color: root.cellTone(modelData)
                                    border.color: activeFocus ? app.theme.colors.ink : T.transparent
                                    border.width: activeFocus ? 2 : 0
                                    activeFocusOnTab: modelData.state !== 'absent'
                                    Accessible.role: Accessible.StaticText
                                    Accessible.name: root.description(modelData, root.seasons[index], row.modelData.episode)
                                    onActiveFocusChanged: {
                                        if (!activeFocus || matrixViewport.contentWidth <= matrixViewport.width) return
                                        const x = mapToItem(matrix, 0, 0).x + matrix.x
                                        if (x < matrixViewport.contentX) matrixViewport.contentX = x
                                        else if (x + width > matrixViewport.contentX + matrixViewport.width)
                                            matrixViewport.contentX = x + width - matrixViewport.width
                                    }
                                    Text {
                                        anchors.centerIn: parent
                                        text: root.cellText(cell.modelData)
                                        font.family: T.family; font.pixelSize: 17; font.weight: Font.Bold
                                        color: root.cellInk(cell.modelData)
                                    }
                                    UiIcon {
                                        visible: cell.modelData.state === 'hidden'
                                        anchors.centerIn: parent; glyph: 'visibility_off'; size: 15
                                        color: app.theme.colors.muted
                                    }
                                    HoverHandler { id: hover }
                                    ToolTip.visible: cell.modelData.state !== 'absent' && (hover.hovered || cell.activeFocus)
                                    ToolTip.text: cell.Accessible.name
                                }
                            }
                        }
                    }
                }
            }
            RowLayout {
                visible: root.episodeCount > 8
                Layout.fillWidth: true
                Pager {
                    objectName: 'heatmap-episode-previous'
                    glyph: 'chevron_left'; enabled: root.episodeOffset > 0
                    Accessible.name: root.tr('Предыдущие серии')
                    onClicked: { root.episodeOffset -= 8; root.refresh() }
                }
                Caption {
                    Layout.fillWidth: true; horizontalAlignment: Text.AlignHCenter
                    text: 'E' + (root.episodeOffset + 1) + '–' + Math.min(root.episodeOffset + 8, root.episodeCount) + ' / ' + root.episodeCount
                }
                Pager {
                    objectName: 'heatmap-episode-next'
                    glyph: 'chevron_right'; enabled: root.episodeOffset + 8 < root.episodeCount
                    Accessible.name: root.tr('Следующие серии')
                    onClicked: { root.episodeOffset += 8; root.refresh() }
                }
            }
            Caption {
                Layout.fillWidth: true
                visible: root.hasKnownCells
                text: '? ' + root.tr('нет оценки') + '  ·  – ' + root.tr('не вышла') + '  ·  • ' + root.tr('нет данных')
                wrapMode: Text.Wrap
                font.pixelSize: 12
            }
        }
    }
}
