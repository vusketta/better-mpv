import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs as Dialogs
import QtQuick.Layouts
import 'theme.js' as T

ColumnLayout {
    id: page
    property int tab: 0
    readonly property var groups: ({
        autoplay: page.tr('Серии и продолжение просмотра'), tracks: page.tr('Звук и субтитры'),
        intro: page.tr('Заставки и спойлеры'),
        autoScan: page.tr('Библиотека и метаданные'), record: page.tr('История и прогресс'),
        continuePage: page.tr('Разделы меню'), filters: page.tr('Библиотека и подборки'),
        shortcuts: page.tr('Управление плеером')
    })
    function selectTab(index) {
        tab = index
        tabs.itemAt(index).forceActiveFocus(Qt.TabFocusReason)
    }
    property string pendingBackup: ''
    property string backupSummary: ''
    spacing: 10
    readonly property string lang: app.languageId
    function tr(source) { return app.translations[source] || source }
    readonly property var sections: {
        var _lang = page.lang
        return [
        [
            ['autoplay', page.tr('Автопереход'), page.tr('Следующая серия через 8 секунд после окончания текущей.')],
            ['resume', page.tr('Продолжать с места остановки'), page.tr('Если выключить, видео откроется с начала.')],
            ['rewind', page.tr('Умное продолжение'), page.tr('Вернуться на несколько секунд назад при открытии видео.')],
            ['tracks', page.tr('Запоминать дорожки'), page.tr('Выбор озвучки и субтитров для каждого сериала и фильма.')],
            ['custom', page.tr('Свой стиль субтитров'), page.tr('При отключении возвращается оформление mpv.')],
            ['levels', page.tr('Нормализация звука'), page.tr('Сглаживает перепады громкости. Ночной режим имеет приоритет.')],
            ['intro', page.tr('Пропуск заставок'), page.tr('Настройка скрипта Intro Skip при следующем запуске mpv.')],
            ['spoilers', page.tr('Защита от спойлеров'), page.tr('Скрывать кадры, названия и оценки непросмотренных серий.')]
        ],
        [
            ['autoScan', page.tr('Автоматический поиск файлов'), page.tr('Проверять папки во время работы. Можно пересканировать вручную.')],
            ['movie', page.tr('Поддержка фильмов'), page.tr('Сканировать папки фильмов и показывать их в библиотеке.')],
            ['online', page.tr('Загружать данные TMDB'), page.tr('Новые запросы описаний и постеров. Загруженные данные сохранятся.')],
            ['record', page.tr('Записывать историю и статистику'), page.tr('При отключении новые сеансы не записываются. Старые остаются.')],
            ['progress', page.tr('Сохранять позицию в центре'), page.tr('Отдельно от истории. Собственные файлы прогресса mpv не меняются.')]
        ],
        [
            ['continuePage', page.tr('Продолжить просмотр'), page.tr('Если скрыть раздел, приложение откроется в библиотеке.')],
            ['recent', page.tr('Вкладка «Недавно добавлено»'), page.tr('Показывать или скрывать вкладку в боковом меню.')],
            ['history', page.tr('Раздел «История»'), page.tr('Видимость раздела. Запись отключается во вкладке «Данные».')],
            ['stats', page.tr('Раздел «Статистика»'), page.tr('Календарь, итоги и рейтинг по времени просмотра.')],
            ['storage', page.tr('Хранилище'), page.tr('Размеры файлов и распределение места в библиотеке.')],
            ['series', page.tr('Раздел «Сериалы»'), page.tr('Сериалы останутся во всей библиотеке.')],
            ['anime', page.tr('Раздел «Аниме»'), page.tr('Аниме останется во всей библиотеке.')],
            ['filters', page.tr('Фильтры'), page.tr('При скрытии активные условия сбрасываются.')],
            ['collections', page.tr('Коллекции'), page.tr('Скрыть или вернуть подборки без потери их состава.')],
            ['marks', page.tr('Ручные отметки'), page.tr('Кнопки изменения прогресса фильма, сериала, сезона и серии.')],
            ['shortcuts', page.tr('Быстрые настройки плеера'), page.tr('Автопереход, стиль, отмотка и нормализация останутся в настройках.')],
            ['night', page.tr('Кнопка «Ночной режим»'), page.tr('Только видимость кнопки. Горячие клавиши mpv не меняются.')],
            ['blur', page.tr('Кнопка «Блюр»'), page.tr('Показывать управление размытием в плеере.')],
            ['sleep', page.tr('Кнопка таймера сна'), page.tr('Скрытие кнопки не отменяет запущенный таймер.')]
        ],
        [
            ['notifyRelease', page.tr('Выход серий'), page.tr('В момент эфира по AniList или после подтверждения выхода в TMDB.')],
            ['notifyMove', page.tr('Переносы дат'), page.tr('Когда у отслеживаемой серии меняется дата или время эфира.')],
            ['notifyFile', page.tr('Новые файлы'), page.tr('Когда сканирование находит новые фильмы или серии отслеживаемых тайтлов.')]
        ]
        ]
    }
    Subtitles { id: editor }
    RowLayout {
        spacing: 10
        UiIcon { glyph: 'language'; size: 20; color: app.theme.colors.accent; Layout.alignment: Qt.AlignVCenter }
        Text {
            text: page.tr('Язык приложения')
            color: app.theme.colors.ink
            font.family: T.family; font.pixelSize: 15; font.weight: Font.DemiBold
        }
        Repeater {
            model: [{ code: 'ru', name: 'Русский' }, { code: 'en', name: 'English' }]
            UiButton {
                required property var modelData
                objectName: 'language-' + modelData.code
                text: modelData.name
                checked: app.languageId === modelData.code
                implicitWidth: 112; implicitHeight: 36
                onClicked: app.setLanguage(modelData.code)
            }
        }
        Item { Layout.fillWidth: true }
        UiButton { visible: page.tab === 0; objectName: 'subtitle-style'; implicitHeight: 36; glyph: 'subtitles'; text: page.tr('Стиль субтитров'); onClicked: editor.open() }
    }
    RowLayout {
        spacing: 8
        Repeater {
            id: tabs
            model: 5
            UiButton {
                required property int index
                objectName: 'settings-tab-' + index
                text: page.tr(['Воспроизведение', 'Данные', 'Интерфейс', 'Оформление', 'Уведомления'][index])
                implicitHeight: 38
                flatStyle: true
                checked: page.tab === index
                Accessible.role: Accessible.PageTab
                Accessible.selected: checked
                Accessible.name: text
                Keys.onLeftPressed: page.selectTab((index + tabs.count - 1) % tabs.count)
                Keys.onRightPressed: page.selectTab((index + 1) % tabs.count)
                Keys.onDownPressed: {
                    if (list.visible) list.focusRow(0, 1)
                    else if (cards.count) cards.itemAt(0).forceActiveFocus(Qt.TabFocusReason)
                }
                Keys.onReturnPressed: page.selectTab(index)
                Keys.onEnterPressed: page.selectTab(index)
                onClicked: page.selectTab(index)
            }
        }
        Item { Layout.fillWidth: true }
    }
    RowLayout {
        visible: page.tab === 1
        Layout.fillWidth: true
        spacing: 8
        UiButton {
            objectName: 'settings-library-folders'
            glyph: 'folder_open'
            text: page.tr('Папки библиотеки')
            implicitHeight: 36
            onClicked: page.Window.window.openLibraryFolders()
        }
        Item { Layout.fillWidth: true }
    }
    RowLayout {
        visible: page.tab === 1
        Layout.fillWidth: true
        spacing: 8
        ColumnLayout {
            Layout.fillWidth: true
            spacing: 4
            Text {
                Layout.fillWidth: true
                text: page.tr('Источник поиска для скачивания')
                color: app.theme.colors.ink
                font.family: T.family
                font.pixelSize: 15
                font.bold: true
                wrapMode: Text.Wrap
            }
            Text {
                Layout.fillWidth: true
                text: page.tr('Используется, если для карточки не сохранена собственная ссылка.')
                color: app.theme.colors.muted
                font.family: T.family
                font.pixelSize: 13
                wrapMode: Text.Wrap
            }
        }
        Repeater {
            model: [{id: 'piratebay', label: 'The Pirate Bay'}, {id: 'rutracker', label: 'RuTracker'}]
            UiButton {
                required property var modelData
                objectName: 'download-source-' + modelData.id
                text: modelData.label
                checked: app.downloadSource === modelData.id
                onClicked: app.setDownloadSource(modelData.id)
            }
        }
    }
    RowLayout {
        visible: page.tab === 4
        Layout.fillWidth: true
        Text {
            Layout.fillWidth: true
            wrapMode: Text.Wrap
            text: page.tr('Уведомления Windows работают, пока открыт центр BetterMPV, в том числе в свёрнутом окне.') +
                  (notificationTest.enabled ? '' : ' ' + page.tr('Для проверки включите хотя бы один тип уведомлений ниже.'))
            color: app.theme.colors.ink2
            font.family: T.family; font.pixelSize: 15
        }
        UiButton {
            id: notificationTest
            objectName: 'testNotification'
            text: page.tr('Проверить уведомления')
            enabled: app.features.notifyRelease || app.features.notifyMove || app.features.notifyFile
            onClicked: app.testNotification()
        }
    }
    ListView {
        id: list
        objectName: 'settings-options'
        function focusRow(index, step) {
            while (index >= 0 && index < count) {
                if (model[index][0] !== 'rewind' || app.features.resume) {
                    currentIndex = index
                    positionViewAtIndex(index, ListView.Contain)
                    if (currentItem) currentItem.control.forceActiveFocus(Qt.TabFocusReason)
                    return
                }
                index += step
            }
            if (index < 0) page.selectTab(page.tab)
            else if (page.tab === 1) footerItem.focusExport()
        }
        visible: page.tab !== 3
        Layout.fillWidth: true; Layout.fillHeight: true; clip: true
        model: page.tab === 4 ? page.sections[3] : page.tab < 3 ? page.sections[page.tab] : []
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar {}
        bottomMargin: 20; spacing: 3
        onModelChanged: positionViewAtBeginning()
        footer: ColumnLayout {
            function focusExport() { exportButton.forceActiveFocus(Qt.TabFocusReason) }
            visible: page.tab === 1
            width: list.width - 12
            height: visible ? implicitHeight : 0
            spacing: 8
            Item { implicitHeight: 4 }
            Text {
                text: (app.translations['Резервная копия'] || 'Резервная копия')
                color: app.theme.colors.ink
                font.family: T.family; font.pixelSize: 16; font.weight: Font.DemiBold
            }
            Text {
                Layout.fillWidth: true
                text: (app.translations['Настройки, коллекции, отметки и история в локальном JSON-файле. Видеофайлы, кэш метаданных и ключи API не копируются.'] || 'Настройки, коллекции, отметки и история в локальном JSON-файле. Видеофайлы, кэш метаданных и ключи API не копируются.')
                color: app.theme.colors.muted
                font.family: T.family; font.pixelSize: 14
                wrapMode: Text.Wrap
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                UiButton {
                    id: exportButton
                    objectName: 'exportButton'
                    glyph: 'storage'
                    text: page.tr('Экспортировать копию')
                    onActiveFocusChanged: if (activeFocus) list.positionViewAtEnd()
                    Keys.onUpPressed: list.focusRow(list.count - 1, -1)
                    onClicked: exportPicker.open()
                }
                UiButton {
                    id: restoreButton
                    objectName: 'restoreButton'
                    glyph: 'history'
                    text: page.tr('Восстановить из копии')
                    onActiveFocusChanged: if (activeFocus) list.positionViewAtEnd()
                    Keys.onUpPressed: list.focusRow(list.count - 1, -1)
                    onClicked: importPicker.open()
                }
                Item { Layout.fillWidth: true }
            }
        }
        delegate: FocusScope {
            id: entry
            required property int index
            required property var modelData
            readonly property alias control: row
            width: list.width - 12
            height: row.y + row.height
            Text {
                id: heading
                visible: !!text
                width: parent.width
                text: page.groups[entry.modelData[0]] || ''
                topPadding: entry.index ? 10 : 0
                bottomPadding: 6
                leftPadding: 2
                wrapMode: Text.Wrap
                color: app.theme.colors.accent
                font.family: T.family
                font.pixelSize: 14
                font.weight: Font.DemiBold
            }
            Button {
                id: row
                y: heading.visible ? heading.height : 0
                focus: true
                readonly property int index: entry.index
                objectName: 'setting-' + key
                focusPolicy: Qt.StrongFocus
                Keys.onUpPressed: list.focusRow(index - 1, -1)
                Keys.onDownPressed: list.focusRow(index + 1, 1)
                Keys.onReturnPressed: click()
                Keys.onEnterPressed: click()
                onActiveFocusChanged: if (activeFocus) {
                    list.currentIndex = index
                    list.positionViewAtIndex(index, ListView.Contain)
                }
                readonly property var modelData: entry.modelData
                readonly property string key: modelData[0]
                readonly property bool on: key === 'autoplay' ? app.autoplay :
                    key === 'rewind' ? app.rewindSeconds > 0 : !!app.features[key]
                width: entry.width; height: Math.max(58, contentItem.implicitHeight + 14)
                padding: 0; hoverEnabled: true
                enabled: key !== 'rewind' || app.features.resume
                opacity: enabled ? 1 : .75
                Accessible.name: modelData[1]
                readonly property string hint: enabled ? modelData[2] :
                    page.tr('Сначала включите продолжение с места остановки.')
                Accessible.description: hint
                Accessible.role: Accessible.CheckBox
                Accessible.checked: on
                onClicked: {
                    if (key === 'autoplay') app.setAutoplay(!on)
                    else if (key === 'rewind') app.setRewind(on ? 0 : 7)
                    else app.setFeature(key, !on)
                }
                background: Rectangle {
                    radius: T.radius; color: row.hovered ? app.theme.colors.raised : app.theme.colors.panelAlt
                    border.width: 2
                    border.color: row.visualFocus ? app.theme.colors.accent : 'transparent'
                }
                contentItem: RowLayout {
                    spacing: 14
                    ColumnLayout {
                        Layout.leftMargin: 16; Layout.fillWidth: true; Layout.minimumWidth: 0; spacing: 4
                        Text { Layout.fillWidth: true; wrapMode: Text.Wrap; text: row.modelData[1]; color: app.theme.colors.ink; font.family: T.family; font.pixelSize: 16; font.weight: Font.DemiBold }
                        Text {
                            Layout.fillWidth: true; wrapMode: Text.Wrap
                            text: row.hint; color: app.theme.colors.muted; font.family: T.family; font.pixelSize: 14
                        }
                    }
                    Row {
                        visible: row.key === 'rewind'
                        spacing: 3
                        Repeater {
                            model: row.key === 'rewind' ? [5,7,10,15] : []
                            UiButton {
                                required property int modelData
                                implicitWidth: 60; implicitHeight: 34; text: modelData + (app.translations[' с'] || ' с')
                                checked: app.rewindSeconds === modelData
                                onClicked: app.setRewind(modelData)
                            }
                        }
                    }
                    Rectangle {
                        Layout.rightMargin: 16
                        width: 49; height: 28; radius: 14
                        color: row.on ? app.theme.colors.green : app.theme.colors.raisedHover
                        Rectangle {
                            width: 20; height: 20; radius: 10
                            y: 4; x: row.on ? 25 : 4
                            color: row.on ? app.theme.colors.bg : app.theme.colors.ink2
                        }
                    }
                }
            }
        }
    }

    Flickable {
        id: themeView
        function reveal(item) {
            const y = item.mapToItem(themeContent, 0, 0).y
            if (y < contentY) contentY = y
            else if (y + item.height > contentY + height) contentY = y + item.height - height
        }
        visible: page.tab === 3
        Layout.fillWidth: true
        Layout.fillHeight: true
        clip: true
        contentWidth: width
        contentHeight: themeContent.implicitHeight + 28
        flickableDirection: Flickable.VerticalFlick
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
        onVisibleChanged: if (visible) contentY = 0

        ColumnLayout {
            id: themeContent
            width: themeView.width - 12
            spacing: 16

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 4
                Text {
                    text: (app.translations['Тема оформления'] || 'Тема оформления')
                    color: app.theme.colors.ink
                    font.family: T.family; font.pixelSize: 21; font.weight: Font.DemiBold
                }
                Text {
                    Layout.fillWidth: true
                    text: (app.translations['Выберите тему — интерфейс, ночной пейзаж и графики обновятся сразу. Выбор сохраняется и действует при следующем запуске.'] || 'Выберите тему — интерфейс, ночной пейзаж и графики обновятся сразу. Выбор сохраняется и действует при следующем запуске.')
                    color: app.theme.colors.muted
                    font.family: T.family; font.pixelSize: 14
                    wrapMode: Text.Wrap
                }
            }

            GridLayout {
                id: themeGrid
                Layout.fillWidth: true
                columns: Math.max(1, Math.min(4, Math.floor(themeView.width / 300)))
                columnSpacing: 12
                rowSpacing: 12
                uniformCellWidths: true

                Repeater {
                    id: cards
                    model: app.theme.themes
                    delegate: Button {
                        id: card
                        required property int index
                        Keys.onUpPressed: {
                            if (index < themeGrid.columns) page.selectTab(3)
                            else cards.itemAt(index - themeGrid.columns).forceActiveFocus(Qt.TabFocusReason)
                        }
                        Keys.onDownPressed: {
                            if (index + themeGrid.columns < cards.count)
                                cards.itemAt(index + themeGrid.columns).forceActiveFocus(Qt.TabFocusReason)
                        }
                        Keys.onLeftPressed: if (index > 0) cards.itemAt(index - 1).forceActiveFocus(Qt.TabFocusReason)
                        Keys.onRightPressed: if (index + 1 < cards.count) cards.itemAt(index + 1).forceActiveFocus(Qt.TabFocusReason)
                        onActiveFocusChanged: if (activeFocus) themeView.reveal(card)
                        required property var modelData
                        readonly property bool active: app.theme.themeId === modelData.id
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        Layout.preferredWidth: 1
                        Layout.preferredHeight: 196
                        implicitHeight: 196
                        leftPadding: 14; rightPadding: 14; topPadding: 14; bottomPadding: 12
                        hoverEnabled: true
                        focusPolicy: Qt.StrongFocus
                        objectName: 'theme-' + modelData.id
                        Accessible.name: (app.translations['Тема '] || 'Тема ') + page.tr(modelData.name)
                        Accessible.role: Accessible.RadioButton
                        Accessible.checked: active
                        onClicked: app.setTheme(modelData.id)

                        background: Rectangle {
                            radius: 16
                            color: card.hovered ? app.theme.colors.raised : app.theme.colors.panelAlt
                            border.width: card.active || card.visualFocus ? 2 : 1
                            border.color: card.active || card.visualFocus ? app.theme.colors.accent : app.theme.colors.raised
                            Behavior on color { ColorAnimation { duration: T.speed } }
                        }

                        contentItem: ColumnLayout {
                            spacing: 10

                            // Миниатюра интерфейса в цветах темы.
                            Rectangle {
                                Layout.fillWidth: true
                                Layout.preferredHeight: 86
                                radius: 11
                                color: card.modelData.bg
                                clip: true
                                border.width: 1
                                border.color: card.modelData.raised

                                Rectangle {
                                    width: 56; height: parent.height
                                    color: card.modelData.side
                                    Column {
                                        x: 13; anchors.verticalCenter: parent.verticalCenter; spacing: 8
                                        Repeater {
                                            model: 4
                                            Rectangle {
                                                width: 30; height: 7; radius: 4
                                                color: index === 0 ? card.modelData.accent : card.modelData.raised
                                            }
                                        }
                                    }
                                }
                                Column {
                                    x: 72; y: 13; spacing: 6
                                    Rectangle { width: 72; height: 9; radius: 5; color: card.modelData.ink; opacity: 0.9 }
                                    Rectangle { width: 46; height: 6; radius: 3; color: card.modelData.muted }
                                }
                                Rectangle {
                                    x: 72; y: 41; width: 82; height: 34; radius: 7
                                    color: card.modelData.panel
                                    Rectangle { x: 8; y: 8; width: 24; height: 18; radius: 4; color: card.modelData.raised }
                                    Rectangle { x: 40; y: 8; width: 32; height: 5; radius: 2; color: card.modelData.ink; opacity: 0.85 }
                                    Rectangle { x: 40; y: 18; width: 22; height: 4; radius: 2; color: card.modelData.muted }
                                }
                                Rectangle {
                                    anchors.right: parent.right; anchors.rightMargin: 14; anchors.top: parent.top; anchors.topMargin: 14
                                    width: 76; height: 22; radius: 11
                                    color: card.modelData.accent
                                }
                                Row {
                                    anchors.right: parent.right; anchors.rightMargin: 14; anchors.bottom: parent.bottom; anchors.bottomMargin: 12
                                    spacing: 6
                                    Rectangle { width: 10; height: 10; radius: 5; color: card.modelData.gold; anchors.verticalCenter: parent.verticalCenter }
                                    Rectangle { width: 26; height: 6; radius: 3; color: card.modelData.muted; anchors.verticalCenter: parent.verticalCenter }
                                    Rectangle { width: 10; height: 10; radius: 5; color: card.modelData.green; anchors.verticalCenter: parent.verticalCenter }
                                }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                Layout.leftMargin: 2; Layout.rightMargin: 2
                                spacing: 8
                                Text {
                                    Layout.fillWidth: true
                                    text: page.tr(card.modelData.name)
                                    color: app.theme.colors.ink
                                    font.family: T.family; font.pixelSize: 16; font.weight: Font.DemiBold
                                    elide: Text.ElideRight
                                }
                                Rectangle {
                                    visible: card.active
                                    implicitWidth: activeRow.implicitWidth + 18
                                    implicitHeight: 26
                                    radius: 13
                                    color: app.theme.colors.tint
                                    border.color: app.theme.colors.accentBorder
                                    Row {
                                        id: activeRow
                                        anchors.centerIn: parent
                                        spacing: 4
                                        UiIcon { glyph: 'check'; size: 15; color: app.theme.colors.accent; anchors.verticalCenter: parent.verticalCenter }
                                        Text {
                                            text: (app.translations['Выбрана'] || 'Выбрана')
                                            color: app.theme.colors.accent
                                            font.family: T.family; font.pixelSize: 12; font.weight: Font.DemiBold
                                            anchors.verticalCenter: parent.verticalCenter
                                        }
                                    }
                                }
                            }
                            Text {
                                Layout.fillWidth: true
                                Layout.leftMargin: 2; Layout.rightMargin: 2; Layout.topMargin: -2
                                text: page.tr(card.modelData.description)
                                color: app.theme.colors.muted
                                font.family: T.family; font.pixelSize: 13
                                wrapMode: Text.Wrap
                                maximumLineCount: 2
                                elide: Text.ElideRight
                                HoverHandler { id: descriptionHover }
                                ToolTip.visible: truncated && descriptionHover.hovered
                                ToolTip.text: text
                            }
                        }
                    }
                }
            }
        }
    }
    Dialogs.FileDialog {
        id: exportPicker
        title: (app.translations['Сохранить резервную копию'] || 'Сохранить резервную копию')
        fileMode: Dialogs.FileDialog.SaveFile
        nameFilters: [(app.translations['Резервная копия BetterMPV (*.json)'] || 'Резервная копия BetterMPV (*.json)')]
        defaultSuffix: 'json'
        onAccepted: app.exportBackup(selectedFile.toString())
    }
    Dialogs.FileDialog {
        id: importPicker
        title: (app.translations['Открыть резервную копию'] || 'Открыть резервную копию')
        fileMode: Dialogs.FileDialog.OpenFile
        nameFilters: [(app.translations['Резервная копия BetterMPV (*.json)'] || 'Резервная копия BetterMPV (*.json)'), (app.translations['Все файлы (*)'] || 'Все файлы (*)')]
        onAccepted: {
            page.pendingBackup = selectedFile.toString()
            page.backupSummary = app.previewBackup(page.pendingBackup)
            if (page.backupSummary.length) confirm.open()
        }
    }
    Popup {
        id: confirm
        onOpened: cancelRestore.forceActiveFocus()
        parent: Overlay.overlay; anchors.centerIn: parent; focus: true; modal: true
        width: 500; padding: 24
        background: Rectangle { color: app.theme.colors.panelAlt; radius: 22; border.color: app.theme.colors.raisedHover }
        Overlay.modal: Rectangle { color: app.theme.colors.overlay }
        contentItem: ColumnLayout {
            spacing: 16
            Text {
                Layout.fillWidth: true
                text: (app.translations['Восстановить резервную копию?'] || 'Восстановить резервную копию?')
                color: app.theme.colors.ink
                font.family: T.family; font.pixelSize: 22; font.bold: true
                wrapMode: Text.Wrap
            }
            Text {
                Layout.fillWidth: true
                text: page.backupSummary + '\n\n' + (app.translations['Перед заменой текущие данные сохранятся в папке backups рядом с журналом просмотра.'] || 'Перед заменой текущие данные сохранятся в папке backups рядом с журналом просмотра.') + '\n' + (app.translations['Текущие настройки, коллекции, отметки и история будут заменены. Видеофайлы и ключи API не затрагиваются.'] || 'Текущие настройки, коллекции, отметки и история будут заменены. Видеофайлы и ключи API не затрагиваются.')
                color: app.theme.colors.muted
                font.family: T.family; font.pixelSize: 15
                wrapMode: Text.Wrap
            }
            RowLayout {
                spacing: 10
                Item { Layout.fillWidth: true }
                UiButton { id: cancelRestore; text: (app.translations['Отмена'] || 'Отмена'); onClicked: confirm.close() }
                UiButton {
                    primary: true
                    text: (app.translations['Восстановить'] || 'Восстановить')
                    onClicked: {
                        if (app.importBackup(page.pendingBackup)) confirm.close()
                    }
                }
            }
        }
    }
}
