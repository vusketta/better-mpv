import QtQuick
import QtQuick.Controls.Basic

Row {
    id: row
    required property var show
    readonly property string showKey: String(show && show.id || '')
    readonly property var info: {
        const revision = app.downloadRevision
        // Refresh on metadata changes even if the same show ID is retained.
        const key = show && show.id
        return key ? app.titleLinkInfo(key) : ({})
    }
    spacing: 6
    IconButton {
        objectName: 'card-tmdb-' + row.showKey
        enabled: !!row.info.tmdbAvailable
        implicitWidth: 68
        implicitHeight: 32
        // Preserve the bundled wordmark's aspect ratio; keep the whole button focusable.
        text: tmdbLogo.status === Image.Error ? 'TMDB' : ''
        Image {
            id: tmdbLogo
            objectName: 'card-tmdb-logo-' + row.showKey
            anchors.centerIn: parent
            width: parent.width - 12
            height: parent.height - 8
            source: 'media/tmdb-blue-short.svg'
            fillMode: Image.PreserveAspectFit
            readonly property bool ready: status === Image.Ready
            Accessible.ignored: true
        }
        hint: win.tr('Открыть на TMDB')
        flatStyle: true
        ToolTip.visible: (hovered || visualFocus) && hint.length > 0
        onClicked: app.openTitleTmdb(row.showKey)
    }
    IconButton {
        objectName: 'card-download-' + row.showKey
        enabled: !!row.showKey
        implicitWidth: 36
        implicitHeight: 32
        glyph: 'file_download'
        hint: row.info.customUrl ? win.tr('Открыть сохранённую ссылку')
            : win.tr('Поиск для скачивания в {}').replace('{}', row.info.defaultSource === 'rutracker' ? 'RuTracker' : 'The Pirate Bay')
        flatStyle: true
        ToolTip.visible: (hovered || visualFocus) && hint.length > 0
        onClicked: app.openTitleDownload(row.showKey)
    }
}
