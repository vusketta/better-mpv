import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs as Dialogs
import QtQuick.Layouts
import 'theme.js' as T

Popup {
    id: editor
    anchors.centerIn: Overlay.overlay
    width: Math.min(780, Overlay.overlay.width - 64)
    padding: 24
    modal: true
    focus: true
    closePolicy: Popup.CloseOnEscape
    Overlay.modal: Rectangle { color: app.theme.colors.bg; opacity: 0.78 }
    background: Rectangle { color: app.theme.colors.panel; radius: T.radiusLg }

    property bool dirty: false
    property string error: ''
    ListModel { id: folders }

    onAboutToShow: {
        folders.clear()
        for (const row of app.configuredFolders())
            folders.append(row)
        dirty = false
        error = ''
        list.contentY = 0
    }

    function choose(index) {
        picker.row = index
        if (index >= 0 && !folders.get(index).missing)
            picker.currentFolder = app.folderUrl(folders.get(index).path)
        picker.open()
    }

    function applySelection(index, url) {
        const row = app.selectedFolder(url)
        if (!row.path) {
            error = (app.translations['Выберите папку на диске.'] || 'Выберите папку на диске.')
            return
        }
        if (index >= 0) {
            row.kind = folders.get(index).kind
            folders.set(index, row)
        } else {
            if (app.page === 'anime' || app.page === 'movie') row.kind = app.page
            folders.append(row)
            Qt.callLater(list.positionViewAtEnd)
        }
        changed()
    }

    function changed() {
        dirty = true
        error = ''
    }

    function save() {
        const rows = []
        for (let i = 0; i < folders.count; ++i) {
            const row = folders.get(i)
            rows.push({ path: row.path, kind: row.kind })
        }
        error = app.saveLibraryFolders(rows)
        if (!error) close()
    }

    Dialogs.FolderDialog {
        id: picker
        property int row: -1
        title: (app.translations['Выберите папку с видео'] || 'Выберите папку с видео')
        onAccepted: editor.applySelection(row, selectedFolder)
    }

    contentItem: ColumnLayout {
        spacing: 16
        RowLayout {
            Layout.fillWidth: true
            Text {
                Layout.fillWidth: true
                text: (app.translations['Папки библиотеки'] || 'Папки библиотеки')
                color: app.theme.colors.ink
                font.family: T.family
                font.pixelSize: 24
                font.weight: Font.Bold
            }
            UiButton {
                text: (app.translations['Добавить папку'] || 'Добавить папку')
                glyph: 'add'
                onClicked: editor.choose(-1)
            }
        }
        Text {
            Layout.fillWidth: true
            text: (app.translations['Для сериалов и аниме нужна подпапка на каждый сериал. Фильмы можно хранить и прямо в выбранной папке.'] || 'Для сериалов и аниме нужна подпапка на каждый сериал. Фильмы можно хранить и прямо в выбранной папке.')
            wrapMode: Text.Wrap
            color: app.theme.colors.ink2
            font.family: T.family
            font.pixelSize: 15
        }

        ListView {
            id: list
            Layout.fillWidth: true
            Layout.preferredHeight: Math.max(72, Math.min(4 * 80 - 8, folders.count * 80 - 8))
            clip: true
            spacing: 8
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { width: 7; policy: ScrollBar.AsNeeded }
            model: folders
            Text {
                anchors.centerIn: parent
                visible: !folders.count
                text: (app.translations['Нет папок для сканирования'] || 'Нет папок для сканирования')
                color: app.theme.colors.muted
                font.family: T.family
                font.pixelSize: 15
            }
            delegate: Rectangle {
                id: entry
                required property int index
                required property string path
                required property string kind
                required property bool missing
                width: list.width - (list.count > 4 ? 12 : 0)
                height: 72
                color: app.theme.colors.panelAlt
                radius: T.radiusLg

                function selectKind(value) {
                    if (kind === value) return
                    folders.setProperty(index, 'kind', value)
                    editor.changed()
                }

                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 16
                    anchors.rightMargin: 8
                    spacing: 8
                    UiIcon { glyph: 'folder'; color: entry.missing ? app.theme.colors.danger : app.theme.colors.accent }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 2
                        Text {
                            Layout.fillWidth: true
                            text: entry.path
                            textFormat: Text.PlainText
                            font.family: T.family
                            font.pixelSize: 15
                            color: app.theme.colors.ink
                            elide: Text.ElideMiddle
                            maximumLineCount: 1
                            ToolTip.visible: truncated && hover.hovered
                            ToolTip.text: entry.path
                            HoverHandler { id: hover }
                        }
                        Text {
                            visible: entry.missing
                            text: (app.translations['Папка недоступна'] || 'Папка недоступна')
                            font.family: T.family
                            font.pixelSize: 13
                            color: app.theme.colors.danger
                        }
                    }
                    Row {
                        UiButton {
                            visible: app.features.movie || entry.kind === 'movie'
                            text: (app.translations['Фильмы'] || 'Фильмы')
                            flatStyle: true
                            checked: entry.kind === 'movie'
                            implicitHeight: 36
                            onClicked: entry.selectKind('movie')
                        }
                        UiButton {
                            text: (app.translations['Сериалы'] || 'Сериалы')
                            flatStyle: true
                            checked: entry.kind === 'series'
                            implicitHeight: 36
                            onClicked: entry.selectKind('series')
                        }
                        UiButton {
                            text: (app.translations['Аниме'] || 'Аниме')
                            flatStyle: true
                            checked: entry.kind === 'anime'
                            implicitHeight: 36
                            onClicked: entry.selectKind('anime')
                        }
                    }
                    UiButton {
                        text: (app.translations['Изменить'] || 'Изменить')
                        implicitHeight: 36
                        onClicked: editor.choose(entry.index)
                    }
                    IconButton {
                        glyph: 'close'
                        hint: (app.translations['Убрать из библиотеки'] || 'Убрать из библиотеки')
                        flatStyle: true
                        onClicked: {
                            folders.remove(entry.index)
                            editor.changed()
                        }
                    }
                }
            }
        }
        Text {
            Layout.fillWidth: true
            text: editor.error || (app.translations['Если убрать папку из библиотеки, видео и история просмотра останутся на диске.'] || 'Если убрать папку из библиотеки, видео и история просмотра останутся на диске.')
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            color: editor.error ? app.theme.colors.danger : app.theme.colors.muted
            font.family: T.family
            font.pixelSize: 14
        }
        RowLayout {
            Layout.alignment: Qt.AlignRight
            spacing: 12
            UiButton {
                text: (app.translations['Отмена'] || 'Отмена')
                flatStyle: true
                onClicked: editor.close()
            }
            UiButton {
                text: app.scanActive ? (app.translations['Сканирую…'] || 'Сканирую…') : (app.translations['Сохранить'] || 'Сохранить')
                primary: true
                enabled: editor.dirty && !app.scanActive
                onClicked: editor.save()
            }
        }
    }
}
