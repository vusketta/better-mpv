import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

Rectangle {
    id: rail
    property bool compact: false
    property bool expandable: false
    signal toggleRequested()
    readonly property var playback: app.playerIndicator
    readonly property bool shortRail: height < 620
    readonly property bool cinema: app.theme.themeId === 'cinema'
    color: app.theme.colors.side

    Rectangle {
        anchors.right: parent.right
        height: parent.height
        width: 1
        color: rail.cinema ? app.theme.colors.line : app.theme.colors.raised
    }

    component Entry: Button {
        id: entry
        required property string section
        required property string glyph
        property int count: -1
        readonly property bool chosen: app.navSection === section
        visible: app.features[section] !== false
        Layout.fillWidth: true
        Layout.preferredHeight: rail.shortRail ? 32 : rail.height < 760 ? 42 : 48
        padding: 0
        hoverEnabled: true
        focusPolicy: Qt.StrongFocus
        activeFocusOnTab: true
        Accessible.name: text + (count >= 0 ? ' (' + count + ')' : '')
        ToolTip.visible: hovered && rail.compact
        ToolTip.text: Accessible.name
        onClicked: app.navigate(section)

        background: Rectangle {
            radius: rail.cinema ? T.radius : height / 2
            color: rail.cinema
                ? (entry.down ? app.theme.colors.raised
                    : entry.chosen ? app.theme.colors.accent
                    : entry.hovered ? app.theme.colors.hover : T.transparent)
                : (entry.down ? app.theme.colors.hover
                    : entry.chosen ? app.theme.colors.tint
                    : entry.hovered ? app.theme.colors.raisedHover : T.transparent)
            border.width: entry.visualFocus ? 2 : 0
            border.color: rail.cinema && entry.chosen ? app.theme.colors.accentInk : app.theme.colors.accent
        }
        contentItem: RowLayout {
            spacing: rail.cinema ? 7 : 9
            UiIcon {
                Layout.leftMargin: rail.compact ? 0 : (rail.cinema ? 10 : 12)
                Layout.alignment: Qt.AlignCenter
                size: rail.cinema ? 20 : 22
                glyph: entry.glyph
                color: entry.chosen && !entry.down
                    ? (rail.cinema ? app.theme.colors.accentInk : app.theme.colors.accent)
                    : (rail.cinema ? app.theme.colors.ink : app.theme.colors.ink2)
            }
            Text {
                visible: !rail.compact
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                text: entry.text
                font.family: T.family
                font.pixelSize: rail.cinema ? 13 : 15
                font.weight: entry.chosen ? (rail.cinema ? Font.ExtraBold : Font.Bold)
                                          : (rail.cinema ? Font.DemiBold : Font.Medium)
                color: entry.chosen && !entry.down
                    ? (rail.cinema ? app.theme.colors.accentInk : app.theme.colors.accent)
                    : (rail.cinema ? app.theme.colors.ink : app.theme.colors.ink2)
                wrapMode: Text.WordWrap
                maximumLineCount: 2
                elide: Text.ElideRight
            }
            Rectangle {
                visible: rail.cinema && !rail.compact && entry.count >= 0
                Layout.rightMargin: 9
                implicitWidth: Math.max(23, number.implicitWidth + 10)
                implicitHeight: 20
                color: entry.chosen && !entry.down ? app.theme.colors.bg : T.transparent
                border.color: entry.chosen ? T.transparent : app.theme.colors.line
                radius: 2
                Text {
                    id: number
                    anchors.centerIn: parent
                    text: entry.count
                    color: entry.chosen ? app.theme.colors.accent : app.theme.colors.muted
                    font.family: T.mono
                    font.pixelSize: 13
                    font.bold: true
                }
            }
            Text {
                visible: !rail.cinema && !rail.compact && entry.count >= 0
                Layout.rightMargin: 12
                text: entry.count
                color: entry.chosen ? app.theme.colors.accent : app.theme.colors.muted
                font.family: T.family
                font.pixelSize: 14
                font.weight: Font.DemiBold
            }
        }
    }

    component GroupTitle: RowLayout {
        id: group
        required property string label
        Layout.fillWidth: true
        Layout.preferredHeight: rail.shortRail ? 13 : rail.height < 780 ? 20 : 29
        spacing: 10
        Text {
            visible: !rail.compact
            text: group.label
            Layout.leftMargin: 10
            font.family: T.mono
            font.pixelSize: 12
            font.bold: true
            font.letterSpacing: 1.5
            color: app.theme.colors.muted
        }
        Rectangle { Layout.fillWidth: true; height: 1; color: app.theme.colors.line }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: rail.shortRail ? 7 : rail.cinema ? (rail.compact ? 10 : 14) : (rail.compact ? 11 : 17)
        spacing: rail.shortRail ? 2 : rail.cinema ? (rail.height < 780 ? 2 : 4) : (rail.height < 790 ? 4 : 7)

        Row {
            Layout.alignment: Qt.AlignHCenter
            Layout.topMargin: rail.shortRail ? 4 : 13
            Layout.bottomMargin: rail.shortRail ? 3 : rail.cinema ? (rail.height < 780 ? 8 : 14) : (rail.height < 790 ? 9 : 22)
            spacing: 9
            IconButton {
                visible: rail.expandable
                glyph: rail.compact ? 'menu' : 'menu_open'
                hint: app.translations['Боковая панель'] || 'Боковая панель'
                flatStyle: true
                implicitWidth: 40
                implicitHeight: rail.shortRail ? 32 : 40
                onClicked: rail.toggleRequested()
            }
            Rectangle {
                visible: !rail.expandable
                height: rail.shortRail ? 32 : 39
                width: rail.shortRail ? 32 : 39
                radius: rail.cinema ? T.radius : 20
                color: app.theme.colors.accent
                UiIcon { anchors.centerIn: parent; glyph: 'play_arrow'; size: 29; color: app.theme.colors.bg }
            }
            Text {
                visible: !rail.compact
                anchors.verticalCenter: parent.verticalCenter
                text: 'BetterMPV'
                font.family: T.display
                font.pixelSize: 27
                font.weight: Font.Bold
                font.letterSpacing: -1
                color: app.theme.colors.ink
            }
        }
        GroupTitle { visible: rail.cinema; label: (app.translations['МЕДИАТЕКА'] || 'МЕДИАТЕКА') }
        Entry { section: 'recent'; glyph: 'new_releases'; text: (app.translations['Недавно добавлено'] || 'Недавно добавлено') }
        Entry { section: 'calendar'; glyph: 'calendar_month'; text: app.translations['Календарь'] || 'Календарь' }
        GroupTitle { visible: rail.cinema && (app.features.history !== false || app.features.stats !== false); label: (app.translations['ПРОСМОТР'] || 'ПРОСМОТР') }
        Entry { section: 'picks'; glyph: 'star'; text: app.translations['Рекомендации'] || 'Рекомендации' }
        Entry { section: 'history'; glyph: 'schedule'; text: (app.translations['История'] || 'История'); Layout.topMargin: rail.cinema ? 0 : rail.shortRail ? 4 : 14 }
        Entry { section: 'stats'; glyph: 'bar_chart'; text: (app.translations['Статистика'] || 'Статистика') }
        GroupTitle { visible: rail.cinema; label: (app.translations['УПРАВЛЕНИЕ'] || 'УПРАВЛЕНИЕ') }
        Entry { section: 'player'; glyph: 'live_tv'; text: (app.translations['Сейчас в плеере'] || 'Сейчас в плеере'); Layout.topMargin: rail.cinema ? 0 : rail.shortRail ? 4 : 14 }
        Entry { section: 'storage'; glyph: 'pie_chart'; text: (app.translations['Хранилище'] || 'Хранилище') }
        Entry { section: 'status'; glyph: 'storage'; text: (app.translations['Статус и кэш'] || 'Статус и кэш') }
        Entry { section: 'settings'; glyph: 'settings'; text: (app.translations['Настройки'] || 'Настройки') }

        Item { Layout.fillHeight: true }
        Rectangle { Layout.fillWidth: true; height: 1; color: rail.cinema ? app.theme.colors.line : app.theme.colors.raised }
        IconButton {
            Layout.topMargin: 4
            Layout.fillWidth: true
            alignStart: !rail.compact
            flatStyle: true
            glyph: 'fiber_manual_record'
            ink: rail.playback.connected ? app.theme.colors.green : app.theme.colors.muted
            hint: {
                if (!rail.playback.running) return (app.translations['mpv не запущен'] || 'mpv не запущен')
                if (!rail.playback.connected) return (app.translations['mpv без связи'] || 'mpv без связи')
                if (rail.playback.idle) return (app.translations['mpv без файла'] || 'mpv без файла')
                return rail.playback.paused ? (app.translations['mpv на паузе'] || 'mpv на паузе') : (app.translations['mpv подключён'] || 'mpv подключён')
            }
            text: rail.compact ? '' : hint
            onClicked: app.navigate('player')
        }
    }
}
