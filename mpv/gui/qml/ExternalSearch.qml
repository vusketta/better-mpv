import QtQuick
import QtQuick.Controls.Basic

UiButton {
    id: button
    property string showId: ''
    property bool compact: false
    readonly property string caption: app.translations['Искать в интернете'] || 'Искать в интернете'
    objectName: showId ? 'showExternalSearch' : 'libraryExternalSearch'
    glyph: 'open_in_new'
    text: compact ? '' : caption
    Accessible.name: caption
    ToolTip.visible: compact && hovered && !menu.visible
    ToolTip.text: caption
    ToolTip.delay: 450
    onClicked: menu.open()
    Connections {
        target: app
        function onPageChanged() { menu.close() }
    }
    onVisibleChanged: if (!visible && menu && menu.visible) menu.close()

    Popup {
        id: menu
        y: button.height + 5
        width: 220
        padding: 8
        margins: 10
        focus: true
        modal: true
        onOpened: first.forceActiveFocus()
        onClosed: if (button.visible) button.forceActiveFocus()
        background: Rectangle {
            radius: 16
            color: app.theme.colors.panel
            border.color: app.theme.colors.raisedHover
        }
        contentItem: Column {
            spacing: 4
            UiButton {
                id: first
                width: parent.width
                text: 'RuTracker'
                flatStyle: true
                alignStart: true
                KeyNavigation.down: second
                onClicked: {
                    menu.close()
                    if (button.showId) app.openTrackerForShow(button.showId)
                    else app.openTrackerSearch(app.search)
                }
            }
            UiButton {
                id: second
                width: parent.width
                text: 'The Pirate Bay'
                flatStyle: true
                alignStart: true
                KeyNavigation.up: first
                onClicked: {
                    menu.close()
                    if (button.showId) app.openPirateBayForShow(button.showId)
                    else app.openPirateBaySearch(app.search)
                }
            }
        }
    }
}
