import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

ColumnLayout {
    id: root
    readonly property var labels: app.translations
    function tr(source) { return labels[source] || source }
    readonly property var log: app.history
    readonly property var filter: app.historyFilter || ({})
    readonly property string filterKey: (filter.from || '') + '|' + (filter.to || '') + '|' + (filter.kind || 'all')
    readonly property bool hasFilter: !!(filter.from || filter.to || (filter.kind && filter.kind !== 'all'))
    property string lastFilterKey: ''
    property var expanded: ({})
    spacing: 14

    Popup {
        id: removal
        property var row: ({})
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(560, parent.width - 48)
        padding: 24
        modal: true
        focus: true
        onOpened: cancel.forceActiveFocus()
        background: Rectangle {
            radius: 18
            color: app.theme.colors.panel
            border.color: app.theme.colors.raisedHover
        }
        contentItem: ColumnLayout {
            spacing: 14
            Text {
                text: root.tr('Удалить из истории')
                font.family: T.family; font.pixelSize: 22; font.bold: true
                color: app.theme.colors.ink
            }
            Text {
                Layout.fillWidth: true
                text: [removal.row.title, removal.row.label].filter(Boolean).join(' · ')
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                maximumLineCount: 3
                elide: Text.ElideRight
                font.family: T.family; font.pixelSize: 16
                color: app.theme.colors.ink
            }
            RadioButton {
                id: daily
                text: root.tr('Сеансы этого файла за день') + ' · ' + (removal.row.day || '')
                font.family: T.family; font.pixelSize: 15
                palette.windowText: app.theme.colors.ink
            }
            RadioButton {
                id: whole
                objectName: 'history-all'
                text: !removal.row.historySeries ? root.tr('Вся история этого файла')
                    : removal.row.movie ? root.tr('Вся история этого фильма')
                    : root.tr('Вся история сериала, включая все серии')
                font.family: T.family; font.pixelSize: 15
                palette.windowText: app.theme.colors.ink
            }
            Text {
                Layout.fillWidth: true
                text: (whole.checked ? root.tr('Будут удалены и записи за пределами фильтра.') + ' ' : '')
                    + root.tr('Удалённые сеансы исчезнут из истории и статистики. Файлы и прогресс просмотра сохранятся.')
                wrapMode: Text.Wrap
                color: app.theme.colors.ink2
                font.family: T.family; font.pixelSize: 15
            }
            RowLayout {
                Layout.alignment: Qt.AlignRight
                UiButton {
                    id: cancel
                    objectName: 'history-cancel'
                    text: root.tr('Отмена')
                    onClicked: removal.close()
                }
                UiButton {
                    objectName: 'history-confirm'
                    text: root.tr('Удалить')
                    ink: app.theme.colors.danger
                    onClicked: {
                        const row = removal.row
                        removal.close()
                        app.removeHistory(row.key, row.historySeries, whole.checked)
                    }
                }
            }
        }
    }

    function toggleSessions(key) {
        const next = Object.assign({}, expanded)
        if (next[key]) delete next[key]
        else next[key] = true
        expanded = next
    }

    function syncInputs() {
        if (lastFilterKey === filterKey) return
        lastFilterKey = filterKey
        fromField.text = filter.from || ''
        toField.text = filter.to || ''
    }
    function setKind(kind) {
        app.setHistoryFilter(filter.from || '', filter.to || '', kind)
    }
    function applyFilter() {
        app.setHistoryFilter(fromField.text, toField.text, filter.kind || 'all')
        lastFilterKey = ''
        syncInputs()
    }
    function resetFilter() {
        app.setHistoryFilter('', '', 'all')
        lastFilterKey = ''
        syncInputs()
    }
    Component.onCompleted: syncInputs()
    onFilterKeyChanged: syncInputs()
    Connections {
        target: app
        function onActivityChanged() { root.syncInputs() }
    }

    Rectangle {
        Layout.fillWidth: true
        Layout.preferredHeight: filterCol.implicitHeight + 28
        color: app.theme.colors.panelAlt
        radius: 16
        border.color: app.theme.colors.raised
        ColumnLayout {
            id: filterCol
            anchors.left: parent.left; anchors.right: parent.right; anchors.verticalCenter: parent.verticalCenter
            anchors.leftMargin: 14; anchors.rightMargin: 14
            spacing: 10
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                UiButton { objectName: 'history-kind-all'; text: root.tr('Все'); checked: (root.filter.kind || 'all') === 'all'; onClicked: root.setKind('all') }
                UiButton { objectName: 'history-kind-series'; text: root.tr('Сериалы'); checked: root.filter.kind === 'series'; onClicked: root.setKind('series') }
                UiButton { objectName: 'history-kind-anime'; text: root.tr('Аниме'); checked: root.filter.kind === 'anime'; onClicked: root.setKind('anime') }
                UiButton { objectName: 'history-kind-movie'; text: root.tr('Фильмы'); checked: root.filter.kind === 'movie'; onClicked: root.setKind('movie') }
                Item { Layout.fillWidth: true }
                UiButton {
                    objectName: 'history-reset'
                    visible: root.hasFilter
                    glyph: 'close'; text: root.tr('Сбросить')
                    onClicked: root.resetFilter()
                }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Text {
                    text: root.tr('Период:'); color: app.theme.colors.muted; font.family: T.family; font.pixelSize: 13
                }
                TextField {
                    id: fromField
                    objectName: 'history-date-from'
                    Layout.preferredWidth: 184; Layout.preferredHeight: 38
                    leftPadding: 12; rightPadding: 12
                    font.family: T.family; font.pixelSize: 13
                    color: app.theme.colors.ink; placeholderTextColor: app.theme.colors.muted
                    placeholderText: root.tr('Дата с (ГГГГ-ММ-ДД)')
                    maximumLength: 10; selectByMouse: true
                    background: Rectangle {
                        radius: 10; color: app.theme.colors.panel
                        border.color: fromField.activeFocus ? app.theme.colors.accent : app.theme.colors.raised
                    }
                    onAccepted: root.applyFilter()
                }
                Text { text: '—'; color: app.theme.colors.muted; font.family: T.family; font.pixelSize: 14 }
                TextField {
                    id: toField
                    objectName: 'history-date-to'
                    Layout.preferredWidth: 184; Layout.preferredHeight: 38
                    leftPadding: 12; rightPadding: 12
                    font.family: T.family; font.pixelSize: 13
                    color: app.theme.colors.ink; placeholderTextColor: app.theme.colors.muted
                    placeholderText: root.tr('Дата по (ГГГГ-ММ-ДД)')
                    maximumLength: 10; selectByMouse: true
                    background: Rectangle {
                        radius: 10; color: app.theme.colors.panel
                        border.color: toField.activeFocus ? app.theme.colors.accent : app.theme.colors.raised
                    }
                    onAccepted: root.applyFilter()
                }
                UiButton {
                    objectName: 'history-apply'
                    glyph: 'search'; text: root.tr('Применить')
                    onClicked: root.applyFilter()
                }
                Item { Layout.fillWidth: true }
            }
        }
    }

    ListView {
        id: list
        model: root.log.rows
        property real savedY: 0
        onMovementEnded: savedY = contentY
        onModelChanged: Qt.callLater(restorePosition)
        function restorePosition() {
            if (!moving && savedY > 0) contentY = Math.min(savedY, Math.max(0, contentHeight - height))
        }
        Layout.fillWidth: true; Layout.fillHeight: true
        clip: true; reuseItems: true; bottomMargin: 24
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar {}
        EmptyState {
            visible: !list.count; width: list.width
            title: root.hasFilter ? root.tr('Ничего не найдено') : root.tr('История пока пуста')
            iconName: 'schedule'
            text: root.hasFilter
                  ? root.tr('Измените даты или тип контента, чтобы увидеть другие сеансы.')
                  : root.tr('Здесь появятся сеансы просмотра из библиотеки. Ручные отметки в историю не попадают.')
            actions: [root.hasFilter
                      ? {label: root.tr('Сбросить фильтр'), glyph: 'close', primary: true, action: 'reset'}
                      : {label: root.tr('Открыть библиотеку'), glyph: 'video_library', primary: true, action: 'open'}]
            onActionTriggered: root.hasFilter ? root.resetFilter() : app.navigate('library')
        }
        delegate: Item {
            id: entry
            required property int index
            required property var modelData
            readonly property bool first: !index || root.log.rows[index - 1]?.day !== modelData.day
            readonly property bool opened: !!root.expanded[modelData.key]
            readonly property int count: modelData.sessions ? modelData.sessions.length : 0
            readonly property string countText: count + ' ' + (app.languageId === 'en'
                ? (count === 1 ? 'session' : 'sessions')
                : T.plural(count, root.tr('сеанс'), root.tr('сеанса'), root.tr('сеансов')))
            readonly property string toggleLabel: opened ? root.tr('Свернуть сеансы') : root.tr('Показать сеансы')
            readonly property real heading: first ? (index ? 56 : 42) : 0
            width: list.width - 12
            height: heading + card.height + 10

            Text {
                y: entry.index ? 12 : 0
                visible: entry.first
                text: entry.modelData.day
                color: app.theme.colors.ink
                font.family: T.family; font.pixelSize: 21; font.weight: Font.DemiBold
            }
            Text {
                y: entry.heading + 38 - height / 2
                text: entry.modelData.clock
                color: app.theme.colors.muted
                font.family: T.mono; font.pixelSize: 16
                HoverHandler { id: clockHover }
                ToolTip.visible: clockHover.hovered
                ToolTip.delay: 450
                ToolTip.text: root.tr('Первый запуск')
            }
            Rectangle {
                x: 70; y: entry.heading; width: 2; height: card.height + 10
                color: app.theme.colors.raised
                Rectangle {
                    anchors.horizontalCenter: parent.horizontalCenter
                    y: 32; width: 12; height: 12; radius: 6
                    color: entry.modelData.finished ? app.theme.colors.green : app.theme.colors.accent
                }
            }
            Rectangle {
                id: card
                x: 98; y: entry.heading
                width: parent.width - x
                height: 76 + details.height
                radius: T.radius
                color: app.theme.colors.panel
                border.width: 1
                border.color: entry.opened ? app.theme.colors.accentBorder : app.theme.colors.raised

                Rectangle {
                    x: 1; y: 1; width: parent.width - 2; height: 74
                    radius: T.radius
                    color: summary.hovered ? app.theme.colors.hover : T.transparent
                }
                RowLayout {
                    x: 1; y: 1; width: parent.width - 2; height: 74
                    spacing: 10
                    Button {
                        id: summary
                        objectName: 'history-summary-' + entry.index
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        Layout.fillHeight: true
                        padding: 0
                        hoverEnabled: true
                        readonly property bool direct: entry.count === 1 && entry.modelData.available
                        Accessible.name: [entry.modelData.title, entry.modelData.label, entry.countText,
                                         entry.direct ? root.tr('Открыть') : entry.toggleLabel].join(' · ')
                        onClicked: {
                            if (direct) app.openShow(entry.modelData.series)
                            else root.toggleSessions(entry.modelData.key)
                        }
                        background: Rectangle {
                            radius: T.radius
                            color: T.transparent
                            border.color: summary.visualFocus ? app.theme.colors.accent : T.transparent
                        }
                        contentItem: RowLayout {
                            spacing: 16
                            Poster {
                                Layout.preferredWidth: 50; Layout.preferredHeight: 74
                                path: entry.modelData.poster; imageRadius: T.radius
                                UiIcon { visible: !parent.path; anchors.centerIn: parent; glyph: 'movie'; color: app.theme.colors.accent }
                            }
                            ColumnLayout {
                                Layout.fillWidth: true; Layout.minimumWidth: 0; spacing: 4
                                Text {
                                    Layout.fillWidth: true; Layout.minimumWidth: 0
                                    textFormat: Text.PlainText
                                    text: entry.modelData.title
                                    color: app.theme.colors.ink; font.family: T.family
                                    font.pixelSize: 17; font.weight: Font.DemiBold; elide: Text.ElideRight
                                }
                                Text {
                                    Layout.fillWidth: true; Layout.minimumWidth: 0
                                    textFormat: Text.PlainText
                                    text: entry.modelData.label + (entry.modelData.available ? '' : root.tr('   ·   Нет в библиотеке'))
                                    color: app.theme.colors.muted; font.family: T.family
                                    font.pixelSize: 14; elide: Text.ElideRight
                                }
                            }
                            Tag { visible: entry.modelData.finished; text: root.tr('Досмотрено'); ink: app.theme.colors.green }
                            Text { text: entry.modelData.duration; color: app.theme.colors.ink; font.family: T.mono; font.pixelSize: 15 }
                        }
                    }
                    Button {
                        objectName: 'history-toggle-' + entry.index
                        Layout.preferredWidth: 124; Layout.preferredHeight: 36
                        hoverEnabled: true
                        Accessible.name: entry.toggleLabel + ' · ' + entry.countText
                        onClicked: root.toggleSessions(entry.modelData.key)
                        background: Rectangle {
                            radius: 10
                            color: parent.hovered ? app.theme.colors.hover : (entry.opened ? app.theme.colors.tint : T.transparent)
                            border.color: parent.visualFocus ? app.theme.colors.accent : T.transparent
                            border.width: 1
                        }
                        contentItem: RowLayout {
                            spacing: 4
                            Text {
                                Layout.fillWidth: true
                                horizontalAlignment: Text.AlignRight
                                text: entry.countText
                                color: app.theme.colors.accent; font.family: T.family
                                font.pixelSize: 14; font.weight: Font.DemiBold
                            }
                            UiIcon {
                                glyph: entry.opened ? 'expand_less' : 'expand_more'
                                size: 18; color: app.theme.colors.accent
                            }
                        }
                        ToolTip.visible: hovered
                        ToolTip.delay: 450
                        ToolTip.text: entry.toggleLabel
                    }
                    IconButton {
                        objectName: 'history-remove-' + entry.index
                        glyph: 'delete_outline'
                        flatStyle: true
                        hint: root.tr('Удалить из истории')
                        onClicked: {
                            removal.row = entry.modelData
                            daily.checked = true
                            removal.open()
                        }
                    }
                    IconButton {
                        objectName: 'history-open-' + entry.index
                        Layout.rightMargin: 8
                        flatStyle: true
                        glyph: 'chevron_right'
                        hint: root.tr('Открыть')
                        enabled: entry.modelData.available
                        opacity: enabled ? 1 : 0
                        onClicked: app.openShow(entry.modelData.series)
                    }
                }
                Column {
                    id: details
                    x: 16; y: 75
                    width: parent.width - 32
                    Repeater {
                        model: entry.opened ? entry.modelData.sessions : []
                        delegate: Item {
                            required property var modelData
                            required property int index
                            objectName: 'history-session-' + entry.index + '-' + index
                            width: details.width; height: 38
                            Rectangle { x: 0; y: 0; width: parent.width; height: 1; color: app.theme.colors.raised }
                            RowLayout {
                                anchors.left: parent.left; anchors.right: parent.right
                                anchors.top: parent.top; anchors.bottom: parent.bottom
                                spacing: 12
                                UiIcon { glyph: 'schedule'; size: 17; color: app.theme.colors.muted }
                                Text { text: modelData.clock; color: app.theme.colors.ink2; font.family: T.mono; font.pixelSize: 14 }
                                Item { Layout.fillWidth: true }
                                Text { visible: modelData.finished; text: root.tr('Досмотрено'); color: app.theme.colors.green; font.family: T.family; font.pixelSize: 13 }
                                Text { text: modelData.duration; color: app.theme.colors.ink2; font.family: T.mono; font.pixelSize: 14 }
                            }
                        }
                    }
                }
            }
        }
        footer: UiButton { visible: root.log.more; text: root.tr('Показать ещё'); onClicked: app.moreHistory() }
    }
}
