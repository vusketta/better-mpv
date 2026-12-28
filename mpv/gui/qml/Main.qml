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
    minimumWidth: 1020
    minimumHeight: Math.min(700, availableHeight - 48)
    title: app.translations['BetterMPV — Центр управления'] || 'BetterMPV — Центр управления'
    color: app.theme.colors.bg

    FontLoader { source: Qt.resolvedUrl('media/manrope.ttf') }
    FontLoader { source: Qt.resolvedUrl('media/oswald.ttf') }
    FontLoader { id: icons; source: Qt.resolvedUrl('media/Round.ttf') }
    readonly property string iconFamily: icons.status === FontLoader.Ready ? icons.name : ''
    readonly property var trMap: app.translations
    function tr(source) { return trMap[source] || source }

    readonly property var bookmarks: app.watchlist
    property bool cinema: false
    property bool restoreMaximized: false
    property bool controlsShown: true
    property bool tracksOpen: false
    property bool episodesOpen: false
    readonly property var playing: app.playerPanel.current || ({})
    readonly property bool canPickEpisode: cinema && live && !app.playerBusy && playing.inLibrary === true && playing.kind !== 'movie'
    readonly property Item videoOverlay: !cinema ? null : episodesOpen ? episodePicker : tracksOpen ? trackPicker : null
    onCanPickEpisodeChanged: if (!canPickEpisode) episodesOpen = false
    onEpisodesOpenChanged: {
        if (episodesOpen) tracksOpen = false
        else if (cinema) cinemaInput.forceActiveFocus()
    }
    onTracksOpenChanged: {
        if (tracksOpen) episodesOpen = false
        else if (cinema && !episodesOpen) cinemaInput.forceActiveFocus()
    }
    readonly property bool live: app.page === 'player' && app.embeddedVideo
    readonly property Item videoTarget: !live || app.playerBusy || folders.visible ||
        !pages.item || pages.item.videoBlocked ? null : cinema ? stage : (pages.item.videoSlot ?? null)
    readonly property Item videoClip: cinema ? unobscured : pages
    readonly property Item transportDock: dock
    function setCinema(on) {
        if (cinema === on || (on && !live)) return
        if (on) {
            restoreMaximized = visibility === Window.Maximized
            cinema = true
            showFullScreen()
            cinemaInput.forceActiveFocus()
            controlsShown = true
        } else {
            tracksOpen = false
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
    onLiveChanged: syncCinema()
    Connections {
        target: app
        function onCountdownChanged() { win.syncCinema() }
        function onBusyChanged() { win.syncCinema() }
    }

    property bool sidebarExpanded: false
    readonly property bool compactSidebar: !sidebarExpanded || width < 1240
    readonly property int sideWidth: compactSidebar ? 72 : 268
    readonly property int sideGap: 20
    readonly property var pageComponent: {
        switch (app.page) {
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
        case 'history': return history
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
        enabled: !!app.countdown.seconds && !folders.visible && !bar.searchFocused
        onActivated: app.countdownAction(false)
    }
    Shortcut {
        sequence: 'Esc'
        enabled: !win.cinema && (!app.countdown.seconds || bar.searchFocused) && app.search.length > 0 && !app.playerBusy && !folders.visible
        onActivated: app.clearSearch()
    }

    Shortcut {
        sequence: 'Esc'
        enabled: win.cinema && !app.countdown.seconds
        onActivated: {
            if (win.episodesOpen) win.episodesOpen = false
            else if (win.tracksOpen) win.tracksOpen = false
            else win.setCinema(false)
        }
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
        enabled: win.live && !!win.videoTarget && (win.cinema || !bar.searchFocused)
        onActivated: win.setCinema(!win.cinema)
    }
    Shortcut {
        sequence: 'Space'
        autoRepeat: false
        enabled: win.live && !!win.videoTarget && (win.cinema || !bar.searchFocused)
        onActivated: app.togglePause()
    }

    function openLibraryFolders() { folders.open() }
    LibraryFolders { id: folders; objectName: 'libraryFolders' }

    Sidebar {
        id: side
        enabled: !app.playerBusy
        compact: win.compactSidebar
        expandable: win.width >= 1240
        onToggleRequested: win.sidebarExpanded = !win.sidebarExpanded
        width: win.sideWidth
        height: parent.height
    }

    ColumnLayout {
        enabled: !app.playerBusy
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

        Loader {
            id: pages
            Layout.fillWidth: true
            Layout.fillHeight: true
            sourceComponent: win.pageComponent
        }
    }

    // Длинные списки прокручиваются самостоятельно.
    component ScrollingPage: Flickable {
        id: scroller
        required property Component page
        function focusVideo() { content.item?.focusVideo() }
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
        visible: win.cinema
        Item {
            id: unobscured
            width: parent.width
            height: parent.height - (bottomBar.visible ? bottomBar.height : 0)
        }
        VideoGestures { id: cinemaInput; anchors.fill: parent }
        MouseArea {
            anchors.fill: parent
            visible: !!win.videoOverlay
            onClicked: { win.tracksOpen = false; win.episodesOpen = false }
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
        Rectangle {
            id: bottomBar
            objectName: 'cinemaBar'
            anchors.bottom: parent.bottom
            width: parent.width
            height: dock.implicitHeight + 12
            color: app.theme.colors.panel
            visible: win.controlsShown || !!win.videoOverlay
            MouseArea { anchors.fill: parent }
            ColumnLayout {
                id: dock
                anchors.centerIn: parent
                width: parent.width - 36
            }
        }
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
        visible: !!app.countdown.seconds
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
        app.shutdown()
    }

    Component { id: settingsPage; SettingsPage {} }
    Component { id: storage; StoragePage {} }
    Component { id: history; HistoryPage {} }
    Component { id: stats; ScrollingPage { page: Component { StatsPage {} } } }
    Component { id: home; ScrollingPage { page: Component { ContinuePage { onFoldersRequested: win.openLibraryFolders() } } } }
    Component { id: library; LibraryPage { onFoldersRequested: win.openLibraryFolders() } }
    Component { id: show; ShowPage {} }
    Component { id: player; ScrollingPage { page: Component { PlayerPage {} } } }
    Component { id: status; StatusPage {} }
}
