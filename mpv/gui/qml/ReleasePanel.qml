import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

ColumnLayout {
    id: panel
    property bool detail: false
    property string showId: ''
    property int revision: 0
    property date now: new Date()
    readonly property string today: Qt.formatDate(now, 'yyyy-MM-dd')
    readonly property var info: {
        const refresh = revision
        return detail && showId ? app.releaseInfo(showId) : ({})
    }
    readonly property var events: {
        const rows = detail ? (info.rows || []) : app.calendarRows
        const seen = new Set()
        const result = []
        for (const r of rows) {
            if (!r.day || r.day < today || r.finished || r.aired || r.path) continue
            if (!detail && seen.has(r.showId)) continue
            result.push(r)
            seen.add(r.showId)
            if (result.length === 3) break
        }
        return result
    }
    spacing: 8

    Connections {
        target: app
        function onCalendarChanged() { if (panel.detail) panel.revision++ }
    }
    Timer {
        interval: 60000; running: true; repeat: true
        onTriggered: panel.now = new Date()
    }
    function tr(s) { return app.translations[s] || s }
    function when(day) {
        if (day === today) return tr('Сегодня')
        const d = new Date(day + 'T12:00:00')
        const locale = Qt.locale(app.languageId === 'en' ? 'en_US' : 'ru_RU')
        return locale.toString(d, d.getFullYear() === now.getFullYear() ? 'd MMMM' : 'd MMM yyyy')
    }
    function openCalendar(r) {
        panel.Window.window.openReleaseCalendar(r)
    }

    RowLayout {
        Layout.fillWidth: true
        Text {
            Layout.fillWidth: true
            elide: Text.ElideRight
            font.family: T.family; font.bold: true; font.pixelSize: panel.detail ? 18 : 24
            color: app.theme.colors.ink
            text: panel.detail ? panel.tr('Следующие серии') : panel.tr('Скоро выйдут')
        }
        UiButton {
            objectName: 'animeSetup'
            Loader {
                id: anime
                active: false
                sourceComponent: AnimeDialog { info: panel.info; showId: panel.showId }
            }
            visible: panel.detail && !!panel.info.anime
            text: panel.info.link?.media ? 'AniList #' + panel.info.link.media : 'AniList'
            onClicked: {
                anime.active = true
                anime.item.open()
            }
        }
        UiButton {
            objectName: 'releaseTracking'
            visible: panel.detail
            checked: !!panel.info.tracked
            glyph: checked ? 'check_box' : 'check_box_outline_blank'
            text: panel.tr('Отслеживать выход серий')
            Accessible.checkable: true
            Accessible.checked: checked
            onClicked: app.setReleaseTracking(panel.showId, !checked)
        }
        UiButton {
            objectName: 'openReleases'
            visible: !panel.detail || (!!panel.info.tracked && panel.events.length > 0)
            glyph: 'calendar_month'
            text: panel.tr('Календарь')
            onClicked: panel.openCalendar(panel.detail ? panel.events[0] : null)
        }
    }
    Text {
        Layout.fillWidth: true
        visible: panel.detail && (!panel.events.length || !!panel.info.animeError)
        font.family: T.family; font.pixelSize: 14
        color: app.theme.colors.ink2
        wrapMode: Text.Wrap
        text: panel.info.animeError ? panel.tr('Не удалось получить данные AniList') :
            panel.info.link?.media ? panel.tr('Дата пока неизвестна') : panel.info.ended ? panel.tr('Показ завершён') : !panel.info.matched
            ? panel.tr('Для расписания нужны данные TMDB') : panel.tr('Дата пока неизвестна')
    }
    RowLayout {
        Layout.fillWidth: true
        visible: panel.events.length > 0
        spacing: 12
        Repeater {
            model: panel.events
            Button {
                id: card
                required property var modelData
                required property int index
                objectName: 'releasePreview-' + index
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                Layout.maximumWidth: Math.max(220, (panel.width - 24) / 3)
                implicitHeight: panel.detail ? 72 : 112
                padding: 10
                focusPolicy: Qt.StrongFocus
                hoverEnabled: true
                readonly property string episode: modelData.seasonPremiere ? 'S' + modelData.season + ' · ' + (app.translations['Премьера сезона'] || 'Премьера сезона') : 'S' + modelData.season + ' E' + modelData.episode
                readonly property string dateText: panel.when(modelData.day) + (modelData.clock ? ' · ' + modelData.clock : '')
                Accessible.name: modelData.title + ', ' + episode + ', ' + dateText
                ToolTip.visible: hovered && !panel.detail && title.truncated
                ToolTip.text: modelData.title
                onClicked: {
                    if (!panel.detail) app.openShow(modelData.showId)
                    else if (panel.info.tracked) panel.openCalendar(modelData)
                }
                enabled: !panel.detail || !!panel.info.tracked
                background: Rectangle {
                    radius: T.radius
                    color: card.hovered && card.enabled ? app.theme.colors.hover : app.theme.colors.raised
                    border.width: card.visualFocus ? 2 : 0
                    border.color: app.theme.colors.accent
                }
                contentItem: RowLayout {
                    spacing: 12
                    Image {
                        visible: !panel.detail && !!source.toString()
                        Layout.preferredWidth: 60; Layout.preferredHeight: 90
                        source: panel.detail ? '' : card.modelData.poster
                        asynchronous: true; fillMode: Image.PreserveAspectCrop; clip: true
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 4
                        Text {
                            Layout.fillWidth: true
                            elide: Text.ElideRight
                            text: card.dateText
                            font.family: T.family; font.bold: true; font.pixelSize: 16
                            color: app.theme.colors.accent
                        }
                        Text {
                            id: title
                            visible: !panel.detail
                            Layout.fillWidth: true
                            elide: Text.ElideRight
                            text: card.modelData.title; textFormat: Text.PlainText
                            font.family: T.family; font.bold: true; font.pixelSize: 17
                            color: app.theme.colors.ink
                        }
                        Text {
                            text: card.episode
                            font.family: T.family; font.pixelSize: 14
                            color: app.theme.colors.ink2
                        }
                    }
                }
            }
        }
        Item { Layout.fillWidth: true; visible: panel.events.length < 3; Layout.preferredWidth: 3 - panel.events.length }
    }
}
