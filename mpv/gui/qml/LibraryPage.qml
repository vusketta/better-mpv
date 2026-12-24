import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

Column {
    signal foldersRequested()
    readonly property bool hasMissing: (app.page === 'library' || app.page === 'movie')
        && Number(app.counts.missing || 0) > 0
    id: libraryPage
    readonly property var trMap: app.translations
    function tr(source) { return trMap[source] || source }
    spacing: 15
    FilterBar { id: bar; visible: app.features.filters || app.features.collections || libraryPage.hasMissing; width: parent.width }
    RowLayout {
        id: addRow
        width: parent.width
        height: 42
        spacing: 10
        UiButton {
            objectName: 'manual-add'
            glyph: 'add'
            text: libraryPage.tr('Добавить без файла')
            onClicked: manualDialog.openFor('')
        }
    }
    ManualEntryDialog { id: manualDialog }
    GridView {
        width: parent.width
        height: Math.max(0, parent.height
            - (addRow.visible ? addRow.height + parent.spacing : 0)
            - (bar.visible ? bar.height + parent.spacing : 0))
        id: root
        readonly property bool hasShows: app.librarySize > 0
        readonly property int gap: 22
        readonly property int columns: Math.max(2, Math.floor((width + gap) / (184 + gap)))
        readonly property real cardWidth: (width - (columns - 1) * gap) / columns

        model: app.libraryRows
        cellWidth: Math.max(1, Math.floor(width / columns))
        cellHeight: Math.max(1, Math.ceil(cardWidth * 1.5) + 64 + gap)
        // Небольшой запас строк без незавершённых делегатов при быстрой смене страниц.
        cacheBuffer: 0
        displayMarginBeginning: Math.round(cellHeight * 0.6)
        displayMarginEnd: displayMarginBeginning
        reuseItems: true
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        bottomMargin: 20
        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded; width: 7 }

        Connections {
            target: app
            function onPageChanged() { root.positionViewAtBeginning() }
            function onFilterSelectionChanged() { root.positionViewAtBeginning() }
            function onSearchChanged() { root.positionViewAtBeginning() }
        }

        delegate: Item {
            required property int index
            required property var showCard
            property bool pooled: false
            width: root.cellWidth
            height: root.cellHeight
            GridView.onPooled: pooled = true
            GridView.onReused: pooled = false
            PosterCard {
                width: root.cardWidth
                x: (parent.index % root.columns) * (width + root.gap - root.cellWidth)
                show: parent.pooled ? ({}) : parent.showCard || ({})
            }
        }

        readonly property bool filtered: Object.keys(app.filters).length > 0
        EmptyState {
            visible: !app.loading && !root.hasShows && root.filtered
            width: root.width; y: 16
            iconName: 'filter_list'
            title: app.probing ? libraryPage.tr('Проверяю разрешение видео…') : libraryPage.tr('Нет совпадений')
            text: app.probing ? libraryPage.tr('Результаты появятся по мере проверки файлов.') : app.filters.collection ? libraryPage.tr('Добавляйте фильмы и сериалы через их карточки или измените фильтры.') : libraryPage.tr('Измените фильтры или поисковый запрос.')
            actions: [{label:libraryPage.tr('Сбросить фильтры'), glyph:'close', primary:true, action:'clear'}]
            onActionTriggered: app.setFilter('', '')
        }

        EmptyState {
            visible: !app.loading && !root.hasShows && !root.filtered && app.search.trim().length > 0
            width: root.width
            y: 16
            iconName: 'search'
            title: libraryPage.tr('Ничего не найдено')
            text: libraryPage.tr('По запросу «') + app.search.trim() + libraryPage.tr('» ничего не найдено.')
            actions: [
                { label: libraryPage.tr('Искать на The Pirate Bay'), glyph: 'open_in_new', primary: true, action: 'piratebay' }, { label: libraryPage.tr('Искать на RuTracker'), glyph: 'open_in_new', action: 'tracker' },
                { label: libraryPage.tr('Сбросить поиск'), glyph: 'close', action: 'clear' }
            ]
            onActionTriggered: function (action) {
                if (action === 'piratebay') app.openPirateBaySearch(app.search)
                else if (action === 'tracker') app.openTrackerSearch(app.search)
                else if (action === 'clear') app.clearSearch()
            }
        }

        EmptyState {
            visible: !app.loading && !root.hasShows && !root.filtered && app.search.trim().length === 0
            width: root.width
            y: 16
            iconName: app.page === 'anime' ? 'auto_awesome' : 'video_library'
            title: app.page === 'movie' ? libraryPage.tr('Нет фильмов') : app.page === 'anime' ? libraryPage.tr('Аниме пока не найдено') : (app.page === 'series' ? libraryPage.tr('Сериалов пока не найдено') : libraryPage.tr('Библиотека пуста'))
            text: libraryPage.tr('Укажите папки с видео. Если вы уже добавили файлы в выбранные папки, пересканируйте библиотеку.')
            actions: [
                { label: libraryPage.tr('Выбрать папки'), glyph: 'folder_open', primary: true, action: 'folders' },
                { label: libraryPage.tr('Пересканировать'), glyph: 'refresh', action: 'rescan' },
                { label: libraryPage.tr('Поиск на RuTracker'), glyph: 'open_in_new', action: 'tracker' }, { label: libraryPage.tr('The Pirate Bay'), glyph: 'open_in_new', action: 'piratebay' }
            ]
            onActionTriggered: function (action) {
                if (action === 'rescan') app.rescan()
                else if (action === 'folders') libraryPage.foldersRequested()
                else if (action === 'piratebay') app.openPirateBaySearch('')
                else if (action === 'tracker') app.openTrackerSearch('')
            }
        }
    }
}
