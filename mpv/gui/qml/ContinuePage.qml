import QtQuick
import QtQuick.Layouts
import 'theme.js' as T

ColumnLayout {
    id: page
    signal foldersRequested()

    readonly property bool hasShows: app.counts.continue > 0
    readonly property int otherCount: Math.max(0, app.counts.continue - 1)
    property int revision: 0
    Connections {
        target: app
        function onContinueShowsChanged() { page.revision++ }
    }
    function cardAt(index, revision) { return app.continueCard(index) }
    property int offset: 0
    readonly property int capacity: Math.max(1, Math.min(7, Math.floor((width + 16) / 184)))
    readonly property int lastOffset: Math.max(0, otherCount - capacity)
    onLastOffsetChanged: offset = Math.min(offset, lastOffset)

    spacing: 0

    // Ошибка загрузки библиотеки
    EmptyState {
        visible: !app.loading && app.libraryError.length > 0 && !page.hasShows
        Layout.fillWidth: true
        Layout.topMargin: 20
        iconName: 'error_outline'
        title: (app.translations['Не удалось загрузить библиотеку'] || 'Не удалось загрузить библиотеку')
        text: app.libraryError
        hint: (app.translations['Проверьте пути в разделе «Папки библиотеки».'] || 'Проверьте пути в разделе «Папки библиотеки».')
        actions: [{ label: (app.translations['Повторить'] || 'Повторить'), glyph: 'refresh', primary: true, action: 'retry' }]
        onActionTriggered: function (action) { if (action === 'retry') app.manualRefresh() }
    }

    // Пустое состояние
    EmptyState {
        visible: !app.loading && app.libraryError.length === 0 && !page.hasShows
        Layout.fillWidth: true
        Layout.topMargin: 20
        iconName: 'history'
        title: app.counts.all > 0 ? (app.translations['Пока нечего продолжить'] || 'Пока нечего продолжить') : (app.translations['Библиотека пуста'] || 'Библиотека пуста')
        text: app.counts.all > 0
              ? (app.translations['Запустите видео из библиотеки или откройте файл в mpv — прогресс появится здесь автоматически.'] || 'Запустите видео из библиотеки или откройте файл в mpv — прогресс появится здесь автоматически.')
              : (app.translations['Проверьте папки с видео. Когда начнёте просмотр, здесь появится кнопка «Продолжить».'] || 'Проверьте папки с видео. Когда начнёте просмотр, здесь появится кнопка «Продолжить».')
        actions: [
            { label: (app.translations['Открыть библиотеку'] || 'Открыть библиотеку'), glyph: 'video_library', primary: app.counts.all > 0, action: 'library' },
            { label: (app.translations['Выбрать папки'] || 'Выбрать папки'), glyph: 'folder_open', primary: !app.counts.all, action: 'folders' }
        ]
        onActionTriggered: function (action) {
            if (action === 'library') app.navigate('library')
            else if (action === 'folders') page.foldersRequested()
        }
    }

    // Hero последнего начатого видео
    HeroBanner {
        visible: page.hasShows
        Layout.fillWidth: true
        show: app.latestCard
    }

    // Остальные начатые видео (карусель постеров)
    ColumnLayout {
        visible: page.otherCount > 0
        Layout.fillWidth: true
        Layout.topMargin: 24
        spacing: 14

        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            Text {
                Layout.fillWidth: true
                text: (app.translations['Ещё смотрите'] || 'Ещё смотрите')
                color: app.theme.colors.ink
                font.family: T.family
                font.pixelSize: 24
                font.weight: Font.Bold
                font.letterSpacing: -0.4
            }
            IconButton {
                visible: page.lastOffset > 0
                glyph: 'chevron_left'
                hint: (app.translations['Назад'] || 'Назад')
                flatStyle: true
                enabled: page.offset > 0
                onClicked: page.offset = Math.max(0, page.offset - 1)
            }
            IconButton {
                visible: page.lastOffset > 0
                glyph: 'chevron_right'
                hint: (app.translations['Далее'] || 'Далее')
                flatStyle: true
                enabled: page.offset < page.lastOffset
                onClicked: page.offset = page.offset + 1
            }
        }

        Row {
            id: cardsRow
            Layout.fillWidth: true
            spacing: 16

            Repeater {
                model: Math.min(page.capacity, page.otherCount)
                ResumeCard {
                    required property int index
                    show: page.cardAt(page.offset + 1 + index, page.revision)
                    width: Math.min(208, (page.width + cardsRow.spacing) / page.capacity - cardsRow.spacing)
                }
            }
        }
    }

    // Read only the visible slice, also when the library changes without changing size.
    readonly property var suggestions: {
        const cards = []
        if (!hasShows || otherCount > 0) return cards
        const current = app.latestCard.id
        const limit = Math.min(app.librarySize, capacity + 1)
        for (let i = 0; i < limit && cards.length < capacity; ++i) {
            const card = app.libraryCard(i)
            if (card.id && card.id !== current) cards.push(card)
        }
        return cards
    }
    ColumnLayout {
        visible: page.suggestions.length > 0
        Layout.fillWidth: true
        Layout.topMargin: 16
        spacing: 12
        Text {
            text: app.translations['Из вашей библиотеки'] || 'Из вашей библиотеки'
            color: app.theme.colors.ink
            font.family: T.family
            font.pixelSize: 21
            font.weight: Font.Bold
        }
        Row {
            spacing: 16
            Repeater {
                model: page.suggestions
                PosterCard {
                    required property var modelData
                    show: modelData
                    width: Math.min(208, (page.width + 16) / page.capacity - 16)
                }
            }
        }
    }

    ReleasePanel {
        Layout.fillWidth: true
        Layout.topMargin: 24
        visible: events.length > 0
    }
}
