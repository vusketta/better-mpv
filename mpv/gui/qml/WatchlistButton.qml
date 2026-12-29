import QtQuick

IconButton {
    required property string showKey
    objectName: 'bookmark-' + showKey
    enabled: showKey.length > 0
    checked: !!Window.window && Window.window.bookmarks[showKey] === true
    glyph: checked ? 'bookmark' : 'bookmark_border'
    hint: checked ? win.tr('Убрать из отложенного')
                  : win.tr('Отложить')
    onClicked: app.toggleWatchlist(showKey)
}
