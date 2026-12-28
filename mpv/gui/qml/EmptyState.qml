import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

Item {
    id: root
    property string iconName: ''
    property string title: ''
    property string text: ''
    property string hint: ''
    property var actions: []
    signal actionTriggered(string action)

    property bool compact: false
    property bool centerActions: false
    readonly property bool illustrated: !app.search.trim() && iconName !== 'error_outline'
    readonly property bool cinema: app.theme.themeId === 'cinema'
    readonly property var folders: visible && app.page === 'continue' ? app.libraryRoots : []
    readonly property bool showFolders: app.page === 'continue' && illustrated && folders.length > 0
    readonly property real footerHeight: cinema && showFolders ? 88 : 0
    readonly property real coverHeight: height - footerHeight
    readonly property real inset: Math.min(42, Math.round(width * 0.032))
    readonly property real copyWidth: Math.max(344, Math.min(585, width * 0.46))
    implicitHeight: Math.max(cinema ? 360 : 420,
        Window.height - (cinema ? (app.page === 'continue' ? 154 : app.page === 'player' ? 258 : 218) : 188),
        words.height + (cinema ? footerHeight + 48 : (showFolders ? 122 : 42)))

    Loader {
        anchors.fill: parent
        active: root.visible && root.illustrated && !root.cinema
        sourceComponent: Component { NightSky {} }
    }
    Item {
        visible: root.cinema && root.illustrated
        width: parent.width
        height: root.coverHeight
        Image {
            id: art
            anchors.right: parent.right
            width: parent.width - root.copyWidth - root.inset
            height: parent.height
            fillMode: Image.PreserveAspectCrop
            clip: true
            asynchronous: true
            source: root.cinema && root.illustrated && root.visible ? Qt.resolvedUrl('media/cinema.png') : ''
        }
        FilmEdge { anchors.right: art.left; height: parent.height }
    }

    Column {
        id: words
        readonly property int alignment: root.illustrated ? Text.AlignLeft : Text.AlignHCenter
        width: root.cinema ? (root.illustrated ? root.copyWidth - root.inset : Math.min(root.width, 660))
                           : Math.min(root.width, root.illustrated ? Math.max(470, root.width * 0.51) : 660)
        x: root.illustrated ? (root.cinema ? 0 : root.width * 0.035) : (root.width - width) / 2
        y: root.cinema ? Math.max(0, (root.coverHeight - height) / 2)
                       : Math.max(0, (root.height - height - (root.showFolders ? 80 : 0)) / 2)
        spacing: root.compact ? 8 : root.cinema ? (app.page === 'player' && Window.height < 760 ? 12 : 20) : 16
        UiIcon {
            visible: !root.illustrated && !root.compact
            anchors.horizontalCenter: parent.horizontalCenter
            size: 60
            color: app.theme.colors.accent
            glyph: root.iconName
        }
        Text {
            width: parent.width
            textFormat: Text.PlainText
            horizontalAlignment: words.alignment
            text: root.title
            color: root.cinema && root.illustrated ? app.theme.colors.accent : app.theme.colors.ink
            font.family: T.display
            font.capitalization: root.cinema && root.illustrated ? Font.AllUppercase : Font.MixedCase
            font.pixelSize: root.compact ? 29 : root.cinema ? (root.illustrated ? Math.min(82, width * 0.148) : 45)
                                         : (root.illustrated ? Math.min(width * 0.112, 62) : 37)
            lineHeightMode: Text.FixedHeight
            lineHeight: root.cinema ? Math.round(font.pixelSize * 1.12) : Math.round(font.pixelSize * 1.2)
            bottomPadding: root.cinema ? font.pixelSize * 0.08 : 0
            font.weight: Font.Bold
            font.letterSpacing: -1.6
            wrapMode: Text.Wrap
        }
        Text {
            width: Math.min(parent.width, 440)
            x: root.illustrated ? 0 : (parent.width - width) / 2
            horizontalAlignment: words.alignment
            text: root.text
            textFormat: Text.PlainText
            color: app.theme.colors.ink2
            font.family: T.family
            font.pixelSize: root.compact ? 14 : root.cinema ? 16 : 17
            lineHeight: root.cinema ? 1.25 : 1.32
            wrapMode: Text.Wrap
            maximumLineCount: 5
            elide: Text.ElideRight
        }
        Flow {
            width: parent.width
            topPadding: 9
            spacing: 10
            leftPadding: {
                if (root.illustrated || (!root.centerActions && buttons.count !== 1)) return 0
                let total = 0
                for (let i = 0; i < buttons.count; ++i) {
                    const button = buttons.itemAt(i)
                    if (button) total += button.width + (i ? spacing : 0)
                }
                return Math.max(0, (width - total) / 2)
            }
            Repeater {
                id: buttons
                model: root.actions
                UiButton {
                    required property var modelData
                    objectName: modelData.objectName || ''
                    text: modelData.label
                    implicitHeight: root.compact ? 40 : 50
                    glyph: modelData.glyph || ''
                    primary: !!modelData.primary
                    width: Math.min(implicitWidth, parent.width)
                    enabled: modelData.enabled !== false &&
                             (modelData.action !== 'rescan' || !app.rescanBusy) &&
                             (modelData.action !== 'retry' || !app.refreshBusy)
                    onClicked: root.actionTriggered(modelData.action)
                }
            }
        }
        Text {
            visible: root.hint !== ''
            width: parent.width
            text: root.hint
            font.family: T.family
            font.pixelSize: 13
            color: app.theme.colors.muted
            wrapMode: Text.Wrap
            horizontalAlignment: words.alignment
        }
    }

    Rectangle {
        visible: root.cinema && root.showFolders
        y: root.coverHeight + 12
        width: root.width
        height: 1
        color: app.theme.colors.line
    }
    RowLayout {
        visible: root.showFolders
        anchors.bottom: parent.bottom
        width: parent.width
        spacing: 14
        Repeater {
            model: root.folders.slice(0, root.cinema && root.width >= 950 ? 3 : 2)
            Button {
                id: folder
                required property var modelData
                Layout.fillWidth: true
                Layout.preferredWidth: 1
                implicitHeight: 60
                hoverEnabled: true
                Accessible.name: modelData.path
                background: Rectangle {
                    radius: T.radius
                    color: folder.hovered || folder.visualFocus
                        ? (root.cinema ? app.theme.colors.hover : app.theme.colors.raised) : T.transparent
                }
                contentItem: RowLayout {
                    spacing: root.cinema ? 8 : 12
                    UiIcon { glyph: 'folder_open'; size: 26; color: app.theme.colors.accent }
                    ColumnLayout {
                        spacing: 1
                        Text {
                            text: folder.modelData.kind === 'movie' ? (app.translations['Фильмы'] || 'Фильмы') : folder.modelData.kind === 'anime' ? (app.translations['Аниме'] || 'Аниме') : (app.translations['Сериалы'] || 'Сериалы')
                            color: app.theme.colors.ink
                            font.family: T.family
                            font.weight: Font.DemiBold
                            font.pixelSize: 16
                        }
                        Text {
                            Layout.fillWidth: true
                            text: folder.modelData.path
                            textFormat: Text.PlainText
                            elide: Text.ElideMiddle
                            color: app.theme.colors.muted
                            font.family: T.family
                            font.pixelSize: root.cinema ? 13 : 14
                        }
                    }
                    Text {
                        text: folder.modelData.exists ? (app.translations['Найдено'] || 'Найдено') : (app.translations['Нет папки'] || 'Нет папки')
                        color: folder.modelData.exists ? app.theme.colors.green
                            : (root.cinema ? app.theme.colors.danger : app.theme.colors.muted)
                        font.family: T.family
                        font.pixelSize: root.cinema ? 13 : 14
                    }
                    UiIcon { glyph: 'chevron_right'; color: app.theme.colors.muted }
                }
                onClicked: root.Window.window.openLibraryFolders()
            }
        }
    }
}
