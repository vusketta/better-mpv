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
    readonly property int cellHeight: 25
    property bool expanded: true
    property bool modalChart: false
    signal closeRequested()
    readonly property var labels: app.translations
    readonly property var seasons: report.seasons || []
    readonly property var rows: report.rows || []
    readonly property int seasonCount: report.seasonCount || 0
    readonly property int episodeCount: report.episodeCount || 0
    readonly property var bands: [
        {label: '9+', meaning: 'Отлично', tone: '#176847'},
        {label: '8–8.9', meaning: 'Хорошо', tone: '#286b31'},
        {label: '7–7.9', meaning: 'Неплохо', tone: '#735c11'},
        {label: '6–6.9', meaning: 'Слабо', tone: '#9a4c18'},
        {label: '<6', meaning: 'Плохо', tone: '#9b3545'}
    ]
    color: app.theme.colors.panel
    border.color: app.theme.colors.line
    radius: T.radiusLg
    implicitHeight: body.implicitHeight + 28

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
    function cellTone(cell) {
        if (cell.state !== 'rated') return cell.state === 'absent' ? T.transparent : app.theme.colors.raised
        const score = Number(cell.rating)
        return bands[score >= 9 ? 0 : score >= 8 ? 1 : score >= 7 ? 2 : score >= 6 ? 3 : 4].tone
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
        implicitWidth: 34; implicitHeight: 32; flatStyle: true
        ToolTip.visible: hovered || activeFocus
        ToolTip.text: Accessible.name
    }
    component Caption: Text {
        font.family: T.family; font.pixelSize: 13
        color: app.theme.colors.muted; textFormat: Text.PlainText
    }
    ColumnLayout {
        id: body
        anchors.fill: parent; anchors.margins: 14
        spacing: 8
        RowLayout {
            Layout.fillWidth: true
            Text {
                Layout.fillWidth: true
                text: root.tr('Оценки серий')
                color: app.theme.colors.ink
                font.family: T.family; font.pixelSize: 19; font.weight: Font.DemiBold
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
            Layout.fillHeight: true
            visible: root.expanded
            spacing: 7
            Caption {
                Layout.fillWidth: true
                text: root.tr('Оценки зрителей · IMDb / TMDB')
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
                visible: !root.rows.length
                Layout.fillWidth: true
                text: root.tr('Оценки пока недоступны. Проверьте доступ к метаданным или подождите загрузку.')
                wrapMode: Text.Wrap
            }
            RowLayout {
                Layout.fillWidth: true
                visible: root.rows.length > 0
                spacing: 4
                Item { Layout.preferredWidth: 42 }
                Repeater {
                    model: root.seasons
                    Caption {
                        required property int modelData
                        Layout.fillWidth: true; Layout.preferredWidth: 1
                        horizontalAlignment: Text.AlignHCenter
                        text: 'S' + modelData
                        font.weight: Font.DemiBold
                    }
                }
            }
            Repeater {
                model: root.rows
                RowLayout {
                    id: row
                    Layout.fillHeight: true
                    required property var modelData
                    Layout.fillWidth: true; spacing: 4
                    Caption { text: 'E' + row.modelData.episode; Layout.preferredWidth: 42 }
                    Repeater {
                        model: row.modelData.cells || []
                        Rectangle {
                            id: cell
                            required property int index
                            required property var modelData
                            objectName: 'heatmap-cell-' + root.seasons[index] + '-' + row.modelData.episode
                            Layout.fillWidth: true; Layout.preferredWidth: 1; Layout.minimumWidth: 0
                            Layout.fillHeight: true
                            implicitHeight: root.cellHeight; radius: 5
                            color: root.cellTone(modelData)
                            border.color: activeFocus ? app.theme.colors.ink : app.theme.colors.line
                            border.width: activeFocus ? 2 : modelData.state === 'absent' ? 0 : 1
                            activeFocusOnTab: modelData.state !== 'absent'
                            Accessible.role: Accessible.StaticText
                            Accessible.name: root.description(modelData, root.seasons[index], row.modelData.episode)
                            Text {
                                anchors.centerIn: parent
                                text: root.cellText(cell.modelData)
                                font.family: T.family; font.pixelSize: 12; font.weight: Font.DemiBold
                                color: cell.modelData.state === 'rated' ? '#ffffff' : app.theme.colors.muted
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
            Flow {
                Layout.fillWidth: true
                visible: root.rows.length > 0
                spacing: 6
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
                        Caption { id: legendText; anchors.centerIn: parent; text: modelData.label; color: '#ffffff' }
                    }
                }
            }
            Caption {
                Layout.fillWidth: true
                visible: root.rows.length > 0
                text: '? ' + root.tr('нет оценки') + '  ·  – ' + root.tr('не вышла') + '  ·  • ' + root.tr('нет данных')
                wrapMode: Text.Wrap
                font.pixelSize: 12
            }
        }
    }
}
