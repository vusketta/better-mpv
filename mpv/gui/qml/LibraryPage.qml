import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

Column {
    signal foldersRequested()
    readonly property bool hasMissing: (app.page === 'library' || app.page === 'movie')
        && Number(app.counts.missing || 0) > 0
    id: libraryPage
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
            text: 'Добавить без файла'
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
            title: app.probing ? 'Проверяю разрешение видео…' : 'Нет совпадений'
            text: app.probing ? 'Результаты появятся по мере проверки файлов.' : app.filters.collection ? 'Добавляйте фильмы и сериалы через их карточки или измените фильтры.' : 'Измените фильтры или поисковый запрос.'
            actions: [{label:'Сбросить фильтры', glyph:'close', primary:true, action:'clear'}]
            onActionTriggered: app.setFilter('', '')
        }

        EmptyState {
            visible: !app.loading && !root.hasShows && !root.filtered && app.search.trim().length > 0
            width: root.width
            y: 16
            iconName: 'search'
            title: 'Ничего не найдено'
            text: 'По запросу «' + app.search.trim() + '» ничего не найдено.'
            actions: [
                { label: 'Искать на RuTracker', glyph: 'open_in_new', primary: true, action: 'tracker' },
                { label: 'Сбросить поиск', glyph: 'close', action: 'clear' }
            ]
            onActionTriggered: function (action) {
                if (action === 'tracker') app.openTrackerSearch(app.search)
                else if (action === 'clear') app.clearSearch()
            }
        }

        EmptyState {
            visible: !app.loading && !root.hasShows && !root.filtered && app.search.trim().length === 0
            width: root.width
            y: 16
            iconName: app.page === 'anime' ? 'auto_awesome' : 'video_library'
            title: app.page === 'movie' ? 'Нет фильмов' : app.page === 'anime' ? 'Аниме пока не найдено' : (app.page === 'series' ? 'Сериалов пока не найдено' : 'Библиотека пуста')
            text: 'Укажите папки с видео. Если вы уже добавили файлы в выбранные папки, пересканируйте библиотеку.'
            actions: [
                { label: 'Выбрать папки', glyph: 'folder_open', primary: true, action: 'folders' },
                { label: 'Пересканировать', glyph: 'refresh', action: 'rescan' },
                { label: 'Поиск на RuTracker', glyph: 'open_in_new', action: 'tracker' }
            ]
            onActionTriggered: function (action) {
                if (action === 'rescan') app.rescan()
                else if (action === 'folders') libraryPage.foldersRequested()
                else if (action === 'tracker') app.openTrackerSearch('')
            }
        }
    }
}
