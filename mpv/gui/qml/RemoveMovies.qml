import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

Popup {
    id: dialog
    property var movies: []
    function ask(selection) {
        if (!selection.length) return
        movies = selection
        erase.checked = false
        open()
    }

    parent: Overlay.overlay
    anchors.centerIn: parent
    width: Math.min(570, parent.width - 48)
    padding: 24
    modal: true
    focus: true
    onOpened: cancel.forceActiveFocus()
    background: Rectangle {
        radius: 18
        color: app.theme.colors.panel
        border.color: app.theme.colors.raisedHover
    }
    component Copy: Text {
        Layout.fillWidth: true
        font.family: T.family
        font.pixelSize: 15
        color: app.theme.colors.ink
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
    }
    contentItem: ColumnLayout {
        spacing: 16
        Copy {
            text: app.translations['Убрать из библиотеки?'] || 'Убрать из библиотеки?'
            font.bold: true
            font.pixelSize: 22
        }
        Copy {
            visible: dialog.movies.length > 1
            text: (app.translations['Отсутствующих фильмов: '] || 'Отсутствующих фильмов: ') + dialog.movies.length
            color: app.theme.colors.muted
        }
        ListView {
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(200, contentHeight)
            clip: true
            spacing: 8
            model: dialog.movies
            ScrollBar.vertical: ScrollBar {}
            delegate: Copy {
                required property var modelData
                width: ListView.view.width - 16
                text: modelData.title
                font.bold: true
            }
        }
        Copy {
            text: app.translations['Видеофайлы останутся без изменений.'] || 'Видеофайлы останутся без изменений.'
            color: app.theme.colors.muted
        }
        CheckBox {
            id: erase
            objectName: 'erase-watch-data'
            text: app.translations['Также удалить историю просмотра и прогресс'] || 'Также удалить историю просмотра и прогресс'
            font.family: T.family
            font.pixelSize: 15
        }
        Copy {
            visible: erase.checked
            text: app.translations['История и прогресс будут удалены безвозвратно.'] || 'История и прогресс будут удалены безвозвратно.'
            color: app.theme.colors.danger
        }
        RowLayout {
            Layout.alignment: Qt.AlignRight
            spacing: 12
            UiButton {
                id: cancel
                objectName: 'cancel-removal'
                text: app.translations['Отмена'] || 'Отмена'
                onClicked: dialog.close()
            }
            UiButton {
                objectName: 'confirm-removal'
                text: app.translations['Убрать из библиотеки'] || 'Убрать из библиотеки'
                ink: app.theme.colors.danger
                enabled: !app.scanActive
                onClicked: {
                    const ids = dialog.movies.map(movie => movie.id)
                    const clearHistory = erase.checked
                    dialog.close()
                    app.removeMissingMovies(ids, clearHistory)
                }
            }
        }
    }
}
