import QtQuick

// Перфорация киноплёнки: используется темой «Киноафиша» в пустых состояниях.
Rectangle {
    id: strip
    color: app.theme.colors.ink
    width: 18
    clip: true
    Column {
        anchors.centerIn: parent
        spacing: 9
        Repeater {
            model: Math.ceil(strip.height / 15)
            Rectangle { width: 9; height: 6; radius: 1; color: app.theme.colors.bg }
        }
    }
}
