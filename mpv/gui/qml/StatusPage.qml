import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import 'theme.js' as T

ListView {
    id: page

    readonly property var st: app.statusOverview
    readonly property var lib: st.library || ({})
    readonly property var meta: st.meta || ({})
    readonly property var intro: st.intro_skip || ({})
    readonly property var info: st.app || ({})
    readonly property var providers: st.providers || []
    readonly property int entryCount: intro.entriesCount || 0
    readonly property var roots: lib.roots || []

    readonly property var stats: [
        { label: (app.translations['Сериалы'] || 'Сериалы'), value: String(lib.seriesCount !== undefined ? lib.seriesCount : 0) },
        { label: (app.translations['Фильмы'] || 'Фильмы'), value: String(lib.movieCount || 0) },
        { label: (app.translations['Аниме'] || 'Аниме'), value: String(lib.animeCount !== undefined ? lib.animeCount : 0) },
        { label: (app.translations['Серии'] || 'Серии'), value: String(lib.episodeCount !== undefined ? lib.episodeCount : 0) },
        { label: (app.translations['В Intro Skip'] || 'В Intro Skip'), value: String(intro.entriesCount !== undefined ? intro.entriesCount : 0) }
    ]

    function toneColor(kind) {
        if (kind === 'ok') return app.theme.colors.green
        if (kind === 'warn') return app.theme.colors.accent
        if (kind === 'bad') return app.theme.colors.danger
        return app.theme.colors.muted
    }

    function checksSummary() {
        let anyChecked = false
        let allOk = true
        for (let i = 0; i < page.providers.length; i++) {
            if (page.providers[i].checked) anyChecked = true
            if (!page.providers[i].ok) allOk = false
        }
        if (!anyChecked) return (app.translations['API не проверен'] || 'API не проверен')
        let text = allOk ? (app.translations['Все API доступны'] || 'Все API доступны') : (app.translations['Проверка завершена — есть замечания'] || 'Проверка завершена — есть замечания')
        if (page.st.checksCheckedText) text += ' · ' + page.st.checksCheckedText
        return text
    }

    function checksColor() {
        let anyChecked = false
        for (let i = 0; i < page.providers.length; i++) {
            if (page.providers[i].checked) anyChecked = true
        }
        if (!anyChecked) return app.theme.colors.muted
        return page.st.providersAllOk ? app.theme.colors.green : app.theme.colors.accent
    }

    function metaSummary() {
        let parts = []
        if (page.meta.metadataText) parts.push(String(page.meta.metadataText))
        if (page.meta.imagesText) parts.push(String(page.meta.imagesText))
        if (Number(page.meta.pending || 0) > 0) parts.push((app.translations['ожидают: '] || 'ожидают: ') + String(page.meta.pendingText || page.meta.pending))
        return parts.join(' · ')
    }

    function appSummary() {
        let engine = String(page.info.engine || 'PySide6 · Qt Quick')
        return 'BetterMPV v' + app.version + ' · ' + engine
    }

    clip: true
    reuseItems: true
    boundsBehavior: Flickable.StopAtBounds
    bottomMargin: 42
    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded; width: 7 }
    model: entryCount
    // Небольшой запас строк без незавершённых делегатов при быстрой смене страниц.
    cacheBuffer: 0
    displayMarginBeginning: 64
    displayMarginEnd: displayMarginBeginning
    spacing: 14

    function entryAt(index, overview) { return app.introEntry(index) }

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
        spacing: 14
        // ================= 4 компактные карточки =================
        RowLayout {
            Layout.fillWidth: true
            spacing: 14

            Repeater {
                model: page.stats.length

                Rectangle {
                    required property int index
                    readonly property var modelData: page.stats[index] || ({})
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    implicitHeight: 105
                    radius: T.radiusLg
                    color: app.theme.colors.panel

                    Text {
                        textFormat: Text.PlainText
                        x: 18
                        y: 16
                        text: modelData.label
                        color: app.theme.colors.muted
                        font.family: T.family
                        font.pixelSize: 15
                        font.weight: Font.DemiBold
                    }
                    Text {
                        textFormat: Text.PlainText
                        x: 18
                        y: 43
                        text: modelData.value
                        color: app.theme.colors.accent
                        font.family: T.family
                        font.pixelSize: 31
                        font.weight: Font.Bold
                        font.letterSpacing: -0.6
                    }
                }
            }
        }

        // ================= Действия и сводка API =================
        RowLayout {
            Layout.fillWidth: true
            Layout.topMargin: 2
            spacing: 12

            UiButton {
                spinning: app.checksBusy
                glyph: app.checksBusy ? 'autorenew' : 'cloud'
                text: app.checksBusy ? (app.translations['Проверяю…'] || 'Проверяю…') : (app.translations['Проверить API'] || 'Проверить API')
                enabled: !app.checksBusy
                onClicked: app.checkApis()
            }
            Text {
                textFormat: Text.PlainText
                Layout.fillWidth: true
                Layout.alignment: Qt.AlignVCenter
                text: page.checksSummary()
                color: page.checksColor()
                font.family: T.family
                font.pixelSize: 14
                font.weight: Font.DemiBold
                elide: Text.ElideRight
                maximumLineCount: 1
            }
            UiButton {
                primary: true
                spinning: app.rescanBusy
                glyph: app.rescanBusy ? 'autorenew' : 'refresh'
                text: app.rescanBusy ? (app.translations['Сканирую…'] || 'Сканирую…') : (app.translations['Пересканировать'] || 'Пересканировать')
                enabled: !app.rescanBusy
                onClicked: app.rescan()
            }
        }

        // ================= Строки проверки API =================
        ColumnLayout {
            visible: page.providers.length > 0
            Layout.fillWidth: true
            spacing: 6

            Repeater {
                model: page.providers.length

                Rectangle {
                    required property int index
                    readonly property var modelData: page.providers[index] || ({})
                    Layout.fillWidth: true
                    implicitHeight: 50
                    radius: 8
                    color: app.theme.colors.panel

                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 16
                        anchors.rightMargin: 12
                        spacing: 10

                        Rectangle {
                            Layout.preferredWidth: 8
                            Layout.preferredHeight: 8
                            Layout.alignment: Qt.AlignVCenter
                            radius: 4
                            color: page.toneColor(modelData.dot || '')
                        }
                        Text {
                            textFormat: Text.PlainText
                            Layout.preferredWidth: 104
                            Layout.alignment: Qt.AlignVCenter
                            text: modelData.name || ''
                            color: app.theme.colors.ink
                            font.family: T.family
                            font.pixelSize: 15
                            font.weight: Font.DemiBold
                            elide: Text.ElideRight
                        }
                        Text {
                            textFormat: Text.PlainText
                            Layout.fillWidth: true
                            Layout.alignment: Qt.AlignVCenter
                            text: modelData.detailText || ''
                            color: app.theme.colors.muted
                            font.family: T.family
                            font.pixelSize: 13
                            elide: Text.ElideRight
                            maximumLineCount: 1
                        }
                        Text {
                            textFormat: Text.PlainText
                            visible: (modelData.latencyText || '').length > 0
                            Layout.alignment: Qt.AlignVCenter
                            text: modelData.latencyText || ''
                            color: app.theme.colors.muted
                            font.family: T.family
                            font.pixelSize: 13
                        }
                        Tag {
                            Layout.alignment: Qt.AlignVCenter
                            Layout.maximumWidth: Math.min(240, page.width * 0.28)
                            text: modelData.label || ''
                            ink: page.toneColor(modelData.badgeClass || modelData.dot || '')
                        }
                    }
                }
            }
        }

        // ================= Кэш Intro Skip =================
        Text {
            textFormat: Text.PlainText
            Layout.fillWidth: true
            Layout.topMargin: 4
            text: (app.translations['Кэш Intro Skip'] || 'Кэш Intro Skip')
            color: app.theme.colors.ink
            font.family: T.family
            font.pixelSize: 22
            font.weight: Font.Bold
            font.letterSpacing: -0.4
        }

        // Шапка таблицы
        Rectangle {
            visible: page.entryCount > 0
            Layout.fillWidth: true
            implicitHeight: 38
            radius: 8
            color: app.theme.colors.raised

            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 16
                anchors.rightMargin: 16
                spacing: 14

                Text { Layout.preferredWidth: 100; Layout.alignment: Qt.AlignVCenter; text: (app.translations['ИСТОЧНИК'] || 'ИСТОЧНИК'); color: app.theme.colors.muted; font.family: T.family; font.pixelSize: 11; font.weight: Font.DemiBold; font.letterSpacing: 1.1 }
                Text { Layout.preferredWidth: 76; Layout.alignment: Qt.AlignVCenter; text: (app.translations['ЭПИЗОД'] || 'ЭПИЗОД'); color: app.theme.colors.muted; font.family: T.family; font.pixelSize: 11; font.weight: Font.DemiBold; font.letterSpacing: 1.1 }
                Text { Layout.preferredWidth: 104; Layout.alignment: Qt.AlignVCenter; text: (app.translations['СТАТУС'] || 'СТАТУС'); color: app.theme.colors.muted; font.family: T.family; font.pixelSize: 11; font.weight: Font.DemiBold; font.letterSpacing: 1.1 }
                Text { Layout.fillWidth: true; Layout.alignment: Qt.AlignVCenter; text: (app.translations['ИНТЕРВАЛЫ'] || 'ИНТЕРВАЛЫ'); color: app.theme.colors.muted; font.family: T.family; font.pixelSize: 11; font.weight: Font.DemiBold; font.letterSpacing: 1.1 }
                Text { Layout.preferredWidth: 96; Layout.alignment: Qt.AlignVCenter; horizontalAlignment: Text.AlignRight; text: (app.translations['ОБНОВЛЕНО'] || 'ОБНОВЛЕНО'); color: app.theme.colors.muted; font.family: T.family; font.pixelSize: 11; font.weight: Font.DemiBold; font.letterSpacing: 1.1 }
            }
        }
        Item { Layout.preferredHeight: 0 }
    }

    delegate: Rectangle {
        required property int index
        readonly property var modelData: page.entryAt(index, page.st)
        width: page.width
        implicitHeight: 43
        radius: 8
        color: app.theme.colors.panel

        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 16
            anchors.rightMargin: 16
            spacing: 14

            Text {
                textFormat: Text.PlainText
                Layout.preferredWidth: 100
                Layout.alignment: Qt.AlignVCenter
                text: modelData.source || ''
                color: modelData.sourceIsAniSkip ? app.theme.colors.accent : app.theme.colors.info
                font.family: T.family
                font.pixelSize: 13
                font.weight: Font.DemiBold
                elide: Text.ElideRight
            }
            Text {
                textFormat: Text.PlainText
                Layout.preferredWidth: 76
                Layout.alignment: Qt.AlignVCenter
                text: modelData.label || ''
                color: app.theme.colors.ink
                font.family: T.family
                font.pixelSize: 15
                font.weight: Font.DemiBold
                elide: Text.ElideRight
            }
            Text {
                textFormat: Text.PlainText
                Layout.preferredWidth: 104
                Layout.alignment: Qt.AlignVCenter
                text: modelData.statusLabel || ''
                color: modelData.found ? app.theme.colors.green : app.theme.colors.muted
                font.family: T.family
                font.pixelSize: 13
                font.weight: Font.DemiBold
                elide: Text.ElideRight
            }
            Text {
                textFormat: Text.PlainText
                Layout.fillWidth: true
                Layout.alignment: Qt.AlignVCenter
                text: modelData.intervalsText || '—'
                color: modelData.found ? app.theme.colors.ink2 : app.theme.colors.faint
                font.family: T.family
                font.pixelSize: 14
                elide: Text.ElideRight
                maximumLineCount: 1
            }
            Text {
                textFormat: Text.PlainText
                Layout.preferredWidth: 96
                Layout.alignment: Qt.AlignVCenter
                horizontalAlignment: Text.AlignRight
                text: modelData.updatedText || '—'
                color: app.theme.colors.muted
                font.family: T.family
                font.pixelSize: 13
                elide: Text.ElideRight
            }
        }
    }

    footer: ColumnLayout {
        width: page.width
        spacing: 14
        Item { visible: page.entryCount > 0; Layout.preferredHeight: 0 }
        // Пустой кэш
        Rectangle {
            visible: page.entryCount === 0
            Layout.fillWidth: true
            implicitHeight: 72
            radius: 8
            color: app.theme.colors.panel

            Text {
                textFormat: Text.PlainText
                anchors.centerIn: parent
                width: parent.width - 40
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
                text: (app.translations['Кэш пуст. Intro Skip заполнит его при первом просмотре серии с известным ID.'] || 'Кэш пуст. Intro Skip заполнит его при первом просмотре серии с известным ID.')
                color: app.theme.colors.muted
                font.family: T.family
                font.pixelSize: 14
            }
        }

        // Кнопки очистки кэшей
        RowLayout {
            Layout.fillWidth: true
            spacing: 10

            UiButton {
                glyph: 'delete_outline'
                text: app.cacheBusy === 'intro_skip' ? (app.translations['Очищаю…'] || 'Очищаю…') : (app.translations['Очистить Intro Skip'] || 'Очистить Intro Skip')
                enabled: !app.cacheBusy && (!!page.intro.exists || Number(page.intro.entriesCount || 0) > 0)
                onClicked: app.clearCache('intro_skip')
            }
            UiButton {
                glyph: 'delete_outline'
                text: app.cacheBusy === 'posters' ? (app.translations['Очищаю…'] || 'Очищаю…') : (app.translations['Очистить постеры'] || 'Очистить постеры')
                enabled: !app.cacheBusy && (Number(page.meta.metadataEntries || 0) > 0 || Number(page.meta.imageFiles || 0) > 0)
                onClicked: app.clearCache('posters')
            }
            Item { Layout.fillWidth: true }
            Text {
                textFormat: Text.PlainText
                Layout.alignment: Qt.AlignVCenter
                text: (page.intro.modeLabel || '').replace('auto', (app.translations['Автоматически'] || 'Автоматически')).replace('prompt', (app.translations['По запросу'] || 'По запросу'))
                color: app.theme.colors.muted
                font.family: T.family
                font.pixelSize: 13
                elide: Text.ElideRight
            }
        }

        // ================= Хранилище и метаданные =================
        RowLayout {
            Layout.fillWidth: true
            Layout.topMargin: 4
            Text {
                Layout.fillWidth: true
                text: (app.translations['Хранилище и метаданные'] || 'Хранилище и метаданные')
                color: app.theme.colors.ink
                font.family: T.family
                font.pixelSize: 22
                font.weight: Font.Bold
                font.letterSpacing: -0.4
            }
            UiButton {
                text: (app.translations['Изменить папки'] || 'Изменить папки')
                glyph: 'folder_open'
                onClicked: page.Window.window.openLibraryFolders()
            }
        }

        Rectangle {
            Layout.fillWidth: true
            radius: T.radiusLg
            color: app.theme.colors.panel
            implicitHeight: infoCol.implicitHeight + 32

            ColumnLayout {
                id: infoCol
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.leftMargin: 16
                anchors.rightMargin: 16
                anchors.topMargin: 16
                spacing: 9

                // Папки библиотеки
                Repeater {
                    model: page.roots.length

                    RowLayout {
                        required property int index
                        readonly property var modelData: page.roots[index] || ({})
                        Layout.fillWidth: true
                        spacing: 8

                        UiIcon { glyph: 'folder'; size: 17; color: app.theme.colors.muted; Layout.alignment: Qt.AlignVCenter }
                        Text {
                            textFormat: Text.PlainText
                            Layout.fillWidth: true
                            Layout.alignment: Qt.AlignVCenter
                            text: modelData.path || ''
                            color: app.theme.colors.ink2
                            font.family: T.family
                            font.pixelSize: 14
                            elide: Text.ElideMiddle
                        }
                        Tag {
                            Layout.alignment: Qt.AlignVCenter
                            text: modelData.exists ? (app.translations['найдено'] || 'найдено') : (app.translations['нет папки'] || 'нет папки')
                            ink: modelData.exists ? app.theme.colors.green : app.theme.colors.danger
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    Text {
                        textFormat: Text.PlainText
                        Layout.fillWidth: true
                        Layout.alignment: Qt.AlignVCenter
                        text: (page.lib.progressText || '').replace((app.translations['источник: none'] || 'источник: none'), (app.translations['история пуста'] || 'история пуста')).replace('watch_progress', (app.translations['история просмотра'] || 'история просмотра')).replace('legacy', (app.translations['старая история'] || 'старая история'))
                        color: app.theme.colors.muted
                        font.family: T.family
                        font.pixelSize: 13
                        elide: Text.ElideRight
                    }
                    Text {
                        textFormat: Text.PlainText
                        Layout.alignment: Qt.AlignVCenter
                        text: page.lib.scannedText || ''
                        color: app.theme.colors.faint
                        font.family: T.family
                        font.pixelSize: 12
                    }
                }

                Rectangle { Layout.fillWidth: true; height: 1; color: app.theme.colors.raised }

                // TMDB
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    UiIcon { glyph: 'image'; size: 17; color: app.theme.colors.muted; Layout.alignment: Qt.AlignVCenter }
                    Text { Layout.alignment: Qt.AlignVCenter; text: app.translations['Кэш TMDB'] || 'Кэш TMDB'; color: app.theme.colors.ink; font.family: T.family; font.pixelSize: 14; font.weight: Font.DemiBold }
                    Text {
                        textFormat: Text.PlainText
                        Layout.fillWidth: true
                        Layout.alignment: Qt.AlignVCenter
                        text: page.metaSummary()
                        color: app.theme.colors.muted
                        font.family: T.family
                        font.pixelSize: 13
                        elide: Text.ElideRight
                    }

                }
                Text {
                    textFormat: Text.PlainText
                    Layout.fillWidth: true
                    text: page.meta.cacheDir || ''
                    color: app.theme.colors.faint
                    font.family: T.family
                    font.pixelSize: 12
                    elide: Text.ElideMiddle
                }

                Rectangle { Layout.fillWidth: true; height: 1; color: app.theme.colors.raised }

                // Приложение
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    UiIcon { glyph: 'desktop_windows'; size: 17; color: app.theme.colors.muted; Layout.alignment: Qt.AlignVCenter }
                    Text {
                        textFormat: Text.PlainText
                        Layout.fillWidth: true
                        Layout.alignment: Qt.AlignVCenter
                        objectName: "installedVersion"
                        text: page.appSummary()
                        color: app.theme.colors.ink2
                        font.family: T.family
                        font.pixelSize: 14
                        font.weight: Font.DemiBold
                        elide: Text.ElideRight
                    }
                    Text {
                        textFormat: Text.PlainText
                        Layout.alignment: Qt.AlignVCenter
                        text: (page.info.uptimeText || '') + ' · PID ' + String(page.info.pid || '')
                        color: app.theme.colors.muted
                        font.family: T.family
                        font.pixelSize: 13
                    }
                    Tag {
                        Layout.alignment: Qt.AlignVCenter
                        text: page.st.player ? ((page.st.player.label || (app.translations['mpv не запущен'] || 'mpv не запущен')).replace('idle', (app.translations['без файла'] || 'без файла'))) : (app.translations['mpv не запущен'] || 'mpv не запущен')
                        ink: page.st.player && page.st.player.ok ? app.theme.colors.green : app.theme.colors.muted
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    Text {
                        Layout.fillWidth: true
                        text: app.translations['Размер программы'] || 'Размер программы'
                        color: app.theme.colors.muted
                        font.family: T.family
                        font.pixelSize: 14
                    }
                    Text {
                        objectName: "programSize"
                        text: page.info.programSizeText || '—'
                        color: app.theme.colors.ink
                        font.family: T.family
                        font.pixelSize: 15
                        font.weight: Font.DemiBold
                    }
                }
                Text {
                    Layout.fillWidth: true
                    text: app.translations['Файлы программы и собственная среда Python, без кэша и личных данных.'] || 'Файлы программы и собственная среда Python, без кэша и личных данных.'
                    color: app.theme.colors.faint
                    font.family: T.family
                    font.pixelSize: 12
                    wrapMode: Text.WordWrap
                }
                Text {
                    textFormat: Text.PlainText
                    Layout.fillWidth: true
                    text: (app.translations['Конфигурация mpv: '] || 'Конфигурация mpv: ') + (page.info.configDir || '') + (app.translations['\nСостояние: '] || '\nСостояние: ') + (page.info.stateDir || '')
                    color: app.theme.colors.faint
                    font.family: T.family
                    font.pixelSize: 12
                    lineHeight: 1.25
                    wrapMode: Text.WrapAnywhere
                }
            }
        }

        // Provider credit is separate from connectivity/status information.
        Rectangle { Layout.fillWidth: true; height: 1; color: app.theme.colors.raised }
        ColumnLayout {
            Layout.fillWidth: true
            Layout.leftMargin: 8
            Layout.rightMargin: 8
            spacing: 9

            Text {
                Layout.fillWidth: true
                text: app.translations['О программе и источники данных'] || 'О программе и источники данных'
                color: app.theme.colors.ink
                font.family: T.family
                font.pixelSize: 16
                font.weight: Font.DemiBold
                wrapMode: Text.Wrap
            }
            Image {
                objectName: "tmdbCreditLogo"
                readonly property bool creditLogoReady: status === Image.Ready
                Layout.preferredWidth: 130
                Layout.preferredHeight: 18
                source: "media/tmdb-blue-short.svg"
                fillMode: Image.PreserveAspectFit
                Accessible.name: "The Movie Database (TMDB)"
            }
            Text {
                objectName: "tmdbCreditNotice"
                Layout.fillWidth: true
                textFormat: Text.PlainText
                text: "This product uses the TMDB API but is not endorsed or certified by TMDB."
                font.family: T.family
                font.pixelSize: 13
                color: app.theme.colors.ink2
                wrapMode: Text.WordWrap
            }

        }

        // ================= Примечание =================
        RowLayout {
            Layout.fillWidth: true
            Layout.topMargin: 2
            Layout.bottomMargin: 4
            spacing: 9

            UiIcon { glyph: 'info'; size: 18; color: app.theme.colors.info; Layout.alignment: Qt.AlignTop }
            Text {
                textFormat: Text.PlainText
                Layout.fillWidth: true
                text: page.st.note || ''
                color: app.theme.colors.muted
                font.family: T.family
                font.pixelSize: 13
                lineHeight: 1.3
                wrapMode: Text.WrapAnywhere
            }
        }
    }
}
