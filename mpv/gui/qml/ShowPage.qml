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
    property int season: -1
    property string syncedShowId: ''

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

    Component.onCompleted: syncSeason(true)
    onShowChanged: Qt.callLater(syncSeason, false)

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

    function episodeAt(index, seasonIndex, overview) {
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

        HeroBanner {
            visible: page.hasShow
            Layout.fillWidth: true
            detail: true
            show: page.show
        }

        RowLayout {
            visible: page.hasShow
            Layout.fillWidth: true
            WatchlistButton { showKey: page.show.id || '' }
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
                visible: page.hasShow && page.show.manual && !!page.show.manualUrl
                glyph: 'open_in_new'
                text: page.tr('Открыть ссылку')
                onClicked: app.openManualUrl(page.show.id)
            }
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
            UiButton {
                visible: !!page.show.linkedId && !!page.show.manualUrl
                glyph: 'open_in_new'
                text: page.tr('Открыть ссылку')
                onClicked: app.openManualUrl(page.show.linkedId)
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
        ep: page.episodeAt(index, page.seasonIndex, page.show)
        showId: page.show.id || ''
        currentPath: page.currentPath
        paused: !!page.playback.paused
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
