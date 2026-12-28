import QtQuick
import QtQuick.Controls.Basic

Row {
    id: row
    required property var show
    readonly property string showKey: String(show && show.id || '')
    readonly property var info: {
        const revision = app.downloadRevision
        const update = show
        return row.showKey ? app.titleLinkInfo(row.showKey) : ({})
    }
    function tr(key) { return app.translations[key] || key }
    spacing: 6
    IconButton {
        objectName: 'card-tmdb-' + row.showKey
        enabled: !!row.info.tmdbAvailable
        implicitWidth: 68
        implicitHeight: 32
        text: 'TMDB'
        hint: row.tr('Открыть на TMDB')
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
        hint: row.info.customUrl ? row.tr('Открыть сохранённую ссылку')
            : row.tr('Поиск для скачивания в {}').replace('{}', row.info.defaultSource === 'rutracker' ? 'RuTracker' : 'The Pirate Bay')
        flatStyle: true
        ToolTip.visible: (hovered || visualFocus) && hint.length > 0
        onClicked: app.openTitleDownload(row.showKey)
    }
}
