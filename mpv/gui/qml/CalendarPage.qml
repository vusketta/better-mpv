import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

ColumnLayout {
    id: root
    required property var stateStore
    property int scope: stateStore.scope || 0
    readonly property var related: app.discovery.data
    readonly property bool showOwn: scope !== 2
    readonly property bool showRelated: scope !== 1 && kind !== 'series'
    readonly property var ownStatus: {
        const response = app.calendarStatus || {}
        const series = kind === 'anime' ? {} : (response.series || {})
        const anime = kind === 'series' ? {} : (response.anime || {})
        return {tracked: (series.tracked || 0) + (anime.tracked || 0),
                undated: (series.undated || 0) + (anime.undated || 0),
                loading: !!(series.loading || anime.loading),
                errors: (series.errors || 0) + (anime.errors || 0)}
    }
    readonly property bool refreshing: (showOwn && ownStatus.loading) || (showRelated && !!related.loading)
    property bool monthly: !!stateStore.monthly
    property date selected: stateStore.selected || day(0)
    onSelectedChanged: stateStore.selected = selected
    onScopeChanged: { stateStore.scope = scope; resetPosition() }
    onMonthlyChanged: stateStore.monthly = monthly
    property int offset: stateStore.offset
    property bool listing: stateStore.list
    property string kind: stateStore.kind
    property date now: new Date()
    readonly property var locale: Qt.locale(app.languageId === 'en' ? 'en_US' : 'ru_RU')
    readonly property int monday: offset * 7 - (now.getDay() + 6) % 7
    readonly property string today: iso(now)
    readonly property var releases: {
        const own = scope === 2 ? [] : app.calendarRows
        const additional = scope === 1 ? [] : (related.rows || [])
        return own.concat(additional).filter(r => !kind || r.kind === kind).sort((a,b) =>
            (a.day || 'z').localeCompare(b.day || 'z') ||
            (a.clock || '99').localeCompare(b.clock || '99') ||
            a.title.localeCompare(b.title) || a.showId.localeCompare(b.showId) ||
            (a.ref || 0) - (b.ref || 0) || a.season - b.season || a.episode - b.episode)
    }
    readonly property var totals: {
        const counts = {}
        for (const r of releases) if (r.day) counts[r.day] = (counts[r.day] || 0) + 1
        return counts
    }
    readonly property var shown: releases.filter(r => monthly ? r.day === iso(selected) : listing ? (!r.day || r.day >= iso(day(-7)))
        : r.day >= iso(day(monday)) && r.day <= iso(day(monday + 6)))
    spacing: 12

    function t(s) { return app.translations[s] || s }
    function day(n) { return new Date(now.getFullYear(), now.getMonth(), now.getDate() + n, 12) }
    function iso(d) { return Qt.formatDate(d, 'yyyy-MM-dd') }
    function heading(s) {
        if (!s) return t('Дата пока неизвестна')
        return (s === today ? t('Сегодня') + '  ·  ' : '') +
            locale.toString(new Date(s + 'T12:00:00'), 'dddd, d MMMM yyyy')
    }
    function jump(s) {
        let i = shown.findIndex(r => !r.day || r.day >= s)
        if (i >= 0) feed.positionViewAtIndex(i, ListView.Beginning)
        else feed.positionViewAtEnd()
    }
    function status(r) {
        if (r.needsMetadata) return t('Нет данных расписания')
        if (r.seasonPremiere) return t('Подтверждена дата сезона')
        if (r.related) return t(r.premiere ? 'Премьера' : 'Связанный релиз')
        if (!r.day) return t('Ждём продолжения')
        if (r.finished) return t('Просмотрено')
        if (r.path) return t(r.started ? 'Начата' : 'В библиотеке')
        if (r.aired && r.day <= today) return t('Вышла · нет файла')
        if (r.day < today) return t('Выход не подтверждён')
        return t(r.day === today ? 'Сегодня' : 'Ожидается')
    }
    onOffsetChanged: {
        stateStore.offset = offset
        resetPosition()
    }
    onKindChanged: {
        stateStore.kind = kind
        resetPosition()
    }
    onListingChanged: {
        stateStore.list = listing
        resetPosition()
    }
    function resetPosition() {
        Qt.callLater(function() {
            if (feed && !monthly && (listing || !offset)) jump(today)
            else if (feed) feed.positionViewAtBeginning()
        })
    }
    property var previewTarget: null
    function fromPreview(r) {
        return !!previewTarget && r.showId === previewTarget.showId
                && r.season === previewTarget.season && r.episode === previewTarget.episode
    }
    Component.onCompleted: {
        const target = stateStore.target
        previewTarget = target
        stateStore.target = null
        app.discovery.setActive(true)
        app.refreshCalendarIfNeeded()
        resetPosition()
        if (target) Qt.callLater(function() {
            if (!feed) return
            const i = shown.findIndex(r => root.fromPreview(r))
            if (i >= 0) {
                feed.currentIndex = i
                feed.positionViewAtIndex(i, ListView.Beginning)
            }
        })
    }
    Component.onDestruction: if (typeof app !== 'undefined' && app) app.discovery.setActive(false)
    Timer {
        interval: 60000; repeat: true; running: true
        onTriggered: {
            if (root.iso(new Date()) !== root.today) root.now = new Date()
            app.refreshCalendarIfNeeded()
            app.discovery.refresh(false)
        }
    }

    RowLayout {
        Layout.fillWidth: true
        spacing: 4
        Repeater {
            model: ['Календарь', 'Только мои', 'Связанные']
            UiButton {
                required property int index
                required property string modelData
                objectName: 'releaseScope-' + index
                text: root.t(modelData)
                checked: root.scope === index
                onClicked: root.scope = index
            }
        }
        Item { Layout.fillWidth: true }
        Repeater {
            model: ['', 'series', 'anime']
            UiButton {
                required property string modelData
                objectName: 'releaseFilter-' + modelData
                text: root.t(modelData === 'series' ? 'Сериалы' : modelData === 'anime' ? 'Аниме' : 'Все')
                checked: root.kind === modelData
                onClicked: root.kind = modelData
            }
        }
        Item { Layout.fillWidth: true }
        UiButton {
            objectName: 'refresh-calendar'
            glyph: 'refresh'; spinning: root.refreshing
            Accessible.name: root.t('Обновить расписание')
            ToolTip.visible: hovered
            ToolTip.text: Accessible.name
            enabled: app.features.online && !spinning
            onClicked: {
                if (root.showOwn) app.refreshCalendar()
                if (root.showRelated) app.discovery.refresh(true)
            }
        }
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: 4
        UiButton {
            text: root.t('Неделя'); checked: !root.monthly && !root.listing
            onClicked: { root.monthly = false; root.listing = false; root.resetPosition() }
        }
        UiButton {
            objectName: 'releaseMonth'
            text: root.t('Месяц'); checked: root.monthly
            onClicked: { root.monthly = true; root.resetPosition() }
        }
        UiButton {
            text: root.t('Список'); checked: !root.monthly && root.listing
            onClicked: { root.monthly = false; root.listing = true; root.resetPosition() }
        }
        Item { Layout.fillWidth: true; visible: root.monthly }
        UiButton {
            visible: !root.monthly && !root.listing; text: '‹'; Accessible.name: root.t('Предыдущая неделя')
            onClicked: root.offset--
        }
        Text {
            Layout.fillWidth: true
            visible: !root.monthly
            text: root.listing ? root.t('За последние 7 дней и далее') :
                root.locale.toString(root.day(root.monday), 'd MMM') + ' — ' +
                root.locale.toString(root.day(root.monday + 6), 'd MMM yyyy')
            font.family: T.family; font.pixelSize: 18; font.bold: true
            color: app.theme.colors.ink
            horizontalAlignment: Text.AlignHCenter
        }
        UiButton {
            visible: !root.monthly && !root.listing; text: '›'; Accessible.name: root.t('Следующая неделя')
            onClicked: root.offset++
        }
        UiButton {
            visible: !root.monthly
            text: root.t('Сегодня')
            onClicked: { root.offset = 0; root.jump(root.today) }
        }
    }
    ReleaseMonth {
        Layout.fillWidth: true
        visible: root.monthly
        counts: root.totals; selected: root.selected; today: root.now
        onPick: function(d) { root.selected = d; feed.positionViewAtBeginning() }
    }
    RowLayout {
        Layout.fillWidth: true
        visible: !root.listing && !root.monthly
        Repeater {
            model: 7
            UiButton {
                required property int index
                readonly property date d: root.day(root.monday + index)
                readonly property int total: root.shown.filter(r => r.day === root.iso(d)).length
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                enabled: total > 0 || root.iso(d) === root.today
                primary: root.iso(d) === root.today
                text: root.locale.toString(d, 'ddd d') + (total ? ' · ' + total : '')
                onClicked: root.jump(root.iso(d))
            }
        }
    }
    Text {
        Layout.fillWidth: true
        visible: text.length > 0
        wrapMode: Text.Wrap
        objectName: 'calendar-fetch-status'
        text: {
            const lines = []
            if (!app.features.online) lines.push(root.t('Без сети · сохранённое расписание'))
            else if (root.refreshing) lines.push(root.t('Обновление данных…'))
            if (root.showOwn && root.ownStatus.errors)
                lines.push(root.t('Не удалось обновить часть личных расписаний. Сохранённые даты показаны.'))
            if (root.showOwn && root.ownStatus.tracked) {
                lines.push(root.t('Отслеживается: %1 · Без подтверждённой даты: %2')
                           .arg(root.ownStatus.tracked).arg(root.ownStatus.undated))
            }
            if (root.showRelated && ((root.related.errors || []).length || root.releases.some(r => r.related && r.stale)))
                lines.push(root.t('Часть расписания не удалось обновить'))
            if (root.showRelated && root.related.unbound)
                lines.push(root.t('Для поиска связанного аниме привяжите его к AniList.'))
            if (root.showRelated && root.related.remaining)
                lines.push(root.t('Не все связи проверены. Обновите календарь позже.'))
            return lines.join('  ·  ')
        }
        font.family: T.family; font.pixelSize: 14; color: app.theme.colors.ink2
    }
    ListView {
        id: feed
        objectName: 'releaseFeed'
        Layout.fillWidth: true; Layout.fillHeight: true
        clip: true
        spacing: 6
        model: root.shown
        ScrollBar.vertical: ScrollBar {}
        Text {
            anchors.centerIn: parent
            width: parent.width - 40
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
            visible: !feed.count && !root.refreshing
            text: root.monthly ? root.t('На выбранный день нет релизов') : root.releases.length ? root.t('На этой неделе нет релизов. Откройте список для просмотра других дат.') :
                root.showOwn && root.ownStatus.tracked && root.ownStatus.undated === root.ownStatus.tracked ? root.t('У отслеживаемых тайтлов пока нет подтверждённых дат выхода.') :
                root.scope === 2 ? root.t('Нет подтверждённых связанных релизов.') :
                root.t('Отметьте интересующие тайтлы, добавьте их в отложенное или начните просмотр.')
            font.family: T.family; font.pixelSize: 17; color: app.theme.colors.ink2
        }
        delegate: Column {
            id: row
            required property var modelData
            required property int index
            readonly property var r: modelData
            readonly property bool highlighted: root.fromPreview(r)
            width: feed.width - 14
            Text {
                visible: !row.index || root.shown[row.index - 1]?.day !== row.r.day
                height: 44
                verticalAlignment: Text.AlignVCenter
                text: root.heading(row.r.day)
                font.family: T.family; font.pixelSize: 17; font.bold: true
                color: row.r.day === root.today ? app.theme.colors.accent : app.theme.colors.ink
            }
            Rectangle {
                width: parent.width; height: 98; radius: T.radius
                color: app.theme.colors.raised
                border.width: row.highlighted ? 2 : 0
                border.color: app.theme.colors.accent
                RowLayout {
                    anchors.fill: parent; anchors.margins: 10; spacing: 14
                    Image {
                        Layout.preferredWidth: 52; Layout.preferredHeight: 78
                        source: row.r.poster; asynchronous: true; fillMode: Image.PreserveAspectCrop; clip: true
                        UiIcon { anchors.centerIn: parent; visible: parent.status !== Image.Ready; glyph: 'tv' }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        Text {
                            Layout.fillWidth: true; Layout.minimumWidth: 0
                            objectName: 'calendar-title'
                            wrapMode: Text.Wrap
                            maximumLineCount: releaseReason.visible ? 1 : 2
                            text: row.r.title; textFormat: Text.PlainText
                            elide: Text.ElideRight; font.family: T.family; font.pixelSize: 18; font.bold: true
                            color: app.theme.colors.ink
                            HoverHandler { id: titleHover }
                            ToolTip.visible: titleHover.hovered && truncated
                            ToolTip.text: text
                        }
                        Text {
                            Layout.fillWidth: true
                            elide: Text.ElideRight
                            text: (row.highlighted && row.r.day ? row.r.day.split('-').reverse().join('.') + '  ·  ' : '') +
                                (row.r.clock ? row.r.clock + '  ·  AniList  ·  ' : (row.r.related ? 'AniList  ·  ' : '')) +
                                (row.r.day ? (row.r.related ? root.t('Серия') + ' ' + row.r.episode :
                                 row.r.seasonPremiere ? 'S' + row.r.season + ' · ' + root.t('Премьера сезона') : 'S' + row.r.season + ' E' + row.r.episode) + '   ·   ' : '') + root.status(row.r)
                            font.family: T.family; font.pixelSize: 15
                            color: row.r.path && !row.r.finished ? app.theme.colors.accent : app.theme.colors.ink2
                        }
                        Text {
                            id: releaseReason
                            visible: !!row.r.related || (!!row.r.day && !row.r.seasonPremiere && (row.r.localSeason !== row.r.season ||
                                                     row.r.localEpisode !== row.r.episode))
                            Layout.fillWidth: true
                            elide: Text.ElideRight
                            text: row.r.related ? root.t(row.r.relation) + ' · ' + row.r.seedTitle :
                                visible ? root.t('Локальная нумерация') + ' · S' + row.r.localSeason +
                                            ' E' + row.r.localEpisode : ''
                            textFormat: Text.PlainText
                            HoverHandler { id: reasonHover }
                            ToolTip.visible: reasonHover.hovered && row.r.related && truncated
                            ToolTip.text: text
                            font.family: T.family; font.pixelSize: 13
                            color: app.theme.colors.ink2
                        }
                    }
                    UiButton {
                        objectName: 'follow-related-' + (row.r.ref || 0)
                        visible: !!row.r.related
                        primary: true
                        text: root.t('Отслеживать')
                        onClicked: app.discovery.plan('anime', row.r.ref)
                    }
                    IconButton {
                        objectName: 'hide-related-' + (row.r.ref || 0)
                        visible: !!row.r.related
                        glyph: 'close'
                        hint: root.t('Скрыть связанный релиз')
                        onClicked: app.discovery.hide(row.r.ref)
                    }
                    UiButton { visible: !row.r.related; text: root.t('Подробнее'); onClicked: app.openShow(row.r.showId) }
                    UiButton {
                        visible: !!row.r.path
                        primary: !row.r.finished
                        text: root.t(row.r.finished ? 'Пересмотреть' : row.r.started ? 'Продолжить' : 'Смотреть')
                        onClicked: app.playEpisode(row.r.path, row.r.showId, row.r.finished)
                    }
                }
            }
        }
    }
}
