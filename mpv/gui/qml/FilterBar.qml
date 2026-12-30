import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

Flow {
    id: bar
    function tr(source) { return app.translations[source] || source }
    spacing: 6
    height: implicitHeight
    component Facet: UiButton {
        id: facet
        visible: field === 'collection' ? app.features.collections : app.features.filters
        required property string field
        required property string caption
        required property var choices
        width: Math.min(field === 'collection' ? 166 : 140, Math.max(70, implicitWidth))
        implicitHeight: 34
        height: implicitHeight
        objectName: 'library-filter-' + field
        checked: !!app.filters[field]
        text: app.filters[field] ? bar.tr(app.filters[field]) : bar.tr(caption)
        readonly property string fullLabel: checked ? bar.tr(caption) + ': ' + text : text
        Accessible.name: fullLabel
        onClicked: {
            if (field === 'collection' && !choices.length) groups.open()
            else picker.open()
        }
        Popup {
            id: picker
            y: facet.height + 5; width: 244; padding: 8
            margins: 10; focus: true
            height: Math.min(360, rows.contentHeight + 16)
            background: Rectangle { radius: 16; color: app.theme.colors.panel; border.color: app.theme.colors.raisedHover }
            contentItem: ListView {
                id: rows
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                model: ['Все'].concat(facet.choices)
                ScrollBar.vertical: ScrollBar {}
                delegate: UiButton {
                    required property int index
                    required property string modelData
                    // Status comparisons in the bridge use the current locale;
                    // genre/year/collection selections keep their actual value.
                    readonly property string filterValue: facet.field === 'status' ? bar.tr(modelData) : modelData
                    objectName: 'library-filter-option-' + facet.field + '-' + index
                    width: rows.width; height: 40
                    enabled: facet.choices.length > 0 || facet.checked
                    text: !enabled ? bar.tr('Нет данных TMDB') : index === 0 ? bar.tr('Сбросить') : bar.tr(modelData)
                    flatStyle: true; alignStart: true
                    checked: index > 0 && app.filters[facet.field] === filterValue
                    onClicked: {
                        app.setFilter(facet.field, index ? filterValue : '')
                        picker.close()
                    }
                }
            }
        }
        ToolTip.visible: (hovered || visualFocus) && !picker.visible
        ToolTip.delay: 700
        ToolTip.text: field === 'genre' || field === 'year' || field === 'rating'
            ? fullLabel + '\n' + bar.tr('По данным TMDB') : fullLabel
    }
    readonly property bool hasMissing: (app.navSection === 'library' || app.navSection === 'movie')
        && Number(app.counts.missing || 0) > 0
    Facet { field: 'status'; caption: 'Просмотр'; choices: ['Не начато','В процессе','Просмотрено'] }
    Facet { field: 'genre'; caption: 'Жанр'; choices: app.facets.genre || [] }
    Facet { field: 'year'; caption: 'Год'; choices: app.facets.year || [] }
    Facet { field: 'rating'; caption: 'Рейтинг'; choices: ['5+','6+','7+','8+','9+'] }
    Facet { field: 'collection'; caption: 'Коллекция'; choices: Object.keys(app.collections).sort() }
    IconButton { visible: app.features.collections; glyph: 'collections_bookmark'; implicitWidth: 34; implicitHeight: 34; hint: bar.tr('Управление коллекциями'); onClicked: groups.open() }
    UiButton {
        objectName: 'clear-missing'
        visible: bar.hasMissing
        text: app.translations['Убрать все отсутствующие фильмы'] || 'Убрать все отсутствующие фильмы'
        implicitHeight: 34
        onClicked: removal.ask(app.missingMovies())
    }
    RemoveMovies { id: removal }
    Collections { id: groups }
    IconButton {
        glyph: 'close'; implicitWidth: 34; implicitHeight: 34; hint: bar.tr('Сбросить фильтры'); flatStyle: true
        visible: Object.keys(app.filters).length > 0 || bar.hasMissing
        enabled: Object.keys(app.filters).length > 0
        onClicked: app.setFilter('', '')
    }
}
