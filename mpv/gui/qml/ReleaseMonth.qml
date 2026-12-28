import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

ColumnLayout {
    id: grid
    required property date selected
    required property date today
    required property var counts
    signal pick(date value)
    readonly property var locale: Qt.locale(app.languageId === 'en' ? 'en_US' : 'ru_RU')
    readonly property date first: new Date(selected.getFullYear(), selected.getMonth(), 1, 12)
    readonly property int shift: (first.getDay() + 6) % 7
    readonly property int days: new Date(first.getFullYear(), first.getMonth() + 1, 0).getDate()
    function iso(d) { return Qt.formatDate(d, 'yyyy-MM-dd') }
    function move(n) {
        const last = new Date(first.getFullYear(), first.getMonth() + n + 1, 0).getDate()
        pick(new Date(first.getFullYear(), first.getMonth() + n, Math.min(last, selected.getDate()), 12))
    }
    spacing: 4
    RowLayout {
        Layout.fillWidth: true
        IconButton {
            objectName: 'previousMonth'
            glyph: 'chevron_left'
            enabled: grid.first.getFullYear() > 1971 || grid.first.getMonth() > 0
            hint: app.translations['Предыдущий месяц'] || 'Предыдущий месяц'
            onClicked: grid.move(-1)
        }
        Text {
            Layout.fillWidth: true
            text: grid.locale.standaloneMonthName(grid.first.getMonth()) + ' ' + grid.first.getFullYear()
            font.family: T.family; font.pixelSize: 20; font.bold: true
            horizontalAlignment: Text.AlignHCenter
            color: app.theme.colors.ink
        }
        IconButton {
            objectName: 'nextMonth'
            glyph: 'chevron_right'
            enabled: grid.first.getFullYear() < 2099 || grid.first.getMonth() < 11
            hint: app.translations['Следующий месяц'] || 'Следующий месяц'
            onClicked: grid.move(1)
        }
        UiButton {
            text: app.translations['Сегодня'] || 'Сегодня'
            onClicked: grid.pick(grid.today)
        }
    }
    GridLayout {
        Layout.fillWidth: true
        columns: 7; columnSpacing: 4; rowSpacing: 3
        Repeater {
            model: 7
            Text {
                required property int index
                Layout.fillWidth: true; Layout.preferredWidth: 1
                horizontalAlignment: Text.AlignHCenter
                text: grid.locale.dayName((index + 1) % 7, Locale.ShortFormat)
                color: app.theme.colors.ink2; font.family: T.family; font.pixelSize: 13
            }
        }
        Repeater {
            model: Math.ceil((grid.shift + grid.days) / 7) * 7
            Button {
                id: cell
                required property int index
                readonly property int number: index - grid.shift + 1
                readonly property date day: new Date(grid.first.getFullYear(), grid.first.getMonth(), number, 12)
                readonly property string key: grid.iso(day)
                readonly property int total: grid.counts[key] || 0
                readonly property bool chosen: key === grid.iso(grid.selected)
                readonly property bool current: key === grid.iso(grid.today)
                objectName: 'calendarDay-' + key
                enabled: number > 0 && number <= grid.days
                opacity: enabled ? 1 : 0
                Layout.fillWidth: true; Layout.preferredWidth: 1
                Layout.preferredHeight: grid.Window.height < 780 ? 31 : 39
                focusPolicy: Qt.StrongFocus
                hoverEnabled: true
                Accessible.name: grid.locale.toString(day, 'dddd d MMMM yyyy') + (total ? ' · ' + total : '')
                onClicked: grid.pick(day)
                Keys.onPressed: function(event) {
                    const delta = ({[Qt.Key_Left]: -1, [Qt.Key_Right]: 1, [Qt.Key_Up]: -7, [Qt.Key_Down]: 7})[event.key]
                    if (!delta) return
                    event.accepted = true
                    const target = new Date(day.getFullYear(), day.getMonth(), day.getDate() + delta, 12)
                    if (target.getFullYear() < 1971 || target.getFullYear() > 2099) return
                    grid.pick(target)
                    Qt.callLater(grid.focusSelected)
                }
                background: Rectangle {
                    radius: T.radius
                    color: cell.chosen ? app.theme.colors.accent : cell.hovered ? app.theme.colors.hover :
                        cell.total ? app.theme.colors.selected : app.theme.colors.raised
                    border.width: cell.visualFocus ? 2 : cell.current ? 1 : 0
                    border.color: cell.chosen ? app.theme.colors.accentInk : app.theme.colors.accent
                }
                contentItem: Text {
                    text: cell.number + (cell.total ? '  ·  ' + cell.total : '')
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                    color: cell.chosen ? app.theme.colors.accentInk :
                        cell.total || cell.current ? app.theme.colors.accent : app.theme.colors.ink
                    font.family: T.family; font.bold: cell.chosen || cell.total > 0; font.pixelSize: 14
                }
            }
            id: cells
        }
    }
    function focusSelected() {
        const item = cells.itemAt(shift + selected.getDate() - 1)
        if (item) item.forceActiveFocus()
    }
}
