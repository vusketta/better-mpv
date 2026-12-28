import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

ColumnLayout {
    id: report
    objectName: 'annual-report'
    readonly property var labels: app.translations
    property var years: []
    property int year: 0
    property var reportData: ({})
    readonly property bool hasActivity: Number(report.reportData.seconds || 0) > 0
    readonly property var months: [
        tr('Январь'), tr('Февраль'), tr('Март'), tr('Апрель'), tr('Май'), tr('Июнь'),
        tr('Июль'), tr('Август'), tr('Сентябрь'), tr('Октябрь'), tr('Ноябрь'), tr('Декабрь')
    ]
    spacing: 18

    function tr(text) { return labels[text] || text }
    function refresh() {
        years = app.annualYears()
        if (years.indexOf(year) < 0)
            year = years.length ? years[0] : 0
        reportData = year ? app.annualReport(year) : ({})
    }
    function shift(step) {
        const index = years.indexOf(year) + step
        if (index >= 0 && index < years.length) {
            year = years[index]
            reportData = app.annualReport(year)
        }
    }
    function localDate(value) {
        if (!value) return ''
        const fields = value.split('-')
        return fields[2] + '.' + fields[1] + '.' + fields[0]
    }

    Component.onCompleted: refresh()
    Connections {
        target: app
        function onActivityChanged() { report.refresh() }
        function onLibraryShowsChanged() { report.refresh() }
        function onLanguageChanged() { report.refresh() }
    }

    component Copy: Text {
        font.family: T.family
        color: app.theme.colors.ink
        font.pixelSize: 15
        textFormat: Text.PlainText
    }
    component Heading: Copy {
        Layout.fillWidth: true
        font.pixelSize: 21
        font.weight: Font.DemiBold
        wrapMode: Text.Wrap
    }
    component Measure: ColumnLayout {
        required property string caption
        required property string value
        Layout.fillWidth: true
        Layout.preferredWidth: 0
        spacing: 4
        Copy {
            Layout.fillWidth: true
            text: parent.value
            font.pixelSize: 24
            font.weight: Font.DemiBold
            elide: Text.ElideRight
        }
        Copy {
            Layout.fillWidth: true
            text: parent.caption
            wrapMode: Text.Wrap
            color: app.theme.colors.muted
            font.pixelSize: 13
        }
    }
    component Meter: Rectangle {
        required property real fraction
        Layout.fillWidth: true
        Layout.minimumWidth: 36
        height: 8
        radius: 4
        color: app.theme.colors.panel
        Rectangle {
            width: parent.width * Math.max(0, Math.min(1, parent.fraction))
            height: parent.height
            radius: parent.radius
            color: app.theme.colors.accent
        }
    }
    component Rankings: ColumnLayout {
        required property var entries
        Layout.fillWidth: true
        spacing: 10
        Repeater {
            model: parent.entries
            RowLayout {
                id: rank
                required property var modelData
                Layout.fillWidth: true
                spacing: 12
                Copy {
                    Layout.preferredWidth: report.width * 0.42
                    Layout.minimumWidth: 0
                    elide: Text.ElideRight
                    text: rank.modelData.title
                    HoverHandler { id: titleHover }
                    ToolTip.visible: titleHover.hovered && truncated
                    ToolTip.text: text
                    Accessible.name: text
                }
                Meter { fraction: Number(rank.modelData.fraction) || 0 }
                Copy {
                    text: rank.modelData.duration
                    horizontalAlignment: Text.AlignRight
                }
            }
        }
    }

    RowLayout {
        Layout.fillWidth: true
        Heading { text: report.tr('Итоги года') }
        UiButton {
            objectName: 'annual-previous'
            glyph: 'chevron_left'
            Accessible.name: report.tr('Предыдущий год')
            ToolTip.visible: hovered
            ToolTip.text: Accessible.name
            enabled: report.years.indexOf(report.year) < report.years.length - 1
            onClicked: report.shift(1)
        }
        Copy {
            objectName: 'annual-year'
            text: String(report.year || '')
            horizontalAlignment: Text.AlignHCenter
            font.pixelSize: 23
            font.weight: Font.DemiBold
            Layout.minimumWidth: 68
        }
        UiButton {
            objectName: 'annual-next'
            glyph: 'chevron_right'
            Accessible.name: report.tr('Следующий год')
            ToolTip.visible: hovered
            ToolTip.text: Accessible.name
            enabled: report.years.indexOf(report.year) > 0
            onClicked: report.shift(-1)
        }
    }

    Copy {
        objectName: 'annual-empty'
        Layout.fillWidth: true
        visible: !report.hasActivity
        text: report.tr('За этот год нет записанных просмотров.')
        color: app.theme.colors.muted
        wrapMode: Text.Wrap
        Layout.topMargin: 20
    }

    Rectangle {
        Layout.fillWidth: true
        Layout.preferredHeight: summary.implicitHeight + 44
        visible: report.hasActivity
        radius: 22
        color: app.theme.colors.panelAlt
        ColumnLayout {
            id: summary
            anchors.fill: parent
            anchors.margins: 22
            spacing: 12
            Copy {
                color: app.theme.colors.accent
                text: report.tr('Время просмотра')
                font.pixelSize: 16
            }
            Copy {
                objectName: 'annual-total'
                text: report.reportData.total || ''
                font.pixelSize: 42
                font.weight: Font.Bold
                Layout.fillWidth: true
                elide: Text.ElideRight
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 14
                Measure {
                    caption: report.tr('Дней с просмотром')
                    value: String(report.reportData.days || 0)
                }
                Measure {
                    caption: report.tr('Дней подряд')
                    value: String(report.reportData.streak || 0)
                }
                Measure {
                    caption: report.tr('Досмотрено фильмов и серий')
                    value: String(report.reportData.completed || 0)
                }
            }
            Copy {
                Layout.fillWidth: true
                color: app.theme.colors.muted
                wrapMode: Text.Wrap
                visible: !!report.reportData.busiest
                text: report.tr('Самый активный день') + ': ' +
                      report.localDate(report.reportData.busiest) + ' · ' +
                      (report.reportData.busiestTime || '')
            }
        }
    }

    Rectangle {
        Layout.fillWidth: true
        Layout.preferredHeight: monthly.implicitHeight + 40
        visible: report.hasActivity
        radius: 22
        color: app.theme.colors.panelAlt
        ColumnLayout {
            id: monthly
            anchors.fill: parent
            anchors.margins: 20
            spacing: 7
            Heading { text: report.tr('Время по месяцам') }
            Repeater {
                model: report.hasActivity ? report.reportData.months : []
                RowLayout {
                    id: monthRow
                    required property var modelData
                    Layout.fillWidth: true
                    spacing: 12
                    Copy {
                        Layout.preferredWidth: 105
                        text: report.months[monthRow.modelData.month - 1] || ''
                    }
                    Meter { fraction: Number(monthRow.modelData.fraction) || 0 }
                    Copy {
                        objectName: 'annual-month-' + monthRow.modelData.month
                        text: monthRow.modelData.duration
                        horizontalAlignment: Text.AlignRight
                    }
                }
            }
        }
    }
    Heading {
        visible: report.hasActivity
        text: report.tr('Самые просматриваемые')
    }
    Rankings {
        visible: report.hasActivity
        entries: report.hasActivity ? report.reportData.top : []
    }
    Heading {
        visible: report.hasActivity
        text: report.tr('Популярные жанры')
    }
    Rankings {
        visible: report.hasActivity && (report.reportData.genres || []).length > 0
        entries: report.hasActivity ? report.reportData.genres : []
    }
    Copy {
        Layout.fillWidth: true
        visible: report.hasActivity
        color: app.theme.colors.muted
        font.pixelSize: 13
        wrapMode: Text.Wrap
        text: Number(report.reportData.genreSeconds || 0) > 0
            ? report.tr('Жанры известны для {} из {}. Один тайтл может относиться к нескольким жанрам.')
                .replace('{}', report.reportData.genreTime || '').replace('{}', report.reportData.total || '')
            : report.tr('Нет данных о жанрах просмотренных тайтлов.')
    }
}
