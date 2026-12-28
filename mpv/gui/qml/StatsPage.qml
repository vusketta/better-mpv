import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

ColumnLayout {
    id: page
    readonly property var labels: app.translations
    function tr(source) { return labels[source] || source }
    readonly property var dataSet: app.statistics
    property bool annualOpen: false
    spacing: 16
    RowLayout {
        Layout.fillWidth: true
        Item { Layout.fillWidth: true }
        UiButton {
            objectName: 'annual-toggle'
            glyph: 'calendar_today'
            text: page.annualOpen ? page.tr('Общая статистика') : page.tr('Итоги года')
            checked: page.annualOpen
            onClicked: page.annualOpen = !page.annualOpen
        }
    }
    Loader {
        Layout.fillWidth: true
        active: page.annualOpen
        visible: active
        sourceComponent: Component { AnnualReport {} }
    }
    component Copy: Text {
        font.family: T.family; color: app.theme.colors.ink; font.pixelSize: 15
        textFormat: Text.PlainText
    }
    RowLayout {
        visible: !page.annualOpen
        Layout.fillWidth: true
        spacing: 14
        Repeater {
            model: [page.tr('За всё время'), page.tr('В этом году'), page.tr('В этом месяце'), page.tr('Дней с просмотром')]
            Rectangle {
                required property string modelData
                required property int index
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                Layout.preferredHeight: 104
                radius: T.radiusLg
                color: app.theme.colors.panel
                border.color: app.theme.colors.line
                Column {
                    anchors.fill: parent; anchors.margins: 15; spacing: 7
                    Copy { text: parent.parent.modelData; color: app.theme.colors.ink2; font.pixelSize: 14 }
                    Copy {
                        width: parent.width
                        text: [page.dataSet.total, page.dataSet.year, page.dataSet.month, page.dataSet.days][parent.parent.index]
                        font.family: T.display; font.pixelSize: 30; font.weight: Font.DemiBold
                        fontSizeMode: Text.HorizontalFit; minimumPixelSize: 15; maximumLineCount: 1
                    }
                }
            }
        }
    }
    Rectangle {
        visible: !page.annualOpen
        Layout.fillWidth: true; Layout.preferredHeight: 226; radius: T.radiusLg; color: app.theme.colors.panel
        border.color: app.theme.colors.line
        ColumnLayout {
            anchors.fill: parent; anchors.margins: 16; spacing: 8
            RowLayout {
                Layout.fillWidth: true
                Copy { text: page.tr('Календарь просмотра'); font.pixelSize: 21; font.weight: Font.DemiBold }
                Item { Layout.fillWidth: true }
                Copy { text: page.dataSet.start + '  —  ' + page.dataSet.end; color: app.theme.colors.muted }
            }
            RowLayout {
                Layout.fillWidth: true; spacing: 7
                Column {
                    Repeater {
                        model: [page.tr('Пн'),' ',page.tr('Ср'),' ',page.tr('Пт'),' ',page.tr('Вс')]
                        Copy {
                            required property string modelData
                            text: modelData; color: app.theme.colors.muted; font.pixelSize: 13; height: 17
                            verticalAlignment: Text.AlignVCenter
                        }
                    }
                }
                Grid {
                    id: chart
                    Layout.fillWidth: true
                    rows: 7; columns: 52; flow: Grid.TopToBottom
                    Repeater {
                        model: page.dataSet.calendar
                        Item {
                            id: cell
                            required property var modelData
                            width: chart.width / chart.columns; height: 17
                            Rectangle {
                                anchors.centerIn: parent
                                width: Math.max(1, cell.width - 3); height: cell.height - 3; radius: 3
                                color: cell.modelData.hour ? app.theme.colors.accent : cell.modelData.level ? app.theme.colors.green : app.theme.colors.raisedHover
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
                Copy { text: page.tr('Досмотрено фильмов и серий   ') + page.dataSet.completed; color: app.theme.colors.ink2 }
                Item { Layout.fillWidth: true }
                Repeater {
                    model: [page.tr('Нет просмотров'),page.tr('До часа'),page.tr('Час и больше')]
                    Row {
                        required property string modelData
                        required property int index
                        spacing: 7
                        Rectangle {
                            anchors.verticalCenter: parent.verticalCenter
                            width: 10; height: 10; radius: 5; color: [app.theme.colors.raisedHover,app.theme.colors.green,app.theme.colors.accent][index]
                        }
                        Copy { text: modelData; color: app.theme.colors.muted; font.pixelSize: 13 }
                    }
                }
            }
        }
    }
    Copy {
        visible: !page.annualOpen
        text: page.dataSet.days ? page.tr('Больше всего времени') : page.tr('Запустите видео из библиотеки, чтобы увидеть статистику.')
        font.pixelSize: page.dataSet.days ? 21 : 16; font.weight: Font.DemiBold
    }
    GridLayout {
        visible: !page.annualOpen
        Layout.fillWidth: true
        columns: 3
        columnSpacing: 14; rowSpacing: 12
        Repeater {
            model: page.annualOpen ? [] : page.dataSet.top
            Rectangle {
                id: ranked
                required property var modelData
                Layout.preferredWidth: (page.width - 28) / 3
                Layout.preferredHeight: 80
                radius: T.radiusLg; color: app.theme.colors.panel
                border.color: app.theme.colors.line
                RowLayout {
                    anchors.fill: parent; anchors.margins: 12; spacing: 12
                    Poster {
                        Layout.preferredWidth: 78; Layout.preferredHeight: 54
                        path: ranked.modelData.poster; imageRadius: T.radius
                        UiIcon { anchors.centerIn: parent; visible: !parent.path; glyph: 'movie' }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true; Layout.minimumWidth: 0
                        Copy {
                            Layout.fillWidth: true; Layout.minimumWidth: 0
                            text: ranked.modelData.title; font.weight: Font.Bold; elide: Text.ElideRight
                            HoverHandler { id: titleHover }
                            ToolTip.visible: truncated && titleHover.hovered
                            ToolTip.text: text
                        }
                        Copy { text: ranked.modelData.duration; color: app.theme.colors.ink2; font.pixelSize: 13 }
                        ProgressLine { Layout.fillWidth: true; fraction: ranked.modelData.fraction }
                    }
                }
            }
        }
    }
}
