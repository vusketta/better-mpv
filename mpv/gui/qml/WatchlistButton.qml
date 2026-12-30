import QtQuick

IconButton {
    id: button
    required property string showKey
    objectName: 'bookmark-' + showKey
    enabled: showKey.length > 0
    checked: !!Window.window && Window.window.bookmarks[showKey] === true
    glyph: checked ? 'bookmark' : 'bookmark_border'
    contentItem: UiIcon { glyph: button.glyph; color: button.ink }
    hint: checked ? win.tr('Убрать из отложенного')
                  : win.tr('Отложить')
    onClicked: app.toggleWatchlist(showKey)
}
