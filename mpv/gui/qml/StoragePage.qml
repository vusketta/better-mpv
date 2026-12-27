import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

ListView {
    id: page
    readonly property var report: app.storage
    readonly property var inks: app.theme.chartInks
    property bool byQuality: false
    readonly property var breakdown: byQuality ? report.qualities : report.groups
    model: report.rows
    cacheBuffer: 0
    reuseItems: true; clip: true; spacing: 7; bottomMargin: 24
    boundsBehavior: Flickable.StopAtBounds
    ScrollBar.vertical: ScrollBar {}
    component Copy: Text {
        font.family: T.family; color: app.theme.colors.ink; font.pixelSize: 15
        textFormat: Text.PlainText; elide: Text.ElideRight
    }
    header: ColumnLayout {
        width: page.width - 12; spacing: 20
        RowLayout {
            ColumnLayout {
                Copy { text: page.report.total; font.pixelSize: 49; font.weight: Font.Bold }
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
            Layout.fillWidth: true; height: 34; radius: 8; color: app.theme.colors.panel
            Row {
                anchors.fill: parent
                Repeater {
                    model: page.breakdown
                    Rectangle {
                        required property int index
                        required property var modelData
                        width: parent.width * modelData.fraction
                        height: 34; radius: Math.min(7, width/2)
                        color: page.inks[index]; border.width: 1; border.color: app.theme.colors.bg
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
                    Rectangle { anchors.verticalCenter: parent.verticalCenter; width: 11; height: 11; radius: 6; color: page.inks[index] }
                    Copy { text: modelData.label; color: app.theme.colors.muted }
                    Copy { text: modelData.amount; font.weight: Font.DemiBold }
                }
            }
        }
        Copy {
            visible: page.byQuality; color: app.theme.colors.muted; font.pixelSize: 13
            text: (app.translations['Разрешение по меткам в названиях файлов и папок'] || 'Разрешение по меткам в названиях файлов и папок')
        }
        Copy {
            Layout.topMargin: 12; Layout.bottomMargin: 7
            text: page.count ? (app.translations['Больше всего места'] || 'Больше всего места') : (app.translations['Добавьте папку с видео в библиотеку'] || 'Добавьте папку с видео в библиотеку')
            font.pixelSize: 22; font.weight: Font.DemiBold
        }
    }
    delegate: Rectangle {
        id: item
        required property var modelData
        readonly property bool opened: page.expanded === modelData.key
        width: page.width - 12; height: contents.implicitHeight + 20
        radius: 14; color: app.theme.colors.panelAlt
        ColumnLayout {
            id: contents
            x: 14; y: 10; width: parent.width - 28; spacing: 10
            RowLayout {
                spacing: 16
                Poster {
                    Layout.preferredWidth: 42; Layout.preferredHeight: 63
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
                    Layout.preferredWidth: page.width * .19; height: 7; radius: 4; color: app.theme.colors.raised
                    Rectangle { width: parent.width * item.modelData.fraction; height: 7; radius: 4; color: app.theme.colors.accent }
                }
                Copy { Layout.preferredWidth: 98; horizontalAlignment: Text.AlignRight; text: item.modelData.amount; font.weight: Font.Bold }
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
            Copy { text: removal.selection.title || ''; font.pixelSize: 17; font.bold: true }
            Copy {
                color: app.theme.colors.muted
                text: (app.translations['Видеофайлов: '] || 'Видеофайлов: ') + (removal.selection.files ? removal.selection.files.length : 0)
                    + '   ·   ' + (removal.selection.amount || '')
            }
            ListView {
                Layout.fillWidth: true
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
                color: app.theme.colors.ink2
                text: removal.selection.kind === 'movie'
                    ? (app.translations['Фильм останется в библиотеке. Прогресс и история просмотра сохранятся.'] || 'Фильм останется в библиотеке. Прогресс и история просмотра сохранятся.')
                    : (app.translations['Карточка останется в библиотеке. Прогресс и история просмотра сохранятся.'] || 'Карточка останется в библиотеке. Прогресс и история просмотра сохранятся.')
            }
            Copy {
                color: app.theme.colors.danger; font.pixelSize: 14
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
