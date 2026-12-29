import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import 'theme.js' as T

ListView {
    id: page
    readonly property var trMap: app.translations
    function tr(source) { return trMap[source] || source }

    readonly property var show: app.selectedOverview
    readonly property bool hasShow: !!show.id
    readonly property var seasons: show && show.seasons ? show.seasons : []
    readonly property bool movie: show.kind === "movie"
    readonly property bool chartAvailable: hasShow && !movie && !show.manual
    readonly property bool chartInline: chartAvailable && width >= 1180
    property int season: -1
    property string syncedShowId: ''
    property string expandedCalendarId: ''
    property var watchCounts: ({ total: 0, episodes: {} })

    function refreshWatchCounts() {
        watchCounts = show.id ? app.completedWatches(show.id) : ({ total: 0, episodes: {} })
    }
    Connections {
        target: app
        function onActivityChanged() { page.refreshWatchCounts() }
    }

    readonly property int seasonIndex: {
        for (let i = 0; i < seasons.length; i++) {
            if (Number(seasons[i].season) === Number(season)) return i
        }
        return 0
    }
    readonly property var currentSeason: seasons.length > 0 ? seasons[seasonIndex] : ({})
    readonly property var playback: app.playerIndicator
    readonly property string currentPath: playback.current ? String(playback.current.path || '') : ''

    function syncSeason(force) {
        if (!show.id) {
            syncedShowId = ''
            season = -1
            return
        }
        if (!force && syncedShowId === show.id && seasons.length && Number(currentSeason.season) === season)
            return
        syncedShowId = show.id
        if (!seasons.length) {
            season = -1
            return
        }
        let target = null
        if (show.progress && show.progress.activeSeason !== undefined)
            target = Number(show.progress.activeSeason)
        if (playback.current && playback.current.showId === show.id)
            target = Number(playback.current.season)
        let chosen = seasons[0].season
        if (target !== null) {
            for (let i = 0; i < seasons.length; i++) {
                if (Number(seasons[i].season) === target) {
                    chosen = seasons[i].season
                    break
                }
            }
        }
        season = chosen
    }

    Component.onCompleted: {
        syncSeason(true)
        refreshWatchCounts()
    }
    onShowChanged: {
        Qt.callLater(syncSeason, false)
        refreshWatchCounts()
    }

    clip: true
    reuseItems: true
    boundsBehavior: Flickable.StopAtBounds
    bottomMargin: 42
    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded; width: 7 }
    spacing: 8
    model: (movie || (show && show.manual)) ? 0 : (currentSeason.rowCount || 0)
    // Небольшой запас строк без незавершённых делегатов при быстрой смене страниц.
    cacheBuffer: 0
    displayMarginBeginning: 80
    displayMarginEnd: displayMarginBeginning

    function episodeAt(index, seasonIndex, overview, spoilerRevision) {
        return app.selectedEpisode(seasonIndex, index)
    }

    header: ColumnLayout {
        width: page.width
        // ListView привязывает первую строку к экрану, когда шапка меняет высоту.
        // Сохраняем верхнюю границу, если пользователь ещё не прокрутил список.
        property real previousHeight: 0
        onHeightChanged: {
            if (!page.moving && (page.atYBeginning || page.contentY <= -previousHeight + 1))
                Qt.callLater(page.positionViewAtBeginning)
            previousHeight = height
        }
        spacing: 10
        EmptyState {
            visible: !page.hasShow
            Layout.fillWidth: true
            Layout.topMargin: 16
            iconName: 'error_outline'
            title: page.tr('Сериал не найден')
            text: page.tr('Возможно, библиотека изменилась. Вернитесь к списку.')
            actions: [{ label: page.tr('Назад'), glyph: 'arrow_back', primary: true, action: 'back' }]
            onActionTriggered: function (action) { if (action === 'back') app.goBack() }
        }

        GridLayout {
            visible: page.hasShow
            Layout.fillWidth: true
            columns: page.chartInline ? 2 : 1
            columnSpacing: 12; rowSpacing: 12
            HeroBanner {
                objectName: 'detail-banner'
                Layout.fillHeight: page.chartInline
                Layout.fillWidth: true
                Layout.preferredWidth: parent.columns === 2 ? page.width * 0.57 : page.width
                Layout.alignment: Qt.AlignTop
                detail: true
                show: page.show
                showRatingChartAction: page.chartAvailable && !page.chartInline
                onRatingChartRequested: heatmapPopup.open()
            }
            EpisodeHeatmap {
                id: heatmap
                visible: page.chartInline
                Layout.fillHeight: expanded && rows.length > 0
                // Keep short seasons compact even alongside a long synopsis.
                Layout.maximumHeight: implicitHeight + rows.length * (44 - cellHeight)
                Layout.fillWidth: true
                Layout.preferredWidth: parent.columns === 2 ? page.width * 0.43 : page.width
                Layout.alignment: Qt.AlignTop
                showId: page.show.id || ''
                overview: page.show
                spoilerRevision: app.spoilerRevision
            }
        }

        Popup {
            id: heatmapPopup
            objectName: 'episode-heatmap-popup'
            parent: Overlay.overlay
            anchors.centerIn: parent
            width: Math.min(640, parent.width - 44)
            height: Math.min(parent.height - 44, compactHeatmap.implicitHeight + 16)
            padding: 8
            modal: true
            focus: true
            background: Rectangle { radius: T.radiusLg; color: app.theme.colors.panel; border.color: app.theme.colors.line }
            contentItem: Flickable {
                contentWidth: width
                contentHeight: compactHeatmap.implicitHeight
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                ScrollBar.vertical: ScrollBar {}
                EpisodeHeatmap {
                    id: compactHeatmap
                    width: parent.width; height: implicitHeight
                    visible: heatmapPopup.opened
                    modalChart: true
                    onCloseRequested: heatmapPopup.close()
                    showId: page.show.id || ''
                    overview: page.show
                    spoilerRevision: app.spoilerRevision
                }
            }
        }

        Tag {
            objectName: 'completed-watch-total'
            visible: page.hasShow && !page.show.manual && Number(page.watchCounts.total) > 0
            text: (page.movie ? page.tr('Досмотрено до конца: ') : page.tr('Завершённых сеансов: ')) +
                  String(page.watchCounts.total || 0)
            glyph: 'check_circle'
            ink: app.theme.colors.green
            Accessible.name: text
            HoverHandler { id: watchCountHover }
            ToolTip.visible: visible && watchCountHover.hovered
            ToolTip.text: page.tr('Только сеансы с подтверждением конца файла mpv. Продолжение просмотра тоже считается.')
        }

        RowLayout {
            visible: page.hasShow
            Layout.fillWidth: true
            WatchlistButton { showKey: page.show.id || '' }
            Loader {
                active: !!page.show.id && !!page.Window.window && !!page.Window.window.bookmarks[page.show.id]
                visible: active
                sourceComponent: BacklogPriority { showKey: page.show.id || '' }
            }
            UiButton {
                visible: app.features.collections
                text: page.tr('Коллекции'); glyph: 'collections_bookmark'
                onClicked: groups.open()
            }
            ExternalSearch { visible: page.hasShow; compact: page.width < 1000; showId: page.show.id || '' }
            Collections { id: groups; showKey: page.show.id || '' }
            UiButton {
                visible: page.hasShow && !(page.show && page.show.manual)
                glyph: 'edit'
                text: page.tr('Метаданные')
                onClicked: meta.openFor()
            }
            MetadataDialog { id: meta; showKey: page.show.id || '' }
            UiButton {
                visible: page.hasShow && page.show.manual
                glyph: 'edit'
                text: page.tr('Изменить')
                onClicked: manualDialog.openFor(page.show.id)
            }
            ManualEntryDialog { id: manualDialog }
            Item { Layout.fillWidth: true }
            MarkButton {
                visible: app.features.marks && !(page.show && page.show.manual)
                readonly property bool availableOnly: !page.movie && !!page.show.linkedId
                title: page.movie ? page.tr('Прогресс') : availableOnly ? page.tr('Доступные серии') : page.tr('Весь сериал')
                showKey: page.show.id || ''
                done: availableOnly ? !!page.show.availableWatched : !!page.show.completed
            }
            MarkButton {
                visible: app.features.marks && !page.movie && !(page.show && page.show.manual)
                title: page.currentSeason.label || page.tr('Сезон'); showKey: page.show.id || ''
                season: page.season
                done: page.currentSeason.watchedCount === page.currentSeason.episodeCount
            }
            UiButton {
                visible: page.hasShow && page.show.manual && app.features.marks
                glyph: page.show.manualWatched ? 'check_circle' : 'radio_button_unchecked'
                text: page.show.manualWatched ? page.tr('Просмотрено') : page.tr('Отметить просмотренным')
                ink: page.show.manualWatched ? app.theme.colors.green : app.theme.colors.ink2
                onClicked: app.markProgress(page.show.id, '', -1, !page.show.manualWatched)
            }
            UiButton {
                objectName: 'remove-movie'
                visible: page.hasShow && page.show.kind === 'movie' && !!page.show.missing && !page.show.offline
                glyph: 'delete_outline'
                text: app.translations['Убрать из библиотеки'] || 'Убрать из библиотеки'
                ink: app.theme.colors.danger
                onClicked: removal.ask([{ id: page.show.id, title: page.show.displayTitle || page.show.title || '' }])
            }
            RemoveMovies { id: removal }
        }

        RowLayout {
            Layout.fillWidth: true
            visible: page.hasShow
            CardLinks { show: page.show }
            UiButton {
                objectName: 'edit-download-url'
                glyph: 'edit'
                text: page.tr('Ссылка для скачивания')
                onClicked: downloadDialog.openFor(page.show.id)
            }
            DownloadLinkDialog { id: downloadDialog }
            UiButton {
                objectName: 'show-my-rating'
                glyph: 'star'
                text: page.tr('Моя оценка') + (app.myRatings[page.show.id] ? ': ' + app.myRatings[page.show.id] + '/10' : '')
                onClicked: showRating.ask(page.show.id, page.show.displayTitle)
            }
            RatingDialog { id: showRating }
            UiButton {
                objectName: 'toggle-release-details'
                visible: !page.movie && !releaseDetails.hasPreview
                glyph: 'calendar_month'
                text: page.tr('Календарь')
                checked: page.expandedCalendarId === page.show.id
                Accessible.checkable: true
                Accessible.checked: checked
                onClicked: page.expandedCalendarId = checked ? '' : page.show.id
            }
            Item { Layout.fillWidth: true }
        }
        RowLayout {
            Layout.fillWidth: true
            visible: page.hasShow && (!!page.show.manual || !!page.show.linkedId)
            UiButton {
                objectName: "manual-link"
                enabled: !app.scanActive
                readonly property bool detach: !!page.show.linkedId || !!page.show.pendingLink
                text: detach ? page.tr('Отменить связывание') : page.tr('Связать с файлом')
                onClicked: {
                    if (detach) app.unlinkManual(page.show.linkedId || page.show.id)
                    else picker.choose(page.show.id)
                }
            }
            Text {
                Layout.fillWidth: true
                color: app.theme.colors.ink2
                font.family: T.family
                textFormat: Text.PlainText
                elide: Text.ElideRight
                text: page.show.pendingLink ? page.tr('Связанный файл недоступен')
                    : page.show.linkedId ? page.tr('Ручная запись')
                      + (page.show.manualWatched ? ' · ' + page.tr('Просмотрено') : '')
                      + ' · ' + page.show.manualTitle : ''
            }
            ManualLinkDialog { id: picker }
        }

        ReleasePanel {
            id: releaseDetails
            // Keep the first season and episode within reach when there are no dates.
            // Anime binding and dated previews remain directly available.
            readonly property bool hasPreview: !!info.anime || events.length > 0
            Layout.fillWidth: true
            visible: page.hasShow && !page.movie && (hasPreview || page.expandedCalendarId === page.show.id)
            detail: true
            showId: page.show.id || ''
        }

        Flow {
            visible: page.hasShow && !page.movie && !(page.show && page.show.manual) && page.seasons.length > 0
            Layout.fillWidth: true
            Layout.topMargin: 12
            Layout.bottomMargin: 2
            spacing: 10

            Repeater {
                model: page.seasons.length
                UiButton {
                    required property int index
                    readonly property var modelData: page.seasons[index] || ({})
                    text: (modelData.label || '') + '  ' + (modelData.progressText || '')
                    checked: Number(page.season) === Number(modelData.season)
                    onClicked: {
                        page.season = modelData.season
                        app.requestSeasonRatings(Number(modelData.season))
                    }
                }
            }
        }
        Item { Layout.preferredHeight: 0 }
    }

    delegate: EpisodeRow {
        required property int index
        width: page.width
        ep: page.episodeAt(index, page.seasonIndex, page.show, app.spoilerRevision)
        showId: page.show.id || ''
        currentPath: page.currentPath
        paused: !!page.playback.paused
        completedWatchCount: Number(page.watchCounts.episodes[ep.path] || 0)
    }

    footer: Text {
        visible: page.hasShow && !page.movie && !(page.show && page.show.manual) && page.count === 0
        width: page.width
        height: visible ? 64 : 0
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        text: page.tr('В этом сезоне нет серий.')
        color: app.theme.colors.muted
        font.family: T.family
        font.pixelSize: 15
    }
}
