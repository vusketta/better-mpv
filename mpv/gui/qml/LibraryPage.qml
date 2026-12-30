import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

Column {
    signal foldersRequested()
    readonly property bool hasMissing: (app.navSection === 'library' || app.navSection === 'movie')
        && Number(app.counts.missing || 0) > 0
    id: libraryPage
    readonly property bool offline: app.libraryRoots.some(folder => !folder.exists)
    readonly property bool scanFailed: app.libraryError.length > 0
    readonly property var trMap: app.translations
    function tr(source) { return trMap[source] || source }
    spacing: 10
    readonly property bool saved: app.navSection === 'watchlist'
    readonly property bool showActions: !saved && (offline || scanFailed)
    readonly property bool showFilters: !saved && (app.features.filters || app.features.collections || hasMissing)
    RowLayout {
        id: kinds
        visible: libraryPage.saved
        width: parent.width
        height: implicitHeight
        spacing: 14
        KindTabs {
            prefix: 'watchlist'
            current: app.watchlistKind
            onSelected: kind => app.setWatchlistKind(kind)
        }
        UiButton {
            objectName: 'watchlist-sort'
            glyph: 'sort'
            implicitHeight: 34
            text: libraryPage.tr(app.watchlistSort === 'priority' ? 'По приоритету' : 'По названию')
            Accessible.name: libraryPage.tr('Сортировка') + ': ' + text
            onClicked: app.setWatchlistSort(app.watchlistSort === 'priority' ? 'title' : 'priority')
        }
        Item { Layout.fillWidth: true }
    }
    FilterBar {
        id: bar
        visible: libraryPage.showFilters
        width: parent.width
    }
    RowLayout {
        id: addRow
        visible: libraryPage.showActions
        width: parent.width
        height: 42
        spacing: 10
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
        // Effective visibility changes when the grid is hidden and would clamp contentY.
        height: Math.max(0, parent.height
            - (libraryPage.showActions ? addRow.height + parent.spacing : 0)
            - (libraryPage.saved ? kinds.height + parent.spacing : 0)
            - (libraryPage.showFilters ? bar.height + parent.spacing : 0))
        id: root
        objectName: 'library-grid'
        readonly property bool hasShows: app.librarySize > 0
        readonly property int gap: 12
        readonly property int rowGap: 10
        // A movie-only selection without a subtitle does not need the final
        // metadata slot. Never change this in response to delegate recycling.
        property int metadataSpace: 17
        function updateMetadataSpace() {
            const next = app.navSection === 'movie' && !app.libraryRows.hasMetadata ? 0 : 17
            if (next === metadataSpace) return false
            const oldHeight = cellHeight
            const offset = Math.max(0, contentY - originY)
            const row = Math.floor(offset / oldHeight)
            const remainder = offset - row * oldHeight
            const preserve = !headerItem && !followKeyboardFocus && !atYBeginning
            metadataSpace = next
            if (preserve) {
                contentY = originY + row * cellHeight + Math.min(remainder, cellHeight - 1)
                returnToBounds()
            }
            return true
        }
        readonly property int columns: Math.max(2, Math.floor((width + gap) / (168 + gap)))
        readonly property real cardWidth: (width - (columns - 1) * gap) / columns

        model: app.libraryRows
        cellWidth: Math.max(1, Math.floor(width / columns))
        cellHeight: Math.max(1, Math.ceil(cardWidth * 1.5) + 73 + metadataSpace + rowGap)
        // Let GridView incubate up to two extra rows before the first scroll.
        // Once ready, return them to the reuse pool instead of moving a larger
        // delegate window through the whole library.
        property bool priming: true
        readonly property int initialRows: Math.ceil((height + displayMarginBeginning) / cellHeight)
        // Navigation can publish an unfiltered model and immediately replace
        // it with search results. Let that event finish before incubating rows.
        Timer {
            interval: 0
            running: root.priming && !root.incubating && root.visible
                     && root.count > (root.initialRows + 2) * root.columns
            onTriggered: root.incubating = true
        }
        property bool incubating: false
        cacheBuffer: incubating ? 2 * cellHeight : 0
        function finishPriming() {
            priming = false
            incubating = false
        }
        function drainPriming() {
            // Finish any pending asynchronous delegate while its index and
            // QML context still exist. Force just this layout synchronously.
            if (!incubating || disposing) return
            drainPending = true
            finishPriming()
            forceLayout()
            drainPending = false
        }
        // Keep adjacent controls reachable with Tab and Backtab across resizes.
        displayMarginBeginning: Math.round(cellHeight * (followKeyboardFocus ? 0.6 : 0.15))
        property bool drainPending: false
        displayMarginEnd: displayMarginBeginning + (drainPending ? 2 * cellHeight : 0)
        reuseItems: true
        function restoreTabOrder() {
            if (!disposing) app.libraryRows.orderDelegates(contentItem)
        }
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        bottomMargin: 20
        ScrollBar.vertical: ScrollBar {
            policy: ScrollBar.AsNeeded
            width: 7
            onPressedChanged: if (pressed) wheelMotion.stop()
        }

        // Only smooth discrete mouse notches. Leave pixel deltas, touchpad
        // momentum and modified gestures to Flickable.
        MouseArea {
            parent: root
            anchors.fill: parent
            acceptedButtons: Qt.NoButton
            scrollGestureEnabled: false
            z: 1
            onWheel: function(event) {
                const delta = event.angleDelta.y
                const lines = Qt.styleHints.wheelScrollLines
                if (!delta || delta % 120 || event.pixelDelta.y || event.pixelDelta.x ||
                        event.phase !== Qt.NoScrollPhase || event.angleDelta.x || lines <= 0 ||
                        event.modifiers !== Qt.NoModifier || root.dragging ||
                        root.contentHeight + root.bottomMargin <= root.height) {
                    wheelMotion.stop()
                    event.accepted = false
                    return
                }
                event.accepted = true
                root.stopKeyboardFollow()
                root.cancelFlick()
                // Match the native Windows grid's ~57 logical pixels for three lines.
                const step = -delta / 120 * Math.min(root.height, 19 * lines)
                // Accumulate notches in the same direction. Discard momentum on reversal.
                const pending = wheelMotion.running ? wheelMotion.destination - root.contentY : 0
                const start = root.originY
                const end = root.originY + root.contentHeight + root.bottomMargin - root.height
                const dest = root.contentY + step + (pending * step > 0 ? pending : 0)
                wheelMotion.destination = Math.max(start, Math.min(end, dest))
                wheelMotion.remaining = 0.13
                wheelMotion.running = wheelMotion.destination !== root.contentY
            }
        }
        FrameAnimation {
            id: wheelMotion
            property real destination: 0
            property real remaining: 0
            // Integrate an ease-out without restarting an animation timeline
            // (which would insert a stationary frame at every new notch).
            onTriggered: {
                const left = Math.max(0, remaining - frameTime)
                const ratio = left / remaining
                root.contentY = destination - (destination - root.contentY) * ratio * ratio
                remaining = left
                if (!left) stop()
            }
        }
        onMovementStarted: {
            wheelMotion.stop()
            stopKeyboardFollow()
        }
        onContentHeightChanged: wheelMotion.stop()

        // During scrolling, look ahead with images alone.
        readonly property int posterWidth: Math.max(128, Math.ceil(cardWidth * Math.min(2, Screen.devicePixelRatio) / 64) * 64)
        property real previousY: 0
        property int ahead: 1
        property int lastEdge: -1
        function preparePosters(force) {
            if (disposing || !cellHeight || !columns) return
            if (!visible) {
                lastEdge = -1
                return
            }
            const first = Math.max(0, Math.floor(contentY / cellHeight))
            const end = Math.max(0, Math.ceil((contentY + height + displayMarginEnd) / cellHeight))
            const edge = ahead > 0 ? end : first
            if (!force && edge === lastEdge) return
            const refresh = force || lastEdge < 0
            lastEdge = edge
            app.libraryRows.prefetchPosters(first * columns, end * columns, columns, ahead, posterWidth, refresh)
        }
        onContentYChanged: {
            const delta = contentY - previousY
            previousY = contentY
            if (!delta) return
            if (priming && !incubating) finishPriming()
            const distance = Math.abs(delta) / cellHeight
            const next = (delta > 0 ? 1 : -1) * (distance >= 0.2 ? 3 : distance >= 0.08 ? 2 : 1)
            const changed = next !== ahead
            ahead = next
            preparePosters(changed)
        }
        Component.onCompleted: { updateMetadataSpace(); preparePosters(true) }
        onVisibleChanged: {
            if (visible) preparePosters(false)
            else {
                wheelMotion.stop()
                drainPriming()
            }
        }
        onPosterWidthChanged: preparePosters(true)
        onColumnsChanged: preparePosters(true)

        // Tab can reach a delegate instantiated just outside the viewport.
        // Follow keyboard focus, not mouse focus or every model publication.
        property bool followKeyboardFocus: false
        property bool disposing: false
        onWidthChanged: if (followKeyboardFocus) scheduleKeyboardReveal(false)
        onHeightChanged: {
            wheelMotion.stop()
            if (followKeyboardFocus) scheduleKeyboardReveal(false)
            preparePosters(true)
        }

        // Loader may destroy this page during navigation. A child Timer
        // coalesces pending work and cannot outlive this GridView's context.
        Timer {
            id: keyboardReveal
            interval: 0
            property bool needsSync: false
            onTriggered: {
                const updateFocus = needsSync
                needsSync = false
                if (root.disposing) return
                if (updateFocus) root.followKeyboardFocus = root.revealKeyboardFocus()
                else if (root.followKeyboardFocus) root.revealKeyboardFocus()
            }
        }
        function scheduleKeyboardReveal(updateFocus) {
            if (disposing || !keyboardReveal) return
            keyboardReveal.needsSync = keyboardReveal.needsSync || updateFocus
            keyboardReveal.restart()
        }
        function stopKeyboardFollow() {
            followKeyboardFocus = false
            if (keyboardReveal) {
                keyboardReveal.stop()
                keyboardReveal.needsSync = false
            }
        }
        // The delegate may be repositioned during polish, after the viewport
        // width binding has changed. Only recheck the currently focused row.
        function focusedRowMoved(row) {
            if (disposing || !followKeyboardFocus || root.moving || row.pooled) return
            const win = root.Window.window
            let item = win ? win.activeFocusItem : null
            while (item && item !== row && item !== root.contentItem) item = item.parent
            if (item === row) scheduleKeyboardReveal(false)
        }
        Connections {
            target: root.disposing ? null : root.Window.window
            function onClosing() { root.drainPriming() }
            function onActiveFocusItemChanged() { root.scheduleKeyboardReveal(true) }
        }
        Component.onDestruction: {
            disposing = true
            app.libraryRows.prefetchPosters(0, 0, 0, 0, 0, false)
            stopKeyboardFollow()
            if (headerPosition) headerPosition.stop()
        }
        function revealKeyboardFocus() {
            if (disposing) return false
            const win = root.Window.window
            const item = win ? win.activeFocusItem : null
            // PosterCard is an Item and is focused by Tab, not by its mouse
            // area (a mouse click opens the title). Controls expose visualFocus.
            if (!item || !item.activeFocus || !item.enabled || !item.visible ||
                    (item.objectName !== 'poster-card' && item.visualFocus !== true))
                return false
            let row = item
            while (row && row !== root.contentItem && row.objectName !== 'library-poster-row')
                row = row.parent
            // Menu/popover focus lives outside the grid. Never move a recycled
            // or invalid row and never disturb a control in an open popup.
            if (!row || row.parent !== root.contentItem || row.pooled ||
                    !row.visible || row.index < 0 || row.index >= root.count)
                return false
            if (priming && !incubating) finishPriming()
            wheelMotion.stop()
            const top = item.mapToItem(root, 0, 0).y
            if (top < 0 || top + item.height > root.height) {
                root.positionViewAtIndex(row.index, GridView.Contain)
                // At a very small viewport, a poster may not fit as a whole,
                // but the focused button still should. Keep the index-based
                // position, then adjust only for that button's remaining edge.
                if (item && win.activeFocusItem === item && item.activeFocus &&
                        item.height <= root.height) {
                    const y = item.mapToItem(root, 0, 0).y
                    if (y < 0) root.contentY += y
                    else if (y + item.height > root.height)
                        root.contentY += y + item.height - root.height
                    root.returnToBounds()
                }
            }
            return true
        }

        Connections {
            target: app.libraryRows
            function onDataChanged() { root.preparePosters(true) }
            function onMetadataChanged() { if (root.updateMetadataSpace()) root.preparePosters(true) }
            function onRowsInserted() { root.preparePosters(true) }
            function onRowsAboutToBeRemoved() { root.drainPriming() }
            function onRowsRemoved() { root.preparePosters(true) }
        }
        Connections {
            target: app
            function onPageAboutToChange() { root.drainPriming() }
            function onNavSectionChanged() {
                root.updateMetadataSpace()
                wheelMotion.stop()
                root.stopKeyboardFollow()
                root.positionViewAtBeginning()
            }
            function onFilterSelectionChanged() {
                wheelMotion.stop()
                root.stopKeyboardFollow()
                root.positionViewAtBeginning()
            }
            function onSearchChanged() {
                wheelMotion.stop()
                root.stopKeyboardFollow()
                root.positionViewAtBeginning()
            }
        }

        // Keep the original result card and its keyboard actions below the preview.
        header: app.searchPreview.backdropUrl ? preview : null
        // GridView initially follows its current delegate when the header is inserted.
        onHeaderItemChanged: {
            if (!headerPosition || disposing) return
            if (headerItem) headerPosition.restart()
            else headerPosition.stop()
        }
        Timer {
            id: headerPosition
            interval: 0
            onTriggered: if (!root.disposing && root.headerItem) root.positionViewAtBeginning()
        }
        Component {
            id: preview
            HeroBanner {
                objectName: "search-preview"
                width: root.width
                show: app.searchPreview
            }
        }

        delegate: Item {
            id: delegateRow
            function checkBuffer() {
                if (root.incubating && index + 1 >= Math.min(root.count, (root.initialRows + 2) * root.columns))
                    Qt.callLater(root.finishPriming)
            }
            Component.onCompleted: checkBuffer()
            objectName: 'library-poster-row'
            required property int index
            required property var showCard
            property bool pooled: false
            visible: !pooled
            enabled: !pooled && !!showCard && !!showCard.id
            Accessible.ignored: pooled
            width: root.cellWidth
            height: root.cellHeight
            onYChanged: root.focusedRowMoved(delegateRow)
            onHeightChanged: root.focusedRowMoved(delegateRow)
            GridView.onPooled: pooled = true
            GridView.onReused: {
                pooled = false
                checkBuffer()
                Qt.callLater(root.restoreTabOrder)
            }
            PosterCard {
                libraryPoster: true
                metadataSpace: root.metadataSpace
                width: root.cardWidth
                x: (parent.index % root.columns) * (width + root.gap - root.cellWidth)
                show: parent.showCard || ({})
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
            actions: (libraryPage.saved ? [
                { label: libraryPage.tr('Открыть библиотеку'), glyph: 'search', primary: true,
                  action: 'library-search', objectName: 'watchlist-search-library' }
            ] : [
                { label: libraryPage.tr('Добавить без файла'), glyph: 'add', primary: true,
                  action: 'add', objectName: 'library-add-missing', enabled: !app.scanActive }
            ]).concat([
                { label: libraryPage.tr('Сбросить поиск'), glyph: 'close', action: 'clear' }
            ])
            onActionTriggered: function (action) {
                if (action === 'clear') app.clearSearch()
                else if (action === 'library-search') {
                    const query = app.search
                    app.navigate('library')
                    app.setSearch(query)
                }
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
            iconName: app.navSection === 'anime' ? 'auto_awesome' : 'video_library'
            title: app.navSection === 'movie' ? libraryPage.tr('Нет фильмов') : app.navSection === 'anime' ? libraryPage.tr('Аниме пока не найдено') : (app.navSection === 'series' ? libraryPage.tr('Сериалов пока не найдено') : libraryPage.tr('Библиотека пуста'))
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
