import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

ColumnLayout {
    id: page
    readonly property var report: app.storage
    readonly property var inks: app.theme.chartInks
    property string expanded: ''
    property bool byQuality: false
    readonly property var breakdown: byQuality ? report.qualities : report.groups
    spacing: 14
    component Copy: Text {
        font.family: T.family; color: app.theme.colors.ink; font.pixelSize: 15
        textFormat: Text.PlainText; elide: Text.ElideRight
    }
    Rectangle {
        Layout.fillWidth: true
        implicitHeight: summary.implicitHeight + 28
        color: app.theme.colors.panel; radius: T.radiusLg; border.color: app.theme.colors.line
        ColumnLayout {
            id: summary
            anchors.fill: parent; anchors.margins: 14; spacing: 10
            RowLayout {
                ColumnLayout {
                    Copy { text: page.report.total; font.family: T.display; font.pixelSize: 32; font.weight: Font.Bold }
                    Copy {
                        text: (app.translations['Видеофайлов: '] || 'Видеофайлов: ') + page.report.files + (page.report.unavailable ? (app.translations['   ·   Размер неизвестен: '] || '   ·   Размер неизвестен: ') + page.report.unavailable : '')
                        color: app.theme.colors.muted
                    }
                }
                Item { Layout.fillWidth: true }
                UiButton { text: (app.translations['По разделам'] || 'По разделам'); checked: !page.byQuality; onClicked: page.byQuality = false }
                UiButton { text: (app.translations['По разрешению'] || 'По разрешению'); checked: page.byQuality; onClicked: page.byQuality = true }
            }
            Rectangle {
                Layout.fillWidth: true; height: 12; radius: 8; color: app.theme.colors.track
                Row {
                    anchors.fill: parent
                    Repeater {
                        model: page.breakdown
                        Rectangle {
                            required property int index
                            required property var modelData
                            width: parent.width * modelData.fraction
                            height: 12; radius: Math.min(7, width/2)
                            color: page.inks[index % page.inks.length]; border.width: 1; border.color: app.theme.colors.bg
                        }
                    }
                }
            }
            Flow {
                Layout.fillWidth: true; spacing: 18
                Repeater {
                    model: page.breakdown
                    Row {
                        required property int index
                        required property var modelData
                        spacing: 8
                        Rectangle { anchors.verticalCenter: parent.verticalCenter; width: 11; height: 11; radius: 6; color: page.inks[index % page.inks.length] }
                        Copy { text: modelData.label; color: app.theme.colors.muted }
                        Copy { text: modelData.amount; font.weight: Font.DemiBold }
                    }
                }
            }
            Copy {
                visible: page.byQuality; color: app.theme.colors.muted; font.pixelSize: 13
                text: (app.translations['Разрешение по меткам в названиях файлов и папок'] || 'Разрешение по меткам в названиях файлов и папок')
            }
        }
    }
    Copy {
        text: list.count ? (app.translations['Больше всего места'] || 'Больше всего места') : (app.translations['Добавьте папку с видео в библиотеку'] || 'Добавьте папку с видео в библиотеку')
        font.pixelSize: 20; font.weight: Font.DemiBold
    }
    RowLayout {
        Layout.fillWidth: true; Layout.fillHeight: true; spacing: 8
        ListView {
            id: list
            Layout.fillWidth: true; Layout.fillHeight: true
            model: page.report.rows
            cacheBuffer: 0; reuseItems: true; clip: true; spacing: 3; bottomMargin: 24
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar {}
            delegate: Rectangle {
                id: item
                required property var modelData
                readonly property bool opened: page.expanded === modelData.key
                width: list.width - 10; height: contents.implicitHeight + 20
                radius: T.radiusLg; color: app.theme.colors.panel
                ColumnLayout {
                    id: contents
                    x: 14; y: 10; width: parent.width - 28; spacing: 10
                    RowLayout {
                        spacing: 6
                        Poster {
                            Layout.preferredWidth: list.width < 690 ? 68 : 96; Layout.preferredHeight: 54
                            path: item.modelData.poster; imageRadius: 6
                            UiIcon { visible: !parent.path; anchors.centerIn: parent; glyph: 'movie'; color: app.theme.colors.muted }
                        }
                        ColumnLayout {
                            Layout.fillWidth: true; Layout.minimumWidth: 0
                            Copy { Layout.fillWidth: true; text: item.modelData.title; font.pixelSize: 17; font.weight: Font.DemiBold }
                            Copy {
                                Layout.fillWidth: true; color: app.theme.colors.muted; font.pixelSize: 13
                                text: item.modelData.kind === 'movie' ? (app.translations['Фильм'] || 'Фильм') : item.modelData.label + (app.translations['   ·   Файлов: '] || '   ·   Файлов: ') + item.modelData.count
                            }
                        }
                        Rectangle {
                            visible: list.width > 760; Layout.preferredWidth: list.width * .14; height: 7; radius: 4; color: app.theme.colors.raised
                            Rectangle { width: parent.width * item.modelData.fraction; height: 7; radius: 4; color: app.theme.colors.accent }
                        }
                        Copy { Layout.preferredWidth: 86; horizontalAlignment: Text.AlignRight; text: item.modelData.amount; font.weight: Font.Bold }
                        IconButton {
                            glyph: item.opened ? 'expand_less' : 'expand_more'; flatStyle: true
                            opacity: item.modelData.seasons.length ? 1 : 0
                            enabled: !!item.modelData.seasons.length; hint: (app.translations['Размер по сезонам'] || 'Размер по сезонам')
                            onClicked: page.expanded = item.opened ? '' : item.modelData.key
                        }
                        IconButton {
                            objectName: 'delete-' + item.modelData.key
                            glyph: 'delete_outline'; ink: app.theme.colors.danger; flatStyle: true
                            hint: (app.translations['Удалить с устройства · '] || 'Удалить с устройства · ') + item.modelData.title
                            enabled: !app.rescanBusy && !app.playerBusy
                            onClicked: {
                                removal.selection = app.prepareDeletion(item.modelData.key)
                                if (removal.selection.token) removal.open()
                            }
                        }
                        IconButton { glyph: 'chevron_right'; hint: (app.translations['Открыть'] || 'Открыть'); flatStyle: true; onClicked: app.openShow(item.modelData.key) }
                    }
                    Flow {
                        Layout.fillWidth: true; Layout.leftMargin: 58; spacing: 18
                        visible: item.opened
                        Repeater {
                            model: item.opened ? item.modelData.seasons : []
                            Copy { required property string modelData; text: modelData; color: app.theme.colors.green }
                        }
                    }
                }
            }
        }
        Rectangle {
            visible: page.report.qualities.length > 0
            Layout.preferredWidth: page.width * 0.32
            Layout.alignment: Qt.AlignTop
            Layout.preferredHeight: Math.min(list.height, qualityList.contentHeight + 30)
            color: app.theme.colors.panel; radius: T.radiusLg
            border.color: app.theme.colors.line
            ListView {
                id: qualityList
                anchors.fill: parent; anchors.margins: 15; clip: true
                model: page.byQuality ? page.report.groups : page.report.qualities
                ScrollBar.vertical: ScrollBar {}
                header: Copy {
                    text: page.byQuality ? (app.translations['По разделам'] || 'По разделам')
                                         : (app.translations['По разрешению'] || 'По разрешению')
                    font.pixelSize: 18; font.weight: Font.Bold; height: 42
                }
                delegate: ColumnLayout {
                    required property var modelData
                    width: qualityList.width - 8; height: 56; spacing: 6
                    RowLayout {
                        Layout.fillWidth: true
                        Copy { text: modelData.label; Layout.fillWidth: true }
                        Copy { text: modelData.amount }
                    }
                    ProgressLine { Layout.fillWidth: true; fraction: modelData.fraction }
                    Item { Layout.fillHeight: true }
                }
            }
        }
    }

    Popup {
        id: removal
        property var selection: ({})
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(640, parent.width - 48)
        padding: 24
        modal: true
        focus: true
        objectName: 'delete-dialog'
        onOpened: cancel.forceActiveFocus()
        onClosed: { app.cancelDeletion(); selection = ({}) }
        background: Rectangle {
            radius: 18
            color: app.theme.colors.panel
            border.color: app.theme.colors.raisedHover
        }
        contentItem: ColumnLayout {
            spacing: 14
            RowLayout {
                spacing: 10
                UiIcon { glyph: 'delete_forever'; color: app.theme.colors.danger; size: 26 }
                Copy {
                    text: app.translations['Удалить с устройства?'] || 'Удалить с устройства?'
                    font.pixelSize: 22; font.bold: true
                }
            }
            Copy {
                objectName: 'delete-title'
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                text: removal.selection.title || ''
                font.pixelSize: 17; font.bold: true
                wrapMode: Text.Wrap
                maximumLineCount: 3
                ToolTip.visible: truncated && titleHover.hovered
                ToolTip.text: text
                HoverHandler { id: titleHover }
            }
            Copy {
                color: app.theme.colors.muted
                text: (app.translations['Видеофайлов: '] || 'Видеофайлов: ') + (removal.selection.files ? removal.selection.files.length : 0)
                    + '   ·   ' + (removal.selection.amount || '')
            }
            ListView {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                Layout.preferredHeight: Math.min(150, contentHeight)
                cacheBuffer: 0
                clip: true; spacing: 4
                model: removal.selection.files || []
                ScrollBar.vertical: ScrollBar {}
                delegate: Text {
                    required property string modelData
                    width: ListView.view.width - 16
                    text: modelData
                    color: app.theme.colors.ink2
                    font.family: T.mono; font.pixelSize: 12
                    wrapMode: Text.WrapAnywhere
                    textFormat: Text.PlainText
                }
            }
            Copy {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                color: app.theme.colors.ink2
                wrapMode: Text.Wrap
                text: removal.selection.kind === 'movie'
                    ? (app.translations['Фильм останется в библиотеке. Прогресс и история просмотра сохранятся.'] || 'Фильм останется в библиотеке. Прогресс и история просмотра сохранятся.')
                    : (app.translations['Карточка останется в библиотеке. Прогресс и история просмотра сохранятся.'] || 'Карточка останется в библиотеке. Прогресс и история просмотра сохранятся.')
            }
            Copy {
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                color: app.theme.colors.danger; font.pixelSize: 14
                wrapMode: Text.Wrap
                text: app.translations['Видео будут перемещены в корзину Windows. Если корзина недоступна, операция остановится.']
                    || (app.translations['Видео будут перемещены в корзину Windows. Если корзина недоступна, операция остановится.'] || 'Видео будут перемещены в корзину Windows. Если корзина недоступна, операция остановится.')
            }
            RowLayout {
                Layout.alignment: Qt.AlignRight
                spacing: 12
                UiButton {
                    id: cancel
                    objectName: 'cancel-delete'
                    text: app.translations['Отмена'] || 'Отмена'
                    onClicked: removal.close()
                }
                UiButton {
                    objectName: 'confirm-delete'
                    text: app.translations['В корзину'] || 'В корзину'
                    ink: app.theme.colors.danger
                    enabled: !!removal.selection.token && !app.playerBusy && !app.rescanBusy
                    onClicked: {
                        const token = removal.selection.token
                        app.confirmDeletion(token)
                        removal.close()
                    }
                }
            }
        }
    }
}
