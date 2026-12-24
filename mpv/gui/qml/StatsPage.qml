import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Dialogs as Dialogs
import 'theme.js' as T

ColumnLayout {
    id: page
    readonly property var dataSet: app.statistics
    spacing: 22
    RowLayout {
        Layout.fillWidth: true
        Item { Layout.fillWidth: true }
        UiButton {
            glyph: 'storage'
            text: (app.translations['Экспортировать CSV'] || 'Экспортировать CSV')
            onClicked: csvPicker.open()
        }
    }
    component Copy: Text {
        font.family: T.family; color: app.theme.colors.ink; font.pixelSize: 15
        textFormat: Text.PlainText
    }
    Item {
        Layout.fillWidth: true; Layout.preferredHeight: 208
        NightSky { anchors.fill: parent }
        Rectangle {
            anchors.fill: parent
            gradient: Gradient {
                orientation: Gradient.Horizontal
                GradientStop { position: 0; color: app.theme.colors.bg }
                GradientStop { position: 0.38; color: T.alpha(app.theme.colors.bg, 0.88) }
                GradientStop { position: 0.73; color: T.alpha(app.theme.colors.bg, 0.0) }
            }
        }
        Column {
            anchors.verticalCenter: parent.verticalCenter
            spacing: 3
            Copy { text: (app.translations['За всё время'] || 'За всё время'); color: app.theme.colors.accent; font.pixelSize: 17 }
            Copy { text: page.dataSet.total; font.pixelSize: 54; font.weight: Font.Bold; font.letterSpacing: -1 }
            Copy {
                color: app.theme.colors.ink2; font.pixelSize: 16
                text: (app.translations['В этом месяце  '] || 'В этом месяце  ') + page.dataSet.month + (app.translations['     ·     Дней с просмотром  '] || '     ·     Дней с просмотром  ') + page.dataSet.days
            }
            Copy { color: app.theme.colors.ink2; font.pixelSize: 16; text: (app.translations['В этом году  '] || 'В этом году  ') + page.dataSet.year }
        }
    }
    Rectangle {
        Layout.fillWidth: true; Layout.preferredHeight: 277; radius: 22; color: app.theme.colors.panelAlt
        ColumnLayout {
            anchors.fill: parent; anchors.margins: 23; spacing: 10
            RowLayout {
                Layout.fillWidth: true
                Copy { text: (app.translations['Календарь просмотра'] || 'Календарь просмотра'); font.pixelSize: 21; font.weight: Font.DemiBold }
                Item { Layout.fillWidth: true }
                Copy { text: page.dataSet.start + '  —  ' + page.dataSet.end; color: app.theme.colors.muted }
            }
            RowLayout {
                Layout.fillWidth: true; spacing: 7
                Column {
                    Repeater {
                        model: [(app.translations['Пн'] || 'Пн'),'',(app.translations['Ср'] || 'Ср'),'',(app.translations['Пт'] || 'Пт'),'',(app.translations['Вс'] || 'Вс')]
                        Copy {
                            required property string modelData
                            text: modelData; color: app.theme.colors.muted; font.pixelSize: 13; height: 22
                            verticalAlignment: Text.AlignVCenter
                        }
                    }
                }
                Grid {
                    id: chart
                    Layout.fillWidth: true
                    rows: 7; columns: 26; flow: Grid.TopToBottom
                    Repeater {
                        model: page.dataSet.calendar
                        Item {
                            id: cell
                            required property var modelData
                            width: chart.width / 26; height: 22
                            Rectangle {
                                anchors.centerIn: parent
                                width: cell.modelData.level ? 13 + cell.modelData.level * 5 : 10
                                height: width; radius: width / 2
                                color: cell.modelData.hour ? app.theme.colors.green : cell.modelData.level ? app.theme.colors.accent : app.theme.colors.raisedHover
                                opacity: cell.modelData.future ? 0.18 : cell.modelData.today || hover.hovered ? 1 :
                                    cell.modelData.level ? 0.56 + cell.modelData.level * 0.44 : 0.68
                                border.width: cell.modelData.today || hover.hovered ? 2 : 0
                                border.color: app.theme.colors.ink
                            }
                            HoverHandler { id: hover }
                            ToolTip.visible: hover.hovered && !modelData.future
                            ToolTip.text: modelData.label + '   ·   ' + modelData.time
                        }
                    }
                }
            }
            RowLayout {
                Copy { text: (app.translations['Досмотрено фильмов и серий   '] || 'Досмотрено фильмов и серий   ') + page.dataSet.completed; color: app.theme.colors.ink2 }
                Item { Layout.fillWidth: true }
                Repeater {
                    model: [(app.translations['Нет просмотров'] || 'Нет просмотров'),(app.translations['До часа'] || 'До часа'),(app.translations['Час и больше'] || 'Час и больше')]
                    Row {
                        required property string modelData
                        required property int index
                        spacing: 7
                        Rectangle {
                            anchors.verticalCenter: parent.verticalCenter
                            width: 10; height: 10; radius: 5; color: [app.theme.colors.raisedHover,app.theme.colors.accent,app.theme.colors.green][index]
                        }
                        Copy { text: modelData; color: app.theme.colors.muted; font.pixelSize: 13 }
                    }
                }
            }
        }
    }
    Copy {
        text: page.dataSet.days ? (app.translations['Больше всего времени'] || 'Больше всего времени') : (app.translations['Запустите видео из библиотеки, чтобы увидеть статистику.'] || 'Запустите видео из библиотеки, чтобы увидеть статистику.')
        font.pixelSize: page.dataSet.days ? 21 : 16; font.weight: Font.DemiBold
    }
    Repeater {
        model: page.dataSet.top
        RowLayout {
            required property var modelData
            Layout.fillWidth: true; spacing: 18
            Copy {
                Layout.preferredWidth: page.width * 0.34; elide: Text.ElideRight
                text: modelData.title; font.pixelSize: 16
            }
            Rectangle {
                Layout.fillWidth: true; height: 8; color: app.theme.colors.panel; radius: 4
                Rectangle {
                    width: parent.width * modelData.fraction; height: 8; radius: 4
                    gradient: Gradient {
                        orientation: Gradient.Horizontal
                        GradientStop { position: 0; color: T.alpha(app.theme.colors.accent, 0.55) }
                        GradientStop { position: 1; color: app.theme.colors.accent }
                    }
                }
            }
            Copy { Layout.preferredWidth: 115; horizontalAlignment: Text.AlignRight; text: modelData.duration }
        }
    }
    Dialogs.FileDialog {
        id: csvPicker
        title: (app.translations['Сохранить статистику'] || 'Сохранить статистику')
        fileMode: Dialogs.FileDialog.SaveFile
        nameFilters: ['CSV (*.csv)']
        defaultSuffix: 'csv'
        onAccepted: app.exportStatisticsCsv(selectedFile.toString())
    }
}
