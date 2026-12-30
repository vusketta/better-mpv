import QtQuick
import QtQuick.Layouts
import 'theme.js' as T

ColumnLayout {
    id: page
    objectName: 'home-shelf-page'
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
    readonly property int shelfSpacing: 16
    readonly property int targetCardWidth: 208
    readonly property int minimumCardWidth: 168
    // Pick the slot count closest to the established 208px card size, subject
    // to the readable minimum. A fixed seven-card ceiling left an entire
    // empty slot on Full HD and larger windows.
    readonly property int capacity: Math.max(1, Math.min(
        Math.floor((width + shelfSpacing) / (minimumCardWidth + shelfSpacing)),
        Math.round((width + shelfSpacing) / (targetCardWidth + shelfSpacing))))
    readonly property int shelfCardWidth: Math.max(1, Math.min(targetCardWidth,
        Math.floor((width + shelfSpacing) / capacity - shelfSpacing)))
    readonly property int lastOffset: Math.max(0, otherCount - capacity)
    onLastOffsetChanged: offset = Math.min(offset, lastOffset)

    // Keep only cheap numeric slots in each model. Resizing across a slot
    // boundary appends/removes the tail instead of rebuilding all visible
    // card delegates and their poster/focus bindings.
    ListModel { id: resumeSlots }
    ListModel { id: suggestionSlots }
    function resizeSlots(model, count) {
        if (!model) return
        if (model.count > count) model.remove(count, model.count - count)
        while (model.count < count) model.append({slot: model.count})
    }
    readonly property int resumeCount: Math.min(capacity, otherCount)
    onResumeCountChanged: resizeSlots(resumeSlots, resumeCount)
    onSuggestionsChanged: resizeSlots(suggestionSlots, suggestions.length)
    Component.onCompleted: {
        resizeSlots(resumeSlots, resumeCount)
        resizeSlots(suggestionSlots, suggestions.length)
    }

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
                objectName: 'home-resume-back'
                glyph: 'chevron_left'
                hint: (app.translations['Назад'] || 'Назад')
                flatStyle: true
                enabled: page.offset > 0
                onClicked: page.offset = Math.max(0, page.offset - 1)
            }
            IconButton {
                visible: page.lastOffset > 0
                objectName: 'home-resume-next'
                glyph: 'chevron_right'
                hint: (app.translations['Далее'] || 'Далее')
                flatStyle: true
                enabled: page.offset < page.lastOffset
                onClicked: page.offset = page.offset + 1
            }
        }

        Row {
            objectName: 'home-resume-row'
            Layout.fillWidth: true
            spacing: page.shelfSpacing

            Repeater {
                model: resumeSlots
                ResumeCard {
                    required property int index
                    show: page.cardAt(page.offset + 1 + index, page.revision)
                    width: page.shelfCardWidth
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
            objectName: 'home-suggestions-row'
            Layout.fillWidth: true
            spacing: page.shelfSpacing
            Repeater {
                model: suggestionSlots
                PosterCard {
                    required property int index
                    show: page.suggestions[index] || ({})
                    width: page.shelfCardWidth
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
