import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

ApplicationWindow {
    id: win
    visible: true
    // Reserve room for the Windows frame on high-DPI displays.
    readonly property int availableHeight: Screen.desktopAvailableHeight || 948
    width: Math.min(1400, (Screen.desktopAvailableWidth || 1424) - 24)
    height: Math.min(900, availableHeight - 48)
    minimumWidth: miniPlayer ? 320 : 1020
    minimumHeight: miniPlayer ? 200 : Math.min(700, availableHeight - 48)
    title: app.translations['BetterMPV — Центр управления'] || 'BetterMPV — Центр управления'
    color: app.theme.colors.bg

    FontLoader { source: Qt.resolvedUrl('media/manrope.ttf') }
    FontLoader { source: Qt.resolvedUrl('media/oswald.ttf') }
    FontLoader { id: icons; source: Qt.resolvedUrl('media/Round.ttf') }
    readonly property string iconFamily: icons.status === FontLoader.Ready ? icons.name : ''
    readonly property var trMap: app.translations
    function tr(source) { return trMap[source] || source }

    readonly property var bookmarks: app.watchlist
    readonly property var themeColors: app.theme.colors
    // Resolve the whole priority map once for pages that show those controls.
    // The regular library and recommendations do not use priorities.
    readonly property var bookmarkPriorities: app.page === 'watchlist' || app.page === 'show'
                                                   ? app.watchlistPriorities : ({})
    property bool cinema: false
    property bool miniPlayer: false
    property var miniController: null
    property bool miniWasCinema: false
    property bool miniWasMaximized: false
    property rect normalGeometry: Qt.rect(0, 0, 0, 0)
    property rect miniRestoreGeometry: Qt.rect(0, 0, 0, 0)
    property bool miniRestoring: false
    function rememberNormalGeometry() {
        if (!cinema && !miniPlayer && !miniRestoring && visibility === Window.Windowed)
            normalGeometry = Qt.rect(x, y, width, height)
    }
    onXChanged: rememberNormalGeometry()
    onYChanged: rememberNormalGeometry()
    onWidthChanged: rememberNormalGeometry()
    onHeightChanged: rememberNormalGeometry()
    onVisibilityChanged: rememberNormalGeometry()
    Component.onCompleted: rememberNormalGeometry()

    function setMiniPlayer(on) {
        if (miniPlayer === on || miniRestoring || (on && (!live || app.playerBusy || !videoTarget))) return
        if (on) {
            // Capture the last normal geometry rather than a maximized/fullscreen rectangle.
            miniWasCinema = cinema
            miniWasMaximized = cinema ? restoreMaximized : visibility === Window.Maximized
            miniRestoreGeometry = visibility === Window.Windowed
                    ? Qt.rect(x, y, width, height) : normalGeometry
            const target = miniController ? miniController.miniPlayerGeometry()
                    : Qt.rect(Screen.virtualX + Math.max(0, Screen.width - 504),
                              Screen.virtualY + Math.max(0, Screen.height - 364), 480, 316)
            if (miniController && !miniController.pinMiniPlayer(true)) {
                toast.show(tr('Не удалось закрепить мини-плеер поверх окон'), 'error')
                return
            }
            miniPlayer = true
            cinema = false
            episodesOpen = false
            tracksOpen = false
            pictureOpen = false
            controlsShown = true
            showNormal()
            Qt.callLater(function() {
                if (!miniPlayer) return
                x = target.x
                y = target.y
                width = target.width
                height = target.height
                // Qt may reset native z-order while leaving fullscreen or resizing.
                if (miniController && !miniController.pinMiniPlayer(true)) {
                    setMiniPlayer(false)
                    toast.show(tr('Не удалось закрепить мини-плеер поверх окон'), 'error')
                    return
                }
                cinemaInput.forceActiveFocus()
            })
        } else {
            if (miniController && !miniController.pinMiniPlayer(false)) {
                toast.show(tr('Не удалось отключить закрепление мини-плеера'), 'error')
                return
            }
            leaveMini.stop()
            pictureOpen = false
            miniRestoring = true
            miniPlayer = false
            showNormal()
            const restore = miniRestoreGeometry
            Qt.callLater(function() {
                if (miniPlayer) { miniRestoring = false; return }
                if (restore.width > 0 && restore.height > 0) {
                    x = restore.x
                    y = restore.y
                    width = restore.width
                    height = restore.height
                    normalGeometry = restore
                }
                if (miniWasMaximized) showMaximized()
                if (miniWasCinema && live) {
                    restoreMaximized = miniWasMaximized
                    cinema = true
                    showFullScreen()
                    cinemaInput.forceActiveFocus()
                } else if (live && pages.item && pages.item.focusVideo) {
                    pages.item.focusVideo()
                }
                miniRestoring = false
            })
        }
    }
    Timer {
        id: leaveMini
        interval: 600
        onTriggered: if (!win.live && !app.playerBusy && !app.countdown.seconds) win.setMiniPlayer(false)
    }
    function syncMiniPlayer() {
        if (!miniPlayer) return
        if (app.page !== 'player') setMiniPlayer(false)
        else if (live || app.playerBusy || app.countdown.seconds) leaveMini.stop()
        else if (!leaveMini.running) leaveMini.start()
    }
    property bool restoreMaximized: false
    property bool controlsShown: true
    property bool tracksOpen: false
    property bool speedMenuOpen: false
    property bool pictureOpen: false
    readonly property string picturePath: String(app.playerPanel.path || '')
    onPicturePathChanged: pictureOpen = false
    property bool episodesOpen: false
    readonly property var playing: app.playerPanel.current || ({})
    readonly property bool canPickEpisode: cinema && live && !app.playerBusy && playing.inLibrary === true && playing.kind !== 'movie'
    readonly property Item videoOverlay: pictureOpen ? ((cinema || miniPlayer) ? picturePicker : windowPicturePicker)
        : !cinema ? null : episodesOpen ? episodePicker : tracksOpen ? trackPicker : null
    onCanPickEpisodeChanged: if (!canPickEpisode) episodesOpen = false
    onEpisodesOpenChanged: {
        if (episodesOpen) { tracksOpen = false; pictureOpen = false }
        else if (cinema && !tracksOpen && !pictureOpen) cinemaInput.forceActiveFocus()
    }
    onTracksOpenChanged: {
        if (tracksOpen) { episodesOpen = false; pictureOpen = false }
        else if (cinema && !episodesOpen && !pictureOpen) cinemaInput.forceActiveFocus()
    }
    onPictureOpenChanged: {
        if (pictureOpen) { tracksOpen = false; episodesOpen = false }
        else if ((cinema || miniPlayer) && !episodesOpen && !tracksOpen) cinemaInput.forceActiveFocus()
    }
    readonly property bool live: app.page === 'player' && app.embeddedVideo
    readonly property Item videoTarget: !live || app.playerBusy || folders.visible ||
        !pages.item || pages.item.videoBlocked ? null : miniPlayer ? unobscured : cinema ? stage : (pages.item.videoSlot ?? null)
    readonly property Item videoClip: (cinema || miniPlayer) ? unobscured : pages
    readonly property Item transportDock: dock
    function setCinema(on) {
        if (miniPlayer) { setMiniPlayer(false); return }
        if (cinema === on || (on && !live)) return
        if (on) {
            restoreMaximized = visibility === Window.Maximized
            cinema = true
            showFullScreen()
            cinemaInput.forceActiveFocus()
            controlsShown = true
        } else {
            tracksOpen = false
            pictureOpen = false
            cinema = false
            controlsShown = true
            if (restoreMaximized) showMaximized()
            else showNormal()
            if (live && pages.item && pages.item.focusVideo) pages.item.focusVideo()
        }
    }
    // EOF and the Lua countdown arrive through separate Qt signals.
    Timer {
        id: leaveCinema
        interval: 600
        onTriggered: if (!win.live && !app.playerBusy && !app.countdown.seconds) win.setCinema(false)
    }
    function syncCinema() {
        if (!cinema) return
        if (app.page !== 'player') setCinema(false)
        else if (live || app.playerBusy || app.countdown.seconds) leaveCinema.stop()
        else if (!leaveCinema.running) leaveCinema.start()
    }
    onLiveChanged: { syncCinema(); syncMiniPlayer() }
    Connections {
        target: app
        function onCountdownChanged() { win.syncCinema(); win.syncMiniPlayer() }
        function onBusyChanged() { if (app.playerBusy) win.pictureOpen = false; win.syncCinema(); win.syncMiniPlayer() }
        function onPageChanged() { if (app.page !== 'player') win.pictureOpen = false; win.syncMiniPlayer() }
        function onPlayerPanelChanged() { if (!app.playerPanel.pictureSupported) win.pictureOpen = false }
    }

    property bool sidebarExpanded: false
    readonly property bool compactSidebar: !sidebarExpanded || width < 1240
    readonly property int sideWidth: compactSidebar ? 72 : 268
    readonly property int sideGap: 20
    readonly property var pageComponent: componentFor(app.page)
    function componentFor(page) {
        switch (page) {
        case 'continue': return home
        case 'settings': return settingsPage
        case 'storage': return storage
        case 'watchlist':
        case 'recent':
        case 'movie':
        case 'series':
        case 'anime':
        case 'library': return library
        case 'show': return show
        case 'player': return player
        case 'picks': return recommendations
        case 'history': return history
        case 'calendar': return calendarPage
        case 'stats': return stats
        case 'status': return status
        default: return home
        }
    }

    Shortcut {
        sequences: ['Return', 'Enter']
        enabled: !!app.countdown.seconds && !folders.visible && !bar.searchFocused
        onActivated: app.countdownAction(true)
    }
    Shortcut {
        sequence: 'Esc'
        enabled: !win.miniPlayer && !!app.countdown.seconds && !folders.visible && !bar.searchFocused
        onActivated: app.countdownAction(false)
    }
    Shortcut {
        sequence: 'Esc'
        enabled: !win.cinema && !win.miniPlayer && !win.pictureOpen && !win.speedMenuOpen &&
                 (!app.countdown.seconds || bar.searchFocused) && app.search.length > 0 && !app.playerBusy && !folders.visible
        onActivated: app.clearSearch()
    }

    Shortcut {
        sequence: 'Esc'
        enabled: (win.cinema || win.pictureOpen) && !win.speedMenuOpen && !app.countdown.seconds
        onActivated: {
            if (win.episodesOpen) win.episodesOpen = false
            else if (win.tracksOpen) win.tracksOpen = false
            else if (win.pictureOpen) win.pictureOpen = false
            else win.setCinema(false)
        }
    }
    Shortcut {
        sequence: 'Esc'
        enabled: win.miniPlayer && !win.pictureOpen && !win.speedMenuOpen
        onActivated: win.setMiniPlayer(false)
    }
    Shortcut {
        sequence: 'Ctrl+E'
        enabled: win.canPickEpisode
        autoRepeat: false
        onActivated: win.episodesOpen = !win.episodesOpen
    }
    Shortcut {
        sequences: ['F11', 'F', 'А']
        autoRepeat: false
        enabled: win.live && !!win.videoTarget && !win.speedMenuOpen && (win.cinema || win.miniPlayer || !bar.searchFocused)
        onActivated: win.setCinema(!win.cinema)
    }
    Shortcut {
        sequence: 'Ctrl+T'
        autoRepeat: false
        enabled: win.live && !!win.videoTarget && !bar.searchFocused && !win.speedMenuOpen &&
                 !win.pictureOpen && !win.episodesOpen && !win.tracksOpen
        onActivated: app.videoKey('Ctrl+t')
    }
    Shortcut {
        sequence: 'Space'
        autoRepeat: false
        enabled: win.live && !!win.videoTarget && !win.speedMenuOpen && !win.pictureOpen &&
                 (win.cinema || win.miniPlayer || !bar.searchFocused) &&
                 !((win.cinema || win.miniPlayer) ? cinemaInput.activeFocus : (pages.item?.videoFocused ?? false))
        onActivated: app.togglePause()
    }

    function openLibraryFolders() { folders.open() }
    LibraryFolders { id: folders; objectName: 'libraryFolders' }

    Sidebar {
        id: side
        visible: !win.miniPlayer
        enabled: !app.playerBusy && !win.miniPlayer
        compact: win.compactSidebar
        expandable: win.width >= 1240
        onToggleRequested: win.sidebarExpanded = !win.sidebarExpanded
        width: win.sideWidth
        height: parent.height
    }

    ColumnLayout {
        visible: !win.miniPlayer
        enabled: !app.playerBusy && !win.miniPlayer
        x: side.width + win.sideGap
        y: 0
        width: win.width - x - win.sideGap
        height: parent.height
        spacing: 0

        TopBar {
            id: bar
            onFoldersRequested: win.openLibraryFolders()
            Layout.fillWidth: true
            Layout.preferredHeight: win.height < 760 ? 112 : 130
        }

        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true
            // Only keep the grid while its detail page is open.
            Loader {
                anchors.fill: parent
                active: win.pageComponent === library ||
                        (win.pageComponent === show && win.componentFor(app.navSection) === library)
                visible: win.pageComponent === library
                enabled: visible
                sourceComponent: library
            }
            Loader {
                id: pages
                anchors.fill: parent
                sourceComponent: win.pageComponent === library ? null : win.pageComponent
            }
        }
    }

    // Длинные списки прокручиваются самостоятельно.
    component ScrollingPage: Flickable {
        id: scroller
        required property Component page
        function focusVideo() { content.item?.focusVideo() }
        readonly property bool videoFocused: !!content.item?.videoFocused
        readonly property Item videoSlot: content.item?.videoSlot ?? null
        readonly property bool videoBlocked: !!content.item?.videoBlocked
        clip: true
        contentWidth: width
        contentHeight: content.height + 42
        flickableDirection: Flickable.VerticalFlick
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded; width: 7 }
        Loader {
            id: content
            width: scroller.width
            sourceComponent: scroller.page
        }
    }

    Rectangle {
        id: stage
        anchors.fill: parent
        z: 700
        color: 'black'
        visible: win.cinema || win.miniPlayer
        Item {
            id: unobscured
            width: parent.width
            height: parent.height - (win.miniPlayer ? miniBar.height : (bottomBar.visible ? bottomBar.height : 0))
        }
        VideoGestures { id: cinemaInput; anchors.fill: parent }
        MouseArea {
            anchors.fill: parent
            visible: !!win.videoOverlay
            onClicked: { win.tracksOpen = false; win.episodesOpen = false; win.pictureOpen = false }
        }
        EpisodePicker {
            id: episodePicker
            anchors.right: parent.right
            anchors.bottom: bottomBar.top
            anchors.rightMargin: 18
            anchors.bottomMargin: 8
            current: win.playing
            visible: win.episodesOpen
            onDismiss: win.episodesOpen = false
        }
        TrackPicker {
            id: trackPicker
            anchors.right: parent.right
            anchors.bottom: bottomBar.top
            anchors.rightMargin: 18
            anchors.bottomMargin: 8
            visible: win.tracksOpen
        }
        PicturePicker {
            id: picturePicker
            anchors.right: parent.right
            anchors.bottom: win.miniPlayer ? miniBar.top : bottomBar.top
            maxHeight: win.miniPlayer ? Math.max(100, parent.height - miniBar.height - 16) : 10000
            anchors.rightMargin: 18
            anchors.bottomMargin: 8
            visible: win.pictureOpen
        }
        Rectangle {
            id: bottomBar
            objectName: 'cinemaBar'
            anchors.bottom: parent.bottom
            width: parent.width
            height: dock.implicitHeight + 12
            color: app.theme.colors.panel
            visible: win.cinema && (win.controlsShown || !!win.videoOverlay)
            MouseArea { anchors.fill: parent }
            ColumnLayout {
                id: dock
                anchors.centerIn: parent
                width: parent.width - 36
            }
        }
        Rectangle {
            id: miniBar
            objectName: 'miniPlayerBar'
            anchors.bottom: parent.bottom
            width: parent.width
            height: 48
            color: app.theme.colors.panel
            visible: win.miniPlayer
            MouseArea { anchors.fill: parent }
            RowLayout {
                anchors.fill: parent
                anchors.margins: 4
                spacing: 4

                IconButton {
                    objectName: 'mini-play-pause'
                    flatStyle: true
                    glyph: app.playerPanel.paused ? 'play_arrow' : 'pause'
                    hint: app.playerPanel.paused ? win.tr('Продолжить') : win.tr('Пауза')
                    visible: !app.countdown.seconds
                    enabled: win.live
                    onClicked: app.togglePause()
                }
                Slider {
                    objectName: 'mini-seek'
                    id: miniSeek
                    Layout.fillWidth: true
                    visible: !app.countdown.seconds
                    Accessible.name: win.tr('Перемотка')
                    Layout.preferredHeight: 32
                    padding: 5
                    hoverEnabled: true
                    background: Rectangle {
                        x: miniSeek.leftPadding
                        y: Math.round((miniSeek.height - height) / 2)
                        width: miniSeek.availableWidth
                        height: 3
                        radius: 1.5
                        color: app.theme.colors.track
                        Rectangle {
                            width: miniSeek.visualPosition * parent.width
                            height: parent.height
                            radius: parent.radius
                            color: app.theme.colors.accent
                        }
                    }
                    handle: Rectangle {
                        x: miniSeek.leftPadding + miniSeek.visualPosition * (miniSeek.availableWidth - width)
                        y: Math.round((miniSeek.height - height) / 2)
                        width: 9
                        height: 9
                        radius: width / 2
                        color: miniSeek.visualFocus ? app.theme.colors.ink : app.theme.colors.accent
                        scale: miniSeek.pressed || miniSeek.hovered || miniSeek.visualFocus ? 1.3 : 1
                    }
                    from: 0
                    to: Math.max(1, Number(app.playerPanel.duration) || 0)
                    enabled: win.live && Number(app.playerPanel.duration) > 0
                    property string dragPath: ''
                    onPressedChanged: {
                        if (pressed) dragPath = win.playing.path || ''
                        else if (win.live && !app.playerBusy && dragPath && win.playing.path === dragPath)
                            app.seek(value)
                    }
                    Binding on value {
                        when: !miniSeek.pressed
                        restoreMode: Binding.RestoreNone
                        value: Number(app.playerTime.position) || 0
                    }
                }
                Text {
                    Layout.fillWidth: true
                    visible: !!app.countdown.seconds
                    color: app.theme.colors.ink
                    text: win.tr('Далее  ') + (app.countdown.seconds || 0) + win.tr(' с')
                    font.family: T.family
                    font.pixelSize: 14
                    elide: Text.ElideRight
                }
                IconButton {
                    flatStyle: true
                    visible: !!app.countdown.seconds
                    glyph: 'close'
                    hint: win.tr('Отмена')
                    onClicked: app.countdownAction(false)
                }
                IconButton {
                    flatStyle: true
                    visible: !!app.countdown.seconds
                    glyph: 'skip_next'
                    hint: win.tr('Смотреть сейчас')
                    onClicked: app.countdownAction(true)
                }
                SpeedControl {
                    objectName: 'mini-speed'
                    rate: Number(app.playerPanel.speed) || 1
                    visible: !app.countdown.seconds
                    enabled: win.live && !app.playerBusy
                }
                IconButton {
                    objectName: 'mini-picture'
                    flatStyle: true
                    implicitWidth: 34
                    visible: !app.countdown.seconds && !!app.playerPanel.pictureSupported
                    enabled: win.live && !app.playerBusy
                    glyph: 'tune'
                    hint: win.tr('Изображение')
                    checked: win.pictureOpen
                    onClicked: win.pictureOpen = !win.pictureOpen
                }
                IconButton {
                    objectName: 'mini-mute'
                    flatStyle: true
                    visible: !app.countdown.seconds
                    glyph: app.playerPanel.mute ? 'volume_off' : 'volume_up'
                    hint: app.playerPanel.mute ? win.tr('Включить звук') : win.tr('Выключить звук')
                    enabled: win.live
                    onClicked: app.toggleMute()
                }
                IconButton {
                    objectName: 'mini-restore'
                    flatStyle: true
                    glyph: 'fullscreen_exit'
                    hint: win.tr('Выйти из мини-плеера (Esc)')
                    onClicked: win.setMiniPlayer(false)
                }
            }
        }
    }

    PicturePicker {
        id: windowPicturePicker
        objectName: 'windowPicturePicker'
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.rightMargin: 24
        anchors.bottomMargin: 24
        z: 710
        visible: win.pictureOpen && !win.cinema && !win.miniPlayer
    }

    BusyIndicator {
        anchors.centerIn: parent
        running: app.loading && !app.playerBusy && ['continue', 'watchlist', 'recent', 'movie', 'series', 'anime', 'library'].includes(app.page)
        visible: running
        palette.dark: app.theme.colors.accent
    }

    // Затемнение и блокировка ввода, пока запускается/загружается/закрывается mpv.
    Rectangle {
        anchors.fill: parent
        visible: app.playerBusy
        z: 900
        color: app.theme.colors.overlay

        MouseArea {
            anchors.fill: parent
            acceptedButtons: Qt.AllButtons
            onWheel: function (wheel) { wheel.accepted = true }
        }

        Rectangle {
            anchors.centerIn: parent
            width: 300
            height: 98
            radius: 14
            color: app.theme.colors.panel
            border.width: 1
            border.color: app.theme.colors.raised

            RowLayout {
                anchors.centerIn: parent
                spacing: 14

                UiIcon {
                    id: spinIcon
                    glyph: 'autorenew'
                    size: 28
                    color: app.theme.colors.accent
                    RotationAnimator on rotation {
                        running: app.playerBusy
                        loops: Animation.Infinite
                        from: 0
                        to: 360
                        duration: 900
                    }
                }
                ColumnLayout {
                    spacing: 3
                    Text {
                        text: app.busyText || win.tr('Подождите…')
                        color: app.theme.colors.ink
                        font.family: T.family
                        font.pixelSize: 15
                        font.weight: Font.DemiBold
                    }
                    Text {
                        text: (app.busyText || '').indexOf(win.tr('Закрываю')) >= 0 ? win.tr('Закрытие mpv') : win.tr('Подготовка видео')
                        color: app.theme.colors.muted
                        font.family: T.family
                        font.pixelSize: 12
                    }
                }
            }
        }
    }

    Rectangle {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 32
        width: 610; height: 82; radius: 22
        visible: !!app.countdown.seconds && !win.miniPlayer
        color: app.theme.colors.panel
        border.color: app.theme.colors.accentBorder
        z: 800
        RowLayout {
            anchors.fill: parent; anchors.margins: 16
            UiIcon { glyph: 'skip_next'; color: app.theme.colors.green; size: 31 }
            Text {
                Layout.fillWidth: true
                color: app.theme.colors.ink; font.family: T.family; font.pixelSize: 17; font.bold: true
                text: win.tr('Далее  ') + (app.countdown.label || '') + '   ·   ' + (app.countdown.seconds || 0) + win.tr(' с')
                textFormat: Text.PlainText; elide: Text.ElideRight
            }
            UiButton { text: win.tr('Отмена'); onClicked: app.countdownAction(false) }
            UiButton { text: win.tr('Смотреть сейчас'); primary: true; onClicked: app.countdownAction(true) }
        }
    }

    ToastOverlay {
        id: toast
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 24
        z: 1000
    }

    Connections {
        target: app
        function onToast(text, kind) { toast.show(text, kind) }
    }

    onClosing: function (close) {
        // Встроенный mpv завершается вместе с центром; отдельный сеанс F9 продолжает работать.
        if (miniPlayer && miniController) miniController.pinMiniPlayer(false)
        app.shutdown()
    }

    Component { id: settingsPage; SettingsPage {} }
    Component { id: storage; StoragePage {} }
    Component { id: recommendations; PicksPage {} }
    Component { id: history; HistoryPage {} }
    function openReleaseCalendar(r) {
        const target = r ? {showId: r.showId, season: r.season, episode: r.episode} : null
        calendarState = {offset: 0, list: true, kind: '', target: target}
        app.navigate('calendar')
    }
    // The recommendation filters live only for this window; no user settings are written.
    property var picksState: null
    property var calendarState: ({offset: 0, list: false, kind: ''})
    Component { id: calendarPage; CalendarPage { stateStore: win.calendarState } }
    Component { id: stats; ScrollingPage { page: Component { StatsPage {} } } }
    Component { id: home; ScrollingPage { page: Component { ContinuePage { onFoldersRequested: win.openLibraryFolders() } } } }
    Component { id: library; LibraryPage { onFoldersRequested: win.openLibraryFolders() } }
    Component { id: show; ShowPage {} }
    Component { id: player; ScrollingPage { page: Component { PlayerPage {} } } }
    Component { id: status; StatusPage {} }
}
