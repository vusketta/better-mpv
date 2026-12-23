import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

ColumnLayout {
    id: root
    readonly property var log: app.history
    readonly property var filter: app.historyFilter || ({})
    readonly property string filterKey: (filter.from || '') + '|' + (filter.to || '') + '|' + (filter.kind || 'all')
    readonly property bool hasFilter: !!(filter.from || filter.to || (filter.kind && filter.kind !== 'all'))
    property string lastFilterKey: ''
    spacing: 14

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
                UiButton { objectName: 'history-kind-all'; text: 'Все'; checked: (root.filter.kind || 'all') === 'all'; onClicked: root.setKind('all') }
                UiButton { objectName: 'history-kind-series'; text: 'Сериалы'; checked: root.filter.kind === 'series'; onClicked: root.setKind('series') }
                UiButton { objectName: 'history-kind-anime'; text: 'Аниме'; checked: root.filter.kind === 'anime'; onClicked: root.setKind('anime') }
                UiButton { objectName: 'history-kind-movie'; text: 'Фильмы'; checked: root.filter.kind === 'movie'; onClicked: root.setKind('movie') }
                Item { Layout.fillWidth: true }
                UiButton {
                    objectName: 'history-reset'
                    visible: root.hasFilter
                    glyph: 'close'; text: 'Сбросить'
                    onClicked: root.resetFilter()
                }
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Text {
                    text: 'Период:'; color: app.theme.colors.muted; font.family: T.family; font.pixelSize: 13
                }
                TextField {
                    id: fromField
                    objectName: 'history-date-from'
                    Layout.preferredWidth: 184; Layout.preferredHeight: 38
                    leftPadding: 12; rightPadding: 12
                    font.family: T.family; font.pixelSize: 13
                    color: app.theme.colors.ink; placeholderTextColor: app.theme.colors.muted
                    placeholderText: 'Дата с (ГГГГ-ММ-ДД)'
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
                    placeholderText: 'Дата по (ГГГГ-ММ-ДД)'
                    maximumLength: 10; selectByMouse: true
                    background: Rectangle {
                        radius: 10; color: app.theme.colors.panel
                        border.color: toField.activeFocus ? app.theme.colors.accent : app.theme.colors.raised
                    }
                    onAccepted: root.applyFilter()
                }
                UiButton {
                    objectName: 'history-apply'
                    glyph: 'search'; text: 'Применить'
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
            title: root.hasFilter ? 'Ничего не найдено' : 'История пока пуста'
            iconName: 'schedule'
            text: root.hasFilter
                  ? 'Измените даты или тип контента, чтобы увидеть другие сеансы.'
                  : 'Здесь появятся сеансы просмотра из библиотеки. Ручные отметки в историю не попадают.'
            actions: [root.hasFilter
                      ? {label: 'Сбросить фильтр', glyph: 'close', primary: true, action: 'reset'}
                      : {label: 'Открыть библиотеку', glyph: 'video_library', primary: true, action: 'open'}]
            onActionTriggered: root.hasFilter ? root.resetFilter() : app.navigate('library')
        }
        delegate: Item {
            id: entry
            required property int index
            required property var modelData
            readonly property bool first: !index || list.log.rows[index - 1]?.day !== modelData.day
            width: list.width - 12; height: first ? (index ? 158 : 146) : 100
            Text {
                y: entry.index ? 12 : 0
                visible: entry.first
                text: entry.modelData.day; color: app.theme.colors.ink; font.family: T.family; font.pixelSize: 21; font.weight: Font.DemiBold
            }
            RowLayout {
                anchors.bottom: parent.bottom; width: parent.width; height: 100; spacing: 16
                Text { text: entry.modelData.clock; color: app.theme.colors.muted; font.family: T.family; font.pixelSize: 16 }
                Item {
                    Layout.preferredWidth: 24; Layout.fillHeight: true
                    Rectangle { anchors.horizontalCenter: parent.horizontalCenter; width: 2; height: parent.height; color: app.theme.colors.raised }
                    Rectangle { anchors.centerIn: parent; width: 12; height: 12; radius: 6; color: entry.modelData.finished ? app.theme.colors.green : app.theme.colors.accent }
                }
                Button {
                    id: card
                    Layout.fillWidth: true; Layout.preferredHeight: 90; padding: 0
                    enabled: entry.modelData.available
                    Accessible.name: entry.modelData.title + ' ' + entry.modelData.label
                    onClicked: app.openShow(entry.modelData.series)
                    background: Rectangle {
                        radius: 13; color: card.hovered ? app.theme.colors.raised : app.theme.colors.panelAlt
                        border.color: card.visualFocus ? app.theme.colors.accent : 'transparent'
                    }
                    contentItem: RowLayout {
                        spacing: 18
                        Poster {
                            Layout.preferredWidth: 60; Layout.preferredHeight: 90
                            path: entry.modelData.poster; imageRadius: 10
                            UiIcon { visible: !parent.path; anchors.centerIn: parent; glyph: 'movie'; color: app.theme.colors.accent }
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            Text {
                                Layout.fillWidth: true; textFormat: Text.PlainText
                                text: entry.modelData.title; color: app.theme.colors.ink; font.family: T.family
                                font.pixelSize: 18; font.weight: Font.DemiBold; elide: Text.ElideRight
                            }
                            Text {
                                Layout.fillWidth: true; textFormat: Text.PlainText
                                text: entry.modelData.label + (card.enabled ? '' : '   ·   Нет в библиотеке')
                                color: app.theme.colors.muted; font.family: T.family; font.pixelSize: 14; elide: Text.ElideRight
                            }
                        }
                        Tag { visible: entry.modelData.finished; text: 'Досмотрено'; ink: app.theme.colors.green }
                        Text { text: entry.modelData.duration; color: app.theme.colors.ink2; font.family: T.family; font.pixelSize: 16 }
                        UiIcon { Layout.rightMargin: 16; glyph: card.enabled ? 'chevron_right' : ''; color: app.theme.colors.muted }
                    }
                }
            }
        }
        footer: UiButton { visible: root.log.more; text: 'Показать ещё'; onClicked: app.moreHistory() }
    }
}
