import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

ColumnLayout {
    id: page

    readonly property var p: app.playerPanel
    readonly property var clock: app.playerTime
    readonly property string pState: p.playerState || 'stopped'
    readonly property var cur: p.current || null
    readonly property bool playing: pState === 'playing' && cur !== null
    readonly property var best: !playing && app.features.continuePage && app.counts.continue > 0 ? app.latestCard : null
    readonly property string bestShortTitle: {
        if (!best) return ''
        let t = String(best.displayTitle || best.folder || '')
        return t.length > 24 ? t.slice(0, 23) + '…' : t
    }

    readonly property var thumb: app.thumbnailPreview || ({})
    readonly property string thumbUrl: thumb && thumb.ok && thumb.url ? String(thumb.url) : ''
    readonly property real thumbTime: thumb && thumb.time !== undefined ? Number(thumb.time) || 0 : 0
    property real previewTime: 0
    property real previewX: 0
    property int previewToken: 0
    property bool previewWaiting: false
    property bool seekHovered: false
    property bool seekPressed: false
    property bool settingsOpen: false
    readonly property bool previewActive: page.playing && (page.seekHovered || page.seekPressed) && Number(page.p.duration) > 0
    readonly property bool previewFresh: page.previewActive && page.thumbUrl.length > 0 && Math.abs(page.thumbTime - page.previewTime) <= 2.5
    readonly property var host: Window.window
    readonly property bool expanded: !!host && host.cinema
    readonly property Item videoSlot: video
    function focusVideo() { gestures.forceActiveFocus() }
    readonly property bool videoFocused: gestures.activeFocus
    readonly property bool videoBlocked: subtitleEditor.visible
    readonly property var trMap: app.translations
    function tr(source) { return trMap[source] || source }

    function fmtClock(sec) { return T.time(sec) }

    function ratingHint(cur) {
        if (!cur || !cur.hasRating) return ''
        let votes = Number(cur.ratingVotes) || 0
        let suffix = votes > 0 ? ' · ' + votes + ' ' + page.tr(T.plural(votes, 'голос', 'голоса', 'голосов')) : ''
        let source = String(cur.ratingSource || 'TMDB')
        let label = source === 'IMDb' ? page.tr('Рейтинг IMDb (OMDb)') : page.tr('Рейтинг ') + source
        return label + ' · ' + String(cur.ratingText || '') + suffix
    }

    function standbyActions() {
        let actions = []
        if (best) actions.push({ label: page.tr('Продолжить: ') + bestShortTitle, glyph: 'play_arrow', primary: true, action: 'play' })
        if (pState === 'idle') actions.push({ label: page.tr('Закрыть mpv'), glyph: 'close', action: 'quit' })
        else if (pState === 'stopped') actions.push({ label: page.tr('Запустить mpv'), glyph: 'live_tv', primary: !best, action: 'launch' })
        if (!best) actions.push({ label: page.tr('Открыть библиотеку'), glyph: 'video_library', action: 'library' })
        return actions
    }

    function audioOptions() {
        let list = []
        let tracks = (page.p && page.p.audioTracks) ? page.p.audioTracks : []
        for (let i = 0; i < tracks.length; i++) {
            let t = tracks[i]
            list.push({
                value: String(t.id),
                label: String(t.langLabel || '—') + ' · ' + String(t.name || (page.tr('Дорожка ') + (i + 1))),
                selected: !!t.selected
            })
        }
        return list
    }

    function subOptions() {
        let list = [{ value: 'no', label: page.tr('Выкл'), selected: !(page.p && page.p.subsAnySelected) }]
        let tracks = (page.p && page.p.subTracks) ? page.p.subTracks : []
        for (let i = 0; i < tracks.length; i++) {
            let t = tracks[i]
            list.push({
                value: String(t.id),
                label: String(t.langLabel || '—') + ' · ' + String(t.name || (page.tr('Субтитры ') + (i + 1))),
                selected: !!t.selected
            })
        }
        return list
    }

    function footInfo() {
        let parts = [page.tr('mpv PID ') + (page.p.pid || '—'), page.p.connected ? page.tr('IPC подключён') : page.tr('нет связи')]
        if (Number(page.p.playlistCount) > 1)
            parts.push(page.tr('плейлист ') + (Number(page.p.playlistPos) + 1) + '/' + page.p.playlistCount)
        return parts.join(' · ')
    }

    function syncSliders() {
        if (seekSlider && !seekSlider.pressed) {
            let maxValue = Math.max(0, Number(page.p.duration) || 0)
            seekSlider.value = Math.max(0, Math.min(Number(page.clock.position) || 0, maxValue))
        }
        if (volumeSlider && !volumeSlider.pressed) {
            volumeSlider.value = Math.max(0, Number(page.p.volumeInt) || 0)
        }
    }

    function previewAt(x) {
        if (!page.playing) return
        let maxValue = Math.max(0, Number(page.p.duration) || 0)
        if (maxValue <= 0) return
        page.previewX = Math.max(0, Math.min(seekWrap.width, x))
        let ratio = (x - seekSlider.leftPadding) / Math.max(1, seekSlider.availableWidth)
        ratio = Math.max(0, Math.min(1, ratio))
        page.previewTime = ratio * maxValue
        if (!page.previewWaiting && previewTimer)
            previewTimer.restart()
    }

    function requestPreviewNow() {
        if (!page.previewActive || page.previewWaiting) return
        if (page.previewToken > 0 && Number(page.thumb.token || 0) === page.previewToken &&
                Math.abs(page.thumbTime - page.previewTime) < 0.35)
            return
        let token = app.requestThumbnail(page.previewTime)
        if (token > 0) {
            page.previewToken = token
            page.previewWaiting = true
        }
    }

    function handlePreviewResult() {
        if (!page.previewWaiting) return
        if (Number(page.thumb.token || 0) !== page.previewToken) return
        page.previewWaiting = false
        if (page.previewActive && Math.abs(page.thumbTime - page.previewTime) >= 0.35)
            previewTimer.restart()
    }

    function stopPreview() {
        if (previewTimer) previewTimer.stop()
        let hadRequest = page.previewWaiting || page.previewToken > 0
        page.previewWaiting = false
        page.previewToken = 0
        if (hadRequest) app.cancelThumbnail()
    }

    spacing: Window.height < 760 ? 10 : 18

    Component.onCompleted: syncSliders()

    onClockChanged: syncSliders()
    onPChanged: syncSliders()
    onPlayingChanged: { if (!page.playing) page.stopPreview() }
    onVisibleChanged: { if (!page.visible) page.stopPreview() }
    Connections {
        target: app
        function onSlidersReset() { page.syncSliders() }
        function onThumbnailPreviewChanged() { page.handlePreviewResult() }
    }
    Timer {
        id: previewTimer
        interval: 70
        repeat: false
        onTriggered: page.requestPreviewNow()
    }

    // ------------------------------------------------------------------
    // Состояния «mpv не запущен» / «idle»
    // ------------------------------------------------------------------
    EmptyState {
        visible: !page.playing
        Layout.fillWidth: true
        Layout.topMargin: 30
        iconName: page.pState === 'idle' ? 'info' : 'live_tv'
        title: page.pState === 'idle' ? page.tr('mpv запущен, но файл не открыт') : page.tr('mpv ещё не запущен')
        text: page.pState === 'idle'
              ? page.tr('Выберите видео в библиотеке или продолжите последнюю — управление появится сразу после загрузки файла.')
              : page.tr('Откройте видео из библиотеки. Здесь появятся видео, перемотка и выбор дорожек.')
        actions: page.standbyActions()
        hint: page.pState === 'stopped' ? page.tr('Если установлены скрипты BetterMPV, нажмите F9 в окне mpv, чтобы подключить плеер.') : ''
        onActionTriggered: function (action) {
            if (action === 'play' && page.best) app.playShow(page.best.id)
            else if (action === 'launch') app.launchPlayer()
            else if (action === 'quit') app.quitMpv()
            else if (action === 'library') app.navigate('library')
        }
    }

    // ------------------------------------------------------------------
    // Карточка «Сейчас в плеере»
    // ------------------------------------------------------------------
    Rectangle {
        visible: page.playing
        Layout.fillWidth: true
        color: app.theme.colors.panel
        radius: T.radiusXl
        implicitHeight: nowCol.implicitHeight + (app.embeddedVideo ? 18 : 40)

        ColumnLayout {
            id: nowCol
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.leftMargin: 20
            anchors.rightMargin: 20
            anchors.topMargin: app.embeddedVideo ? 0 : 20
            spacing: app.embeddedVideo ? 8 : 14

            Rectangle {
                id: video
                objectName: 'videoSlot'
                visible: app.embeddedVideo
                color: 'black'
                Layout.alignment: Qt.AlignHCenter
                Layout.preferredWidth: Math.min(nowCol.width, Math.max(160, Window.height - (page.host && page.host.tracksOpen && !page.expanded ? 455 : 306)) * 16 / 9)
                Layout.preferredHeight: Math.round(Layout.preferredWidth * 9 / 16)
                VideoGestures { id: gestures; anchors.fill: parent }
            }

            TransportBar {
                parent: page.expanded ? page.host.transportDock : nowCol
                Layout.fillWidth: true
                panel: page.p
                clock: page.clock
                playing: page.playing
                visible: app.embeddedVideo || page.expanded
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 18

                Poster {
                    visible: !app.embeddedVideo && path.length > 0
                    Layout.preferredWidth: Window.height < 760 ? 196 : 250
                    Layout.preferredHeight: Window.height < 760 ? 102 : 128
                    Layout.alignment: Qt.AlignVCenter
                    path: page.cur ? String(page.cur.stillUrl || page.cur.backdropUrl || page.cur.posterUrl || '') : ''
                    title: page.cur ? String(page.cur.showTitle || page.cur.filename || '') : ''
                    imageRadius: 10
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.alignment: Qt.AlignVCenter
                    spacing: 4

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8

                        Text {
                            textFormat: Text.PlainText
                            Layout.alignment: Qt.AlignVCenter
                            text: page.p.paused ? page.tr('ПАУЗА') : page.tr('ВОСПРОИЗВОДИТСЯ')
                            color: app.theme.colors.accent
                            font.family: T.family
                            font.pixelSize: 13
                            font.weight: Font.Bold
                            font.letterSpacing: 1.4
                        }
                        Tag {
                            id: playerRating
                            visible: !!(page.cur && page.cur.hasRating)
                            Layout.alignment: Qt.AlignVCenter
                            glyph: 'star'
                            text: page.cur ? String(page.cur.ratingText || '') : ''
                            ink: app.theme.colors.gold
                            Accessible.name: visible
                                ? ((page.cur && page.cur.ratingSource === 'IMDb' ? page.tr('Рейтинг IMDb ') : page.tr('Рейтинг TMDB ')) + text)
                                : ''
                            HoverHandler { id: playerRatingHover }
                            ToolTip.visible: playerRatingHover.hovered && visible
                            ToolTip.delay: 450
                            ToolTip.text: page.ratingHint(page.cur)
                        }
                        Item { Layout.fillWidth: true }
                    }
                    Text {
                        textFormat: Text.PlainText
                        Layout.fillWidth: true
                        text: page.cur ? String(page.cur.showTitle || page.cur.filename || page.tr('Видео')) : page.tr('Видео')
                        color: app.theme.colors.ink
                        font.family: T.family
                        font.pixelSize: app.embeddedVideo ? 20 : 26
                        font.weight: Font.Bold
                        font.letterSpacing: -0.5
                        elide: Text.ElideRight
                        maximumLineCount: app.embeddedVideo ? 1 : 2
                        wrapMode: Text.Wrap
                    }
                    Text {
                        textFormat: Text.PlainText
                        Layout.fillWidth: true
                        text: page.cur ? (String(page.cur.subtitle || '') || [page.cur.label, page.cur.filename || page.cur.path].filter(Boolean).join(' · ')) : ''
                        color: app.theme.colors.muted
                        font.family: T.family
                        font.pixelSize: 16
                        elide: Text.ElideMiddle
                        maximumLineCount: 1
                    }
                }
                UiButton {
                    visible: app.embeddedVideo && !!page.cur && page.cur.inLibrary && page.cur.kind !== 'movie'
                    objectName: 'player-show-episodes'
                    text: page.tr('Все серии')
                    glyph: 'playlist_play'
                    onClicked: app.openCurrentShow()
                }
                UiButton {
                    visible: app.embeddedVideo
                    objectName: 'player-show-tracks'
                    text: page.tr('Аудио и субтитры')
                    glyph: 'subtitles'
                    checked: !!page.host && page.host.tracksOpen
                    onClicked: page.host.tracksOpen = !page.host.tracksOpen
                }
            }

            TrackPicker {
                objectName: 'embeddedTrackPicker'
                visible: app.embeddedVideo && !!page.host && page.host.tracksOpen && !page.expanded
                Layout.alignment: Qt.AlignHCenter
            }

            UiButton {
                objectName: 'external-picture'
                visible: !app.embeddedVideo && page.playing && !!page.p.pictureSupported
                glyph: 'tune'
                text: page.tr('Изображение')
                checked: !!page.host && page.host.pictureOpen
                enabled: !app.playerBusy
                onClicked: page.host.pictureOpen = !page.host.pictureOpen
            }

            // Таймлайн
            RowLayout {
                Layout.fillWidth: true
                visible: !app.embeddedVideo
                spacing: 12

                Text {
                    textFormat: Text.PlainText
                    Layout.preferredWidth: Math.max(52, implicitWidth)
                    text: seekSlider.dragging ? page.fmtClock(seekSlider.value) : (page.clock.positionText || '0:00')
                    color: app.theme.colors.ink
                    font.family: T.family
                    font.pixelSize: 14
                    font.weight: Font.DemiBold
                }

                Item {
                    id: seekWrap
                    Layout.fillWidth: true
                    Layout.preferredHeight: 28
                    Layout.alignment: Qt.AlignVCenter

                    Slider {
                        id: seekSlider
                        objectName: "seekSlider"
                        anchors.fill: parent
                        from: 0
                        to: page.p.duration > 0 ? Number(page.p.duration) : 1
                        onToChanged: page.syncSliders()
                        stepSize: 0.1
                        enabled: Number(page.p.duration) > 0
                        property bool dragging: false
                        property string dragPath: ''
                        leftPadding: 0
                        rightPadding: 0
                        topPadding: 8
                        bottomPadding: 8
                        onPressedChanged: {
                            if (pressed) {
                                dragPath = page.cur ? page.cur.path : ''
                                dragging = true
                                page.seekPressed = true
                                page.previewAt(seekHover.hovered ? seekHover.point.position.x
                                    : seekSlider.leftPadding + seekSlider.visualPosition * seekSlider.availableWidth)
                            } else {
                                dragging = false
                                page.seekPressed = false
                                if (page.playing && page.cur.path === dragPath && !app.playerBusy && enabled)
                                    app.seek(value)
                                else
                                    page.syncSliders()
                                if (page.seekHovered) page.previewAt(seekHover.point.position.x)
                                else page.stopPreview()
                            }
                        }
                        onValueChanged: {
                            if (pressed && page.playing && Number(page.p.duration) > 0) {
                                let span = Math.max(0.0001, to - from)
                                let ratio = Math.max(0, Math.min(1, (value - from) / span))
                                page.previewAt(seekSlider.leftPadding + ratio * seekSlider.availableWidth)
                            }
                        }
                        background: Rectangle {
                            x: seekSlider.leftPadding
                            y: seekSlider.topPadding + seekSlider.availableHeight / 2 - height / 2
                            width: seekSlider.availableWidth
                            height: 5
                            radius: 2.5
                            color: app.theme.colors.raised

                            Rectangle {
                                width: Math.max(0, Math.min(1, seekSlider.visualPosition)) * parent.width
                                height: parent.height
                                radius: 2.5
                                color: app.theme.colors.accent
                            }
                        }
                        handle: Rectangle {
                            x: seekSlider.leftPadding + seekSlider.visualPosition * (seekSlider.availableWidth - width)
                            y: seekSlider.topPadding + seekSlider.availableHeight / 2 - height / 2
                            width: 16; height: 16; radius: 8
                            color: app.theme.colors.ink
                            border.width: 0
                            scale: seekSlider.pressed ? 1.15 : 1.0
                            Behavior on scale { NumberAnimation { duration: T.speed } }
                        }
                    }

                    HoverHandler {
                        id: seekHover
                        onHoveredChanged: {
                            page.seekHovered = hovered
                            if (hovered)
                                page.previewAt(point.position.x)
                            else if (!seekSlider.pressed)
                                page.stopPreview()
                        }
                        onPointChanged: {
                            if (hovered && !seekSlider.pressed)
                                page.previewAt(point.position.x)
                        }
                    }

                    Rectangle {
                        id: previewCard
                        objectName: "seekPreview"
                        visible: page.previewActive
                        z: 40
                        width: 176
                        height: 99
                        radius: 10
                        color: app.theme.colors.panel
                        border.width: 1
                        border.color: app.theme.colors.raised
                        y: -height - 12
                        x: Math.max(0, Math.min(seekWrap.width - width, page.previewX - width / 2))

                        Rectangle {
                            anchors.fill: parent
                            anchors.margins: 2
                            radius: 8
                            clip: true
                            color: app.theme.colors.panelAlt

                            Image {
                                id: previewImage
                                objectName: "seekPreviewImage"
                                anchors.fill: parent
                                source: page.previewFresh ? page.thumbUrl : ''
                                fillMode: Image.PreserveAspectCrop
                                asynchronous: false
                                cache: false
                                smooth: true
                                visible: status === Image.Ready
                            }
                            UiIcon {
                                visible: !previewImage.visible
                                anchors.centerIn: parent
                                glyph: 'image'
                                size: 26
                                color: app.theme.colors.muted
                            }
                            Rectangle {
                                anchors.left: parent.left
                                anchors.bottom: parent.bottom
                                anchors.margins: 6
                                radius: 5
                                color: T.alpha(app.theme.colors.bg, 0.70)
                                width: previewTimeLabel.implicitWidth + 12
                                height: previewTimeLabel.implicitHeight + 6
                                Text {
                                    id: previewTimeLabel
                                    anchors.centerIn: parent
                                    text: page.fmtClock(page.previewTime)
                                    color: app.theme.colors.ink
                                    font.family: T.family
                                    font.pixelSize: 13
                                    font.weight: Font.DemiBold
                                }
                            }
                        }
                    }
                }

                Text {
                    textFormat: Text.PlainText
                    Layout.preferredWidth: Math.max(52, implicitWidth)
                    horizontalAlignment: Text.AlignRight
                    text: page.p.duration > 0 ? page.p.durationText : '—'
                    color: app.theme.colors.muted
                    font.family: T.family
                    font.pixelSize: 14
                }
            }

            // Транспорт и громкость
            RowLayout {
                Layout.fillWidth: true
                visible: !app.embeddedVideo
                spacing: 10

                IconButton {
                    glyph: 'replay_10'
                    hint: page.tr('Назад на 10 с')
                    onClicked: app.seekBy(-10)
                }
                CircleButton {
                    glyph: page.p.paused ? 'play_arrow' : 'pause'
                    hint: page.p.paused ? page.tr('Продолжить') : page.tr('Пауза')
                    onClicked: app.togglePause()
                }
                IconButton {
                    glyph: 'forward_10'
                    hint: page.tr('Вперёд на 10 с')
                    onClicked: app.seekBy(10)
                }
                IconButton {
                    visible: !page.cur || page.cur.kind !== 'movie'
                    glyph: 'skip_next'
                    hint: page.p.nextLabel ? page.tr('Следующая серия · ') + page.p.nextLabel : page.tr('Следующая серия')
                    enabled: !!page.p.nextAvailable
                    onClicked: app.nextEpisode()
                }

                Item { Layout.fillWidth: true }
                SpeedControl { rate: Number(page.p.speed) || 1; enabled: page.playing && !app.playerBusy }

                IconButton {
                    glyph: page.p.mute ? 'volume_off' : 'volume_up'
                    hint: page.p.mute ? page.tr('Включить звук') : page.tr('Выключить звук')
                    flatStyle: true
                    onClicked: app.toggleMute()
                }
                Slider {
                    id: volumeSlider
                    Layout.preferredWidth: 118
                    Layout.preferredHeight: 26
                    from: 0
                    to: Math.max(100, Number(page.p.volumeInt) || 0)
                    onToChanged: page.syncSliders()
                    stepSize: 1
                    leftPadding: 0
                    rightPadding: 0
                    topPadding: 8
                    bottomPadding: 8
                    onPressedChanged: {
                        if (!pressed && page.playing && !app.playerBusy) app.setVolume(value)
                    }
                    background: Rectangle {
                        x: volumeSlider.leftPadding
                        y: volumeSlider.topPadding + volumeSlider.availableHeight / 2 - height / 2
                        width: volumeSlider.availableWidth
                        height: 5
                        radius: 2.5
                        color: app.theme.colors.raised

                        Rectangle {
                            width: Math.max(0, Math.min(1, volumeSlider.visualPosition)) * parent.width
                            height: parent.height
                            radius: 2.5
                            color: app.theme.colors.accent
                        }
                    }
                    handle: Rectangle {
                        x: volumeSlider.leftPadding + volumeSlider.visualPosition * (volumeSlider.availableWidth - width)
                        y: volumeSlider.topPadding + volumeSlider.availableHeight / 2 - height / 2
                        width: 14; height: 14; radius: 7
                        color: app.theme.colors.ink
                    }
                }
                Text {
                    textFormat: Text.PlainText
                    Layout.preferredWidth: 44
                    horizontalAlignment: Text.AlignRight
                    text: volumeSlider.pressed ? Math.round(volumeSlider.value) + '%' : (page.p.volumeText || '0%')
                    color: app.theme.colors.ink
                    font.family: T.family
                    font.pixelSize: 14
                    font.weight: Font.DemiBold
                }
            }
        }
    }

    ColumnLayout {
        visible: page.playing
        Layout.fillWidth: true
        spacing: 8

        UiButton {
            glyph: page.settingsOpen ? 'expand_less' : 'tune'
            text: page.settingsOpen ? page.tr('Скрыть настройки') : page.tr('Настройки и действия')
            checked: page.settingsOpen
            onClicked: page.settingsOpen = !page.settingsOpen
        }

        ColumnLayout {
            visible: page.settingsOpen
            Layout.fillWidth: true
            spacing: 8

            RowLayout {
                visible: app.features.shortcuts && (!page.cur || page.cur.kind !== "movie")
                Layout.fillWidth: true
                UiButton {
                    glyph: app.autoplay ? 'check_circle' : 'radio_button_unchecked'
                    text: page.tr('Автопереход')
                    checked: app.autoplay
                    onClicked: app.setAutoplay(!app.autoplay)
                }
                Text {
                    Layout.fillWidth: true
                    font.family: T.family
                    color: app.theme.colors.muted
                    font.pixelSize: 14
                    text: app.autoplay ? page.tr('После серии — 8 секунд на отмену. Таймер сна отключает переход.') : page.tr('Плеер остановится после серии.')
                    wrapMode: Text.Wrap
                }
                UiButton {
                    visible: app.features.tracks && !!(page.cur && page.cur.showId)
                    flatStyle: true
                    text: page.tr('Сбросить выбор дорожек')
                    onClicked: app.forgetTracks(page.cur.showId)
                }
            }

            RowLayout {
                visible: app.features.shortcuts || app.features.resume
                Layout.fillWidth: true
                UiButton {
                    visible: app.features.shortcuts
                    glyph: 'subtitles'
                    text: page.tr('Стиль субтитров')
                    onClicked: subtitleEditor.open()
                }
                Subtitles { id: subtitleEditor }
                Text {
                    visible: app.features.resume
                    text: page.tr('При продолжении вернуться на')
                    font.family: T.family
                    color: app.theme.colors.muted
                    font.pixelSize: 14
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignRight
                }
                Repeater {
                    model: app.features.resume ? [0,5,7,10,15] : []
                    UiButton {
                        required property int modelData
                        text: modelData ? modelData + page.tr(' с') : page.tr('Выкл.')
                        implicitWidth: modelData ? 59 : 76
                        implicitHeight: 36
                        checked: app.rewindSeconds === modelData
                        onClicked: app.setRewind(modelData)
                    }
                }
            }

            Text {
                Layout.fillWidth: true
                text: page.footInfo()
                color: app.theme.colors.muted
                font.family: T.family
                font.pixelSize: 13
                elide: Text.ElideLeft
            }

            Flow {
                Layout.fillWidth: true
                spacing: 8
                UiButton {
                    visible: !!(page.cur && page.cur.showId)
                    glyph: 'tv'
                    text: page.cur && page.cur.kind === 'movie' ? page.tr('К фильму') : page.tr('К сериалу')
                    onClicked: app.openCurrentShow()
                }
                UiButton {
                    glyph: 'close'
                    text: page.tr('Закрыть mpv')
                    onClicked: app.quitMpv()
                }
            }
        }
    }

    // ------------------------------------------------------------------
    // Дорожки
    // ------------------------------------------------------------------
    RowLayout {
        visible: page.playing && !app.embeddedVideo
        Layout.fillWidth: true
        spacing: 18

        TrackRow {
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            Layout.alignment: Qt.AlignTop
            Layout.fillHeight: true
            title: page.tr('Аудио')
            options: page.audioOptions()
            emptyText: page.tr('Аудиодорожки не найдены')
            onPicked: function (value) { app.selectAudio(Number(value)) }
        }

        TrackRow {
            Layout.fillWidth: true
            Layout.preferredWidth: 1
            Layout.alignment: Qt.AlignTop
            title: page.tr('Субтитры')
            options: page.subOptions()
            actionGlyph: page.p.subVisibility ? 'subtitles' : 'subtitles_off'
            actionHint: page.p.subVisibility ? page.tr('Скрыть субтитры') : page.tr('Показать субтитры')
            actionChecked: !!page.p.subVisibility
            actionEnabled: (page.p.subTracks || []).length > 0
            emptyText: page.tr('Дорожек субтитров нет')
            onPicked: function (value) { app.selectSubtitle(String(value)) }
            onActionClicked: app.toggleSubtitles()
        }
    }

    // ------------------------------------------------------------------
    // Быстрые действия
    // ------------------------------------------------------------------
    RowLayout {
        visible: page.playing && (app.features.blur || app.features.night || app.features.shortcuts || app.features.sleep ||
                                  page.p.blurOn || page.p.nightOn || page.p.levelsOn || page.p.sleepActive)
        Layout.fillWidth: true
        spacing: 8

        UiButton {
            visible: app.features.blur || !!page.p.blurOn
            glyph: 'blur_on'
            text: page.p.blurOn ? page.tr('Блюр · вкл') : page.tr('Блюр')
            checked: !!page.p.blurOn
            onClicked: app.playerAction('blur')
        }
        UiButton {
            visible: app.features.night || !!page.p.nightOn
            glyph: 'mode_night'
            text: page.p.nightOn ? page.tr('Ночной режим · вкл') : page.tr('Ночной режим')
            checked: !!page.p.nightOn
            enabled: !page.p.levelsOn
            ToolTip.visible: hovered
            ToolTip.text: page.tr('Ночной режим и нормализация работают по отдельности')
            onClicked: app.playerAction('night')
        }
        UiButton {
            visible: app.features.shortcuts || page.p.levelsOn
            glyph: 'graphic_eq'
            text: page.tr('Нормализация')
            checked: !!page.p.levelsOn
            enabled: !page.p.nightOn && (!!page.p.levelsOn || !!(page.p.audioTracks && page.p.audioTracks.length))
            ToolTip.visible: hovered
            ToolTip.text: page.tr('Выравнивает тихие и громкие фрагменты. Используйте отдельно от ночного режима.')
            onClicked: app.normalizeAudio(!page.p.levelsOn)
        }
        UiButton {
            visible: app.features.sleep || !!page.p.sleepActive
            glyph: 'timer'
            text: page.p.sleepActive ? page.tr('Сон-таймер · ') + page.p.sleepText : page.tr('Сон-таймер')
            checked: !!page.p.sleepActive
            onClicked: app.playerAction('sleep')
        }
    }

    // ------------------------------------------------------------------
    // Intro Skip
    // ------------------------------------------------------------------
    Rectangle {
        visible: page.playing && app.features.intro && (!page.cur || page.cur.kind !== "movie") && !!page.p.skipActive
        Layout.fillWidth: true
        implicitHeight: 56
        radius: 12
        color: page.p.skipActive ? app.theme.colors.tint : app.theme.colors.panel

        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 16
            anchors.rightMargin: 12
            spacing: 10

            UiIcon {
                glyph: 'skip_next'
                size: 20
                color: page.p.skipActive ? app.theme.colors.accent : app.theme.colors.muted
            }
            Text {
                textFormat: Text.PlainText
                Layout.fillWidth: true
                text: page.tr('Intro Skip · ') + (page.p.skipText || page.tr('Найден фрагмент — пропустить?'))
                color: page.p.skipActive ? app.theme.colors.ink : app.theme.colors.muted
                font.family: T.family
                font.pixelSize: 15
                font.weight: page.p.skipActive ? Font.DemiBold : Font.Normal
                elide: Text.ElideRight
                maximumLineCount: 1
            }
            UiButton {
                visible: !!page.p.skipActive
                primary: true
                glyph: 'skip_next'
                text: page.tr('Пропустить')
                onClicked: app.skipAccept()
            }
            UiButton {
                visible: !!page.p.skipActive
                text: page.tr('Оставить')
                onClicked: app.skipCancel()
            }
        }
    }

}
