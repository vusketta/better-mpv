import QtQuick

IconButton {
    required property string showKey
    objectName: 'bookmark-' + showKey
    enabled: showKey.length > 0
    checked: !!Window.window && Window.window.bookmarks[showKey] === true
    glyph: checked ? 'bookmark' : 'bookmark_border'
    hint: checked ? (app.translations['Убрать из отложенного'] || 'Убрать из отложенного')
                  : (app.translations['Отложить'] || 'Отложить')
    onClicked: app.toggleWatchlist(showKey)
}
