import QtQuick
import QtQuick.Controls.Basic

Row {
    id: row
    required property var show
    property bool compact: false
    readonly property string showKey: String(show && show.id || '')
    readonly property var info: {
        const revision = app.downloadRevision
        // Refresh on metadata changes even if the same show ID is retained.
        const key = show && show.id
        return key ? app.titleLinkInfo(key) : ({})
    }
    spacing: 6
    IconButton {
        id: tmdbButton
        objectName: 'card-tmdb-' + row.showKey
        enabled: !!row.info.tmdbAvailable
        implicitWidth: 68
        implicitHeight: row.compact ? 28 : 32
        // Fixed-size content avoids the generic label, metrics and spinner on every card.
        horizontalPadding: 6
        verticalPadding: 4
        contentItem: Image {
            id: tmdbLogo
            objectName: 'card-tmdb-logo-' + row.showKey
            source: 'media/tmdb-blue-short.svg'
            fillMode: Image.PreserveAspectFit
            readonly property bool ready: status === Image.Ready
            Accessible.ignored: true
            Loader {
                anchors.centerIn: parent
                active: tmdbLogo.status === Image.Error
                sourceComponent: Text {
                    text: 'TMDB'
                    font: tmdbButton.font
                    color: tmdbButton.ink
                }
            }
        }
        hint: win.tr('Открыть на TMDB')
        flatStyle: true
        ToolTip.visible: (hovered || visualFocus) && hint.length > 0
        onClicked: app.openTitleTmdb(row.showKey)
    }
    IconButton {
        id: download
        objectName: 'card-download-' + row.showKey
        enabled: !!row.showKey
        implicitWidth: 36
        implicitHeight: row.compact ? 28 : 32
        glyph: 'file_download'
        contentItem: UiIcon { glyph: download.glyph; color: download.ink }
        hint: row.info.customUrl ? win.tr('Открыть сохранённую ссылку')
            : win.tr('Поиск для скачивания в {}').replace('{}', row.info.defaultSource === 'rutracker' ? 'RuTracker' : 'The Pirate Bay')
        flatStyle: true
        ToolTip.visible: (hovered || visualFocus) && hint.length > 0
        onClicked: app.openTitleDownload(row.showKey)
    }
}
