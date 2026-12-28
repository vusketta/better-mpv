import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

Popup {
    id: dialog
    objectName: "anime-binding-dialog"
    parent: Overlay.overlay
    anchors.centerIn: parent
    width: Math.min(650, parent.width - 48)
    height: Math.min(618, parent.height - 36)
    readonly property bool compact: height < 540
    padding: compact ? 12 : 20
    modal: true
    focus: true
    required property string showId
    required property var info
    property int requestId: 0
    property int selected: 0
    property var matches: []
    property string message: ''
    function tr(s) { return app.translations[s] || s }
    function search() {
        if (!query.text.trim() || !app.features.online) return
        matches = []
        selected = 0
        message = ''
        requestId = app.searchAnime(query.text)
    }
    function save() {
        const link = {media: selected, first: Number(first.text),
                      season: Number(season.text), episode: Number(episode.text),
                      localSeason: Number(localSeason.text), localEpisode: Number(localEpisode.text)}
        if (app.bindAnime(showId, link)) close()
        else { matches = []; message = tr('Проверьте номера серий и сезонов') }
    }
    onOpened: {
        const link = info.link || {}
        selected = link.media || 0
        matches = []
        message = ''
        requestId = 0
        query.text = info.query || ''
        first.text = String(link.first || 1)
        season.text = String(link.season || info.season || 1)
        episode.text = String(link.episode || 1)
        localSeason.text = String(link.localSeason || info.season || 1)
        localEpisode.text = String(link.localEpisode || 1)
        query.forceActiveFocus()
        query.selectAll()
    }
    onClosed: requestId = 0
    onShowIdChanged: if (visible) close()
    Connections {
        target: app
        function onAnimeResults(serial, items, error) {
            if (serial !== dialog.requestId) return
            dialog.requestId = 0
            dialog.matches = items
            dialog.message = error ? dialog.tr('Не удалось получить данные AniList') :
                !items.length ? dialog.tr('Ничего не найдено') : ''
        }
        function onOptionsChanged() { if (!app.features.online) dialog.requestId = 0 }
    }
    background: Rectangle { radius: T.radius; color: app.theme.colors.panelAlt }
    Overlay.modal: Rectangle { color: app.theme.colors.overlay }
    component LabelText: Text {
        color: app.theme.colors.ink
        font.family: T.family; font.pixelSize: 15
    }
    component Field: TextField {
        Layout.preferredHeight: dialog.compact ? 32 : 40
        Layout.preferredWidth: 86
        font.family: T.family; font.pixelSize: 15
        color: app.theme.colors.ink
        selectByMouse: true
        validator: IntValidator { bottom: 1; top: 99999 }
        maximumLength: 5
        background: Rectangle {
            radius: T.radius; color: app.theme.colors.bg
            border.color: parent.activeFocus ? app.theme.colors.accent : app.theme.colors.line
        }
    }
    contentItem: ColumnLayout {
        spacing: dialog.compact ? 4 : 8
        RowLayout {
            LabelText {
                Layout.fillWidth: true; font.bold: true; font.pixelSize: 22
                text: dialog.tr('Расписание AniList') + (dialog.selected ? '  #' + dialog.selected : '')
            }
            IconButton { glyph: 'close'; hint: dialog.tr('Закрыть'); onClicked: dialog.close() }
        }
        LabelText {
            text: app.features.online ? dialog.tr('Выберите сезон по названию или ID AniList') :
                dialog.tr('Для поиска включите онлайн-функции')
        }
        RowLayout {
            Field {
                id: query; objectName: 'animeQuery'
                Layout.fillWidth: true; maximumLength: 200; validator: null
                Accessible.name: dialog.tr('Название или ID AniList')
                onAccepted: if (!dialog.requestId) dialog.search()
                onTextEdited: {
                    dialog.requestId = 0
                    dialog.matches = []
                    dialog.selected = 0
                    dialog.message = ''
                }
            }
            UiButton {
                text: dialog.tr('Найти'); objectName: 'animeSearch'
                enabled: app.features.online && !!query.text.trim() && !dialog.requestId
                onClicked: dialog.search()
            }
        }
        ListView {
            Layout.fillWidth: true; Layout.fillHeight: true; clip: true
            Layout.minimumHeight: 40  // At least one complete, clickable search match.
            model: dialog.matches
            spacing: 3
            ScrollBar.vertical: ScrollBar {}
            delegate: UiButton {
                required property var modelData
                required property int index
                objectName: 'animeMatch-' + index
                width: ListView.view.width - 12; height: 38
                checked: dialog.selected === modelData.media
                text: modelData.label; alignStart: true
                onClicked: dialog.selected = modelData.media
                ToolTip.visible: hovered; ToolTip.text: text
            }
            LabelText {
                anchors.centerIn: parent
                text: dialog.requestId ? dialog.tr('Поиск…') : dialog.message
                visible: !dialog.matches.length || !!dialog.message
            }
        }
        LabelText {
            Layout.fillWidth: true; wrapMode: Text.Wrap
            text: dialog.tr('Укажите одну и ту же серию во всех трёх системах. Следующие номера рассчитаются автоматически.')
        }
        GridLayout {
            columns: 3; columnSpacing: 18; rowSpacing: 4
            LabelText { text: '' }
            LabelText { text: dialog.tr('Сезон') }
            LabelText { text: dialog.tr('Серия') }
            LabelText { text: 'AniList' }
            LabelText { text: '—' }
            Field { id: first; Accessible.name: 'AniList · ' + dialog.tr('Серия') }
            LabelText { text: 'TMDB' }
            Field { id: season; Accessible.name: 'TMDB · ' + dialog.tr('Сезон') }
            Field { id: episode; Accessible.name: 'TMDB · ' + dialog.tr('Серия') }
            LabelText { text: dialog.tr('В библиотеке') }
            Field { id: localSeason; Accessible.name: dialog.tr('Сезон в библиотеке') }
            Field { id: localEpisode; objectName: 'animeLocalEpisode'; Accessible.name: dialog.tr('Серия в библиотеке') }
        }
        RowLayout {
            UiButton {
                visible: !!dialog.info.link?.media
                text: dialog.tr('Отвязать AniList')
                onClicked: if (app.bindAnime(dialog.showId, {})) dialog.close()
            }
            Item { Layout.fillWidth: true }
            UiButton {
                primary: true; text: dialog.tr('Сохранить'); objectName: 'animeSave'
                enabled: !!dialog.selected && first.acceptableInput && season.acceptableInput &&
                    episode.acceptableInput && localSeason.acceptableInput && localEpisode.acceptableInput
                onClicked: dialog.save()
            }
        }
    }
}
