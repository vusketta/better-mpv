import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs as Dialogs
import QtQuick.Layouts
import 'theme.js' as T

ColumnLayout {
    id: page
    property int tab: 0
    property string pendingBackup: ''
    spacing: 16
    readonly property var sections: [
        [
            ['autoplay','Автопереход','Следующая серия через 8 секунд после окончания текущей.'],
            ['resume','Продолжать с места остановки','Если выключить, видео откроется с начала.'],
            ['rewind','Умное продолжение','Вернуться на несколько секунд назад при открытии видео.'],
            ['tracks','Запоминать дорожки','Выбор озвучки и субтитров для каждого сериала и фильма.'],
            ['custom','Свой стиль субтитров','При отключении возвращается оформление mpv.'],
            ['levels','Нормализация звука','Сглаживает перепады громкости. Ночной режим имеет приоритет.'],
            ['intro','Пропуск заставок','Настройка скрипта Intro Skip при следующем запуске mpv.']
        ],
        [
            ['autoScan','Автоматический поиск файлов','Проверять папки во время работы. Можно пересканировать вручную.'],
            ['movie','Поддержка фильмов','Сканировать папки фильмов и показывать их в библиотеке.'],
            ['online','Загружать данные TMDB','Новые запросы описаний и постеров. Загруженные данные сохранятся.'],
            ['probe','Определять разрешение видео','При фильтрации проверять файлы без меток через ffprobe.'],
            ['record','Записывать историю и статистику','При отключении новые сеансы не записываются. Старые остаются.'],
            ['progress','Сохранять позицию в центре','Отдельно от истории. Собственные файлы прогресса mpv не меняются.']
        ],
        [
            ['continuePage','Продолжить просмотр','Если скрыть раздел, приложение откроется в библиотеке.'],
            ['recent','Вкладка «Недавно добавлено»','Показывать или скрывать вкладку в боковом меню.'],
            ['history','Раздел «История»','Видимость раздела. Запись отключается во вкладке «Данные».'],
            ['stats','Раздел «Статистика»','Календарь, итоги и рейтинг по времени просмотра.'],
            ['storage','Хранилище','Размеры файлов и распределение места в библиотеке.'],
            ['filters','Фильтры','При скрытии активные условия сбрасываются.'],
            ['collections','Коллекции','Скрыть или вернуть подборки без потери их состава.'],
            ['marks','Ручные отметки','Кнопки изменения прогресса фильма, сериала, сезона и серии.'],
            ['series','Раздел «Сериалы»','Сериалы останутся во всей библиотеке.'],
            ['anime','Раздел «Аниме»','Аниме останется во всей библиотеке.'],
            ['shortcuts','Быстрые настройки плеера','Автопереход, стиль, отмотка и нормализация останутся в настройках.'],
            ['night','Кнопка «Ночной режим»','Только видимость кнопки. Горячие клавиши mpv не меняются.'],
            ['blur','Кнопка «Блюр»','Показывать управление размытием в плеере.'],
            ['sleep','Кнопка таймера сна','Скрытие кнопки не отменяет запущенный таймер.']
        ]
    ]
    Subtitles { id: editor }
    RowLayout {
        spacing: 8
        Repeater {
            model: ['Воспроизведение','Данные','Интерфейс','Тема']
            UiButton {
                required property int index
                required property string modelData
                objectName: 'settings-tab-' + index
                text: modelData; checked: page.tab === index
                onClicked: page.tab = index
            }
        }
        Item { Layout.fillWidth: true }
        UiButton { visible: page.tab === 0; glyph: 'subtitles'; text: 'Стиль субтитров'; onClicked: editor.open() }
    }
    Rectangle {
        visible: page.tab === 1
        Layout.fillWidth: true
        Layout.preferredHeight: backupCol.implicitHeight + 32
        radius: T.radius
        color: app.theme.colors.panel
        border.color: app.theme.colors.raised
        ColumnLayout {
            id: backupCol
            anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
            anchors.leftMargin: 18; anchors.rightMargin: 18
            spacing: 10
            Text {
                text: 'Резервная копия'
                color: app.theme.colors.ink
                font.family: T.family; font.pixelSize: 17; font.bold: true
            }
            Text {
                Layout.fillWidth: true
                text: 'Настройки, коллекции, отметки и история в локальном JSON-файле. Видеофайлы, кэш метаданных и ключи API не копируются.'
                color: app.theme.colors.muted
                font.family: T.family; font.pixelSize: 13
                wrapMode: Text.Wrap
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                UiButton { glyph: 'storage'; text: 'Экспортировать копию'; onClicked: exportPicker.open() }
                UiButton { glyph: 'history'; text: 'Восстановить из копии'; onClicked: importPicker.open() }
                Item { Layout.fillWidth: true }
            }
        }
    }
    ListView {
        id: list
        visible: page.tab !== 3
        Layout.fillWidth: true; Layout.fillHeight: true; clip: true
        model: page.tab < 3 ? page.sections[page.tab] : []
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar {}
        bottomMargin: 20; spacing: 3
        onModelChanged: positionViewAtBeginning()
        delegate: Button {
            id: row
            required property var modelData
            readonly property string key: modelData[0]
            readonly property bool on: key === 'autoplay' ? app.autoplay :
                key === 'rewind' ? app.rewindSeconds > 0 : !!app.features[key]
            width: list.width - 12; height: Math.max(72, contentItem.implicitHeight + 20)
            padding: 0; hoverEnabled: true
            enabled: key !== 'rewind' || app.features.resume
            opacity: enabled ? 1 : .45
            Accessible.name: modelData[1]
            Accessible.role: Accessible.CheckBox
            Accessible.checked: on
            onClicked: {
                if (key === 'autoplay') app.setAutoplay(!on)
                else if (key === 'rewind') app.setRewind(on ? 0 : 7)
                else app.setFeature(key, !on)
            }
            background: Rectangle {
                radius: 12; color: row.hovered ? app.theme.colors.raised : app.theme.colors.panelAlt
                border.color: row.visualFocus ? app.theme.colors.accent : 'transparent'
            }
            contentItem: RowLayout {
                spacing: 14
                ColumnLayout {
                    Layout.leftMargin: 20; Layout.fillWidth: true; Layout.minimumWidth: 0; spacing: 4
                    Text { text: row.modelData[1]; color: app.theme.colors.ink; font.family: T.family; font.pixelSize: 16; font.weight: Font.DemiBold }
                    Text {
                        Layout.fillWidth: true; wrapMode: Text.Wrap
                        text: row.modelData[2]; color: app.theme.colors.muted; font.family: T.family; font.pixelSize: 14
                    }
                }
                Row {
                    visible: row.key === 'rewind'
                    spacing: 3
                    Repeater {
                        model: row.key === 'rewind' ? [5,7,10,15] : []
                        UiButton {
                            required property int modelData
                            implicitWidth: 60; implicitHeight: 34; text: modelData + ' с'
                            checked: app.rewindSeconds === modelData
                            onClicked: app.setRewind(modelData)
                        }
                    }
                }
                Rectangle {
                    Layout.rightMargin: 22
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

    // Выбор темы оформления, как в OpenCode: карточки с живым превью.
    Flickable {
        id: themeView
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
                    text: 'Тема оформления'
                    color: app.theme.colors.ink
                    font.family: T.family; font.pixelSize: 21; font.weight: Font.DemiBold
                }
                Text {
                    Layout.fillWidth: true
                    text: 'Выберите тему — интерфейс, ночной пейзаж и графики обновятся сразу. Выбор сохраняется и действует при следующем запуске.'
                    color: app.theme.colors.muted
                    font.family: T.family; font.pixelSize: 14
                    wrapMode: Text.Wrap
                }
            }

            GridLayout {
                id: themeGrid
                Layout.fillWidth: true
                columns: themeView.width < 640 ? 1 : 2
                columnSpacing: 12
                rowSpacing: 12

                Repeater {
                    model: app.theme.themes
                    delegate: Button {
                        id: card
                        required property var modelData
                        readonly property bool active: app.theme.themeId === modelData.id
                        Layout.fillWidth: true
                        Layout.preferredHeight: 196
                        implicitHeight: 196
                        leftPadding: 14; rightPadding: 14; topPadding: 14; bottomPadding: 12
                        hoverEnabled: true
                        focusPolicy: Qt.StrongFocus
                        objectName: 'theme-' + modelData.id
                        Accessible.name: 'Тема ' + modelData.name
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
                                    text: card.modelData.name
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
                                            text: 'Выбрана'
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
                                text: card.modelData.description
                                color: app.theme.colors.muted
                                font.family: T.family; font.pixelSize: 13
                                wrapMode: Text.Wrap
                                maximumLineCount: 2
                                elide: Text.ElideRight
                            }
                        }
                    }
                }
            }
        }
    }
    Dialogs.FileDialog {
        id: exportPicker
        title: 'Сохранить резервную копию'
        fileMode: Dialogs.FileDialog.SaveFile
        nameFilters: ['Резервная копия BetterMPV (*.json)']
        defaultSuffix: 'json'
        onAccepted: app.exportBackup(selectedFile.toString())
    }
    Dialogs.FileDialog {
        id: importPicker
        title: 'Открыть резервную копию'
        fileMode: Dialogs.FileDialog.OpenFile
        nameFilters: ['Резервная копия BetterMPV (*.json)', 'Все файлы (*)']
        onAccepted: {
            page.pendingBackup = selectedFile.toString()
            confirm.open()
        }
    }
    Popup {
        id: confirm
        parent: Overlay.overlay; anchors.centerIn: parent; focus: true; modal: true
        width: 500; padding: 24
        background: Rectangle { color: app.theme.colors.panelAlt; radius: 22; border.color: app.theme.colors.raisedHover }
        Overlay.modal: Rectangle { color: app.theme.colors.overlay }
        contentItem: ColumnLayout {
            spacing: 16
            Text {
                Layout.fillWidth: true
                text: 'Восстановить резервную копию?'
                color: app.theme.colors.ink
                font.family: T.family; font.pixelSize: 22; font.bold: true
                wrapMode: Text.Wrap
            }
            Text {
                Layout.fillWidth: true
                text: 'Текущие настройки, коллекции, отметки и история будут заменены. Видеофайлы и ключи API не затрагиваются.'
                color: app.theme.colors.muted
                font.family: T.family; font.pixelSize: 15
                wrapMode: Text.Wrap
            }
            RowLayout {
                spacing: 10
                Item { Layout.fillWidth: true }
                UiButton { text: 'Отмена'; onClicked: confirm.close() }
                UiButton {
                    primary: true
                    text: 'Восстановить'
                    onClicked: {
                        if (app.importBackup(page.pendingBackup)) confirm.close()
                    }
                }
            }
        }
    }
}
