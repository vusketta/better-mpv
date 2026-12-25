import QtQuick

MouseArea {
    id: area
    focus: visible
    onActiveFocusChanged: if (!activeFocus) releaseBlur()
    readonly property var host: Window.window
    cursorShape: host && host.cinema && !host.controlsShown ? Qt.BlankCursor : Qt.PointingHandCursor
    acceptedButtons: Qt.LeftButton
    onPressed: forceActiveFocus()
    onClicked: single.restart()
    onDoubleClicked: {
        single.stop()
        host.setCinema(!host.cinema)
    }
    Timer {
        id: single
        interval: Qt.styleHints.mouseDoubleClickInterval
        onTriggered: if (area.visible) app.togglePause()
    }
    property bool holdingBlur: false
    function releaseBlur() {
        if (holdingBlur) app.videoKey('h-up')
        holdingBlur = false
    }
    onVisibleChanged: if (!visible) releaseBlur()
    Keys.onReleased: function(event) {
        if (!event.isAutoRepeat && (event.key === Qt.Key_H || event.key === 0x420))
            releaseBlur()
    }
    Keys.onPressed: function(event) {
        if (event.modifiers & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier)) return
        if (event.key === Qt.Key_H || event.key === 0x420) {
            if (!holdingBlur && !event.isAutoRepeat) app.videoKey('h-down')
            holdingBlur = true
            event.accepted = true
            return
        }
        if (event.key === Qt.Key_B || event.key === 0x418) {
            if (!event.isAutoRepeat) app.videoKey('b')
            event.accepted = true
            return
        }
        const key = { [Qt.Key_Left]: 'LEFT', [Qt.Key_Right]: 'RIGHT',
                      [Qt.Key_Up]: 'UP', [Qt.Key_Down]: 'DOWN',
                      [Qt.Key_F6]: 'F6', [Qt.Key_F7]: 'F7', [Qt.Key_F8]: 'F8',
                      [Qt.Key_Return]: 'ENTER', [Qt.Key_Escape]: 'ESC' }[event.key] || event.text
        if (key) app.videoKey(key)
    }
}
