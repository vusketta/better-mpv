import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

Column {
    signal foldersRequested()
    readonly property bool hasMissing: (app.page === 'library' || app.page === 'movie')
        && Number(app.counts.missing || 0) > 0
    id: libraryPage
    readonly property bool offline: app.libraryRoots.some(folder => !folder.exists)
    readonly property bool scanFailed: app.libraryError.length > 0
    readonly property var trMap: app.translations
    function tr(source) { return trMap[source] || source }
    spacing: 15
    readonly property bool saved: app.page === 'watchlist'
    KindTabs {
        id: kinds
        visible: libraryPage.saved
        prefix: 'watchlist'
        current: app.watchlistKind
        onSelected: kind => app.setWatchlistKind(kind)
    }
    FilterBar {
        id: bar
        visible: !libraryPage.saved && (app.features.filters || app.features.collections || libraryPage.hasMissing)
        width: parent.width
    }
    RowLayout {
        id: addRow
        visible: libraryPage.saved || libraryPage.offline || libraryPage.scanFailed
        width: parent.width
        height: 42
        spacing: 10
        UiButton {
            objectName: 'manual-add'
            visible: libraryPage.saved
            glyph: 'add'
            text: libraryPage.tr('Добавить без файла')
            onClicked: manualDialog.openFor('', libraryPage.saved)
        }
        Item { visible: libraryPage.saved; Layout.fillWidth: true }
        UiButton {
            objectName: 'watchlist-sort'
            visible: libraryPage.saved
            glyph: 'sort'
            text: libraryPage.tr(app.watchlistSort === 'priority' ? 'По приоритету' : 'По названию')
            Accessible.name: libraryPage.tr('Сортировка') + ': ' + text
            onClicked: app.setWatchlistSort(app.watchlistSort === 'priority' ? 'title' : 'priority')
        }
        Text {
            objectName: "library-recovery-message"
            visible: !libraryPage.saved && (libraryPage.offline || libraryPage.scanFailed)
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            textFormat: Text.PlainText
            text: libraryPage.scanFailed
                ? libraryPage.tr('Не удалось обновить библиотеку. Проверьте доступ к папкам.')
                : libraryPage.tr('Папка недоступна. Подключите диск или измените путь.')
            color: app.theme.colors.ink
            font.family: T.family
            font.pixelSize: 14
            wrapMode: Text.Wrap
            maximumLineCount: 2
            elide: Text.ElideRight
        }
        UiButton {
            objectName: "retry-library"
            visible: !libraryPage.saved && (libraryPage.offline || libraryPage.scanFailed)
            enabled: !app.scanActive
            glyph: 'refresh'
            text: libraryPage.tr('Повторить')
            onClicked: app.rescan()
        }
    }
    ManualEntryDialog {
        id: manualDialog
        onAddedFromSearch: (title, kind) => {
            // Search remains on the new card even if the user accepted a
            // localized suggestion or changed the content type in the dialog.
            if (['movie', 'series', 'anime'].includes(app.page) && app.page !== kind)
                app.navigate('library')
            app.setSearch(title)
        }
    }
    GridView {
        width: parent.width
        height: Math.max(0, parent.height
            - (addRow.visible ? addRow.height + parent.spacing : 0)
            - (kinds.visible ? kinds.height + parent.spacing : 0)
            - (bar.visible ? bar.height + parent.spacing : 0))
        id: root
        readonly property bool hasShows: app.librarySize > 0
        readonly property int gap: 16
        readonly property int columns: Math.max(2, Math.floor((width + gap) / (168 + gap)))
        readonly property real cardWidth: (width - (columns - 1) * gap) / columns

        model: app.libraryRows
        cellWidth: Math.max(1, Math.floor(width / columns))
        cellHeight: Math.max(1, Math.ceil(cardWidth * 1.5) + 94 + gap)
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

        // Keep the original result card and its keyboard actions below the preview.
        header: app.searchPreview.backdropUrl ? preview : null
        // GridView initially follows its current delegate when the header is inserted.
        onHeaderItemChanged: if (headerItem) Qt.callLater(root.positionViewAtBeginning)
        Component {
            id: preview
            HeroBanner {
                objectName: "search-preview"
                width: root.width
                show: app.searchPreview
            }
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

        readonly property bool filtered: libraryPage.saved ? app.watchlistKind !== 'all'
                                                           : Object.keys(app.filters).length > 0
        EmptyState {
            height: Math.max(0, root.height - y)
            compact: height < 330
            visible: libraryPage.saved && !app.loading && !root.hasShows && !root.filtered && !app.search.trim()
            width: root.width; y: 16
            iconName: 'bookmark_border'
            title: libraryPage.tr('Здесь пока пусто')
            text: libraryPage.tr('Добавьте тайтл без файла или нажмите на закладку в библиотеке.')
            actions: [{label: libraryPage.tr('Открыть библиотеку'), glyph: 'video_library', primary: true, action: 'library'}]
            onActionTriggered: app.navigate('library')
        }
        EmptyState {
            height: Math.max(0, root.height - y)
            compact: height < 330
            visible: !app.loading && !root.hasShows && root.filtered
            width: root.width; y: 16
            iconName: 'filter_list'
            title: libraryPage.tr('Нет совпадений')
            text: !libraryPage.saved && app.filters.collection ? libraryPage.tr('Добавляйте фильмы и сериалы через их карточки или измените фильтры.') : libraryPage.tr('Измените фильтры или поисковый запрос.')
            actions: [{label:libraryPage.tr('Сбросить фильтры'), glyph:'close', primary:true, action:'clear'}]
            onActionTriggered: {
                if (libraryPage.saved) app.setWatchlistKind('all')
                else app.setFilter('', '')
            }
        }

        EmptyState {
            height: Math.max(0, root.height - y)
            compact: height < 330
            visible: !app.loading && !root.hasShows && !root.filtered && app.search.trim().length > 0
            width: root.width
            y: 16
            iconName: 'search'
            centerActions: !libraryPage.saved
            title: libraryPage.tr('Ничего не найдено')
            text: libraryPage.tr('По запросу «') + app.search.trim() + libraryPage.tr('» ничего не найдено.')
            actions: (libraryPage.saved ? [] : [
                { label: libraryPage.tr('Добавить без файла'), glyph: 'add', primary: true,
                  action: 'add', objectName: 'library-add-missing', enabled: !app.scanActive }
            ]).concat([
                { label: libraryPage.tr('Сбросить поиск'), glyph: 'close', action: 'clear' }
            ])
            onActionTriggered: function (action) {
                if (action === 'clear') app.clearSearch()
                else if (action === 'add' && !libraryPage.saved && !app.loading && !app.scanActive &&
                         !root.filtered && !root.hasShows && app.search.trim())
                    manualDialog.openFor('', false, app.search.trim(), app.page)
            }
        }

        EmptyState {
            height: Math.max(0, root.height - y)
            compact: height < 330
            visible: !libraryPage.saved && !app.loading && !root.hasShows && !root.filtered && app.search.trim().length === 0
            width: root.width
            y: 16
            iconName: app.page === 'anime' ? 'auto_awesome' : 'video_library'
            title: app.page === 'movie' ? libraryPage.tr('Нет фильмов') : app.page === 'anime' ? libraryPage.tr('Аниме пока не найдено') : (app.page === 'series' ? libraryPage.tr('Сериалов пока не найдено') : libraryPage.tr('Библиотека пуста'))
            text: libraryPage.tr('Укажите папки с видео. Если вы уже добавили файлы в выбранные папки, пересканируйте библиотеку.')
            actions: [
                { label: libraryPage.tr('Выбрать папки'), glyph: 'folder_open', primary: true, action: 'folders' },
                { label: libraryPage.tr('Пересканировать'), glyph: 'refresh', action: 'rescan' }
            ]
            onActionTriggered: function (action) {
                if (action === 'rescan') app.rescan()
                else if (action === 'folders') libraryPage.foldersRequested()
            }
        }
    }
}
