import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

RowLayout {
    id: filterPanel
    required property var controller
    Layout.fillWidth: true
    spacing: 8
    UiButton {
        id: genreFilter
        objectName: 'picks-genre-filter'
        Layout.preferredHeight: 34
        Layout.maximumWidth: 250
        glyph: 'filter_list'
        text: filterPanel.controller.genreCaption()
        checked: filterPanel.controller.filterGenres.length > 0
        Accessible.name: text
        onClicked: genrePicker.open()
        ToolTip.visible: hovered && !genrePicker.opened
        ToolTip.delay: 600
        ToolTip.text: text
        Popup {
            id: genrePicker
            y: genreFilter.height + 5
            width: Math.min(380, filterPanel.controller.width - 16)
            height: Math.min(440, 130 + Math.max(38, filterPanel.controller.genreOptions.length * 36))
            padding: 10; margins: 10
            modal: true; focus: true
            closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
            property var draft: []
            function toggle(key) {
                draft = draft.includes(key) ? draft.filter(value => value !== key) : draft.concat([key])
            }
            onAboutToShow: draft = filterPanel.controller.filterGenres.slice()
            onOpened: {
                const first = genreChoices.itemAt(0)
                if (first) first.forceActiveFocus(Qt.TabFocusReason)
                else applyGenresButton.forceActiveFocus(Qt.TabFocusReason)
            }
            onClosed: if (genreFilter.visible) genreFilter.forceActiveFocus()
            background: Rectangle {
                radius: T.radiusLg
                color: app.theme.colors.panelAlt
                border.color: app.theme.colors.raisedHover
            }
            contentItem: ColumnLayout {
                spacing: 7
                Text {
                    text: filterPanel.controller.tr('Жанры')
                    color: app.theme.colors.ink
                    font.family: T.family; font.pixelSize: 16; font.bold: true
                }
                Text {
                    Layout.fillWidth: true
                    text: filterPanel.controller.tr('Любой из выбранных жанров')
                    color: app.theme.colors.muted
                    font.family: T.family; font.pixelSize: 12
                    wrapMode: Text.Wrap
                }
                Flickable {
                    id: genreList
                    objectName: 'pick-genre-scroll'
                    Layout.fillWidth: true; Layout.fillHeight: true
                    contentWidth: width
                    contentHeight: genreColumn.implicitHeight
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: ScrollBar {
                        width: 5
                        policy: genreList.contentHeight > genreList.height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
                    }
                    function reveal(item) {
                        if (item.y < contentY) contentY = item.y
                        else if (item.y + item.height > contentY + height)
                            contentY = Math.max(0, item.y + item.height - height)
                    }
                    Column {
                        id: genreColumn
                        width: genreList.width - 7
                        Text {
                            visible: !filterPanel.controller.genreOptions.length
                            width: parent.width
                            text: filterPanel.controller.tr('Нет доступных жанров')
                            font.family: T.family; font.pixelSize: 13
                            color: app.theme.colors.muted
                            wrapMode: Text.Wrap
                        }
                        Repeater {
                            id: genreChoices
                            model: filterPanel.controller.genreOptions
                            CheckBox {
                                id: choice
                                required property var modelData
                                readonly property string genreKey: modelData.key
                                objectName: 'pick-genre'
                                width: genreColumn.width; height: 36
                                text: modelData.label
                                checked: genrePicker.draft.includes(genreKey)
                                hoverEnabled: true; focusPolicy: Qt.StrongFocus
                                onToggled: genrePicker.toggle(genreKey)
                                onActiveFocusChanged: if (activeFocus) genreList.reveal(choice)
                                indicator: Rectangle {
                                    x: 8; anchors.verticalCenter: parent.verticalCenter
                                    width: 18; height: 18; radius: 4
                                    color: choice.checked ? app.theme.colors.selected : app.theme.colors.panel
                                    border.color: choice.checked ? app.theme.colors.accent : app.theme.colors.faint
                                    UiIcon {
                                        anchors.centerIn: parent
                                        visible: choice.checked
                                        glyph: 'check'; size: 15
                                        color: app.theme.colors.accent
                                    }
                                }
                                contentItem: Text {
                                    leftPadding: 35; rightPadding: 8
                                    text: choice.text
                                    textFormat: Text.PlainText
                                    font.family: T.family; font.pixelSize: 14
                                    color: app.theme.colors.ink
                                    verticalAlignment: Text.AlignVCenter
                                    elide: Text.ElideRight
                                }
                                background: Rectangle {
                                    radius: 6
                                    color: choice.hovered ? app.theme.colors.hover : T.transparent
                                    border.color: choice.visualFocus ? app.theme.colors.ink : T.transparent
                                }
                            }
                        }
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 5
                    UiButton {
                        objectName: 'pick-genre-reset'
                        implicitHeight: 34
                        flatStyle: true
                        text: filterPanel.controller.tr('Сбросить')
                        enabled: genrePicker.draft.length > 0
                        onClicked: genrePicker.draft = []
                    }
                    Item { Layout.fillWidth: true }
                    UiButton {
                        objectName: 'pick-genre-cancel'
                        implicitHeight: 34
                        flatStyle: true
                        text: filterPanel.controller.tr('Отмена')
                        onClicked: genrePicker.close()
                    }
                    UiButton {
                        id: applyGenresButton
                        objectName: 'pick-genre-apply'
                        implicitHeight: 34
                        primary: true
                        text: filterPanel.controller.tr('Применить')
                        onClicked: {
                            filterPanel.controller.applyFilters(genrePicker.draft, filterPanel.controller.ageFilter)
                            genrePicker.close()
                        }
                    }
                }
            }
        }
    }
    UiButton {
        id: ageButton
        objectName: 'picks-age-filter'
        Layout.preferredHeight: 34
        glyph: 'filter_list'
        text: filterPanel.controller.tr('Возраст') + ': ' + filterPanel.controller.ageCaption(filterPanel.controller.ageFilter)
        checked: !!filterPanel.controller.ageFilter
        Accessible.name: filterPanel.controller.tr('Возрастной рейтинг') + ': ' + filterPanel.controller.ageCaption(filterPanel.controller.ageFilter)
        onClicked: agePicker.open()
        Popup {
            id: agePicker
            y: ageButton.height + 5
            width: Math.min(300, filterPanel.controller.width - 16)
            padding: 10; margins: 10
            modal: true; focus: true
            closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
            onOpened: {
                const selected = ageChoices.itemAt(['', '0+', '6+', '12+', '16+', '18+', 'unknown'].indexOf(filterPanel.controller.ageFilter))
                if (selected) selected.forceActiveFocus(Qt.TabFocusReason)
            }
            onClosed: if (ageButton.visible) ageButton.forceActiveFocus()
            background: Rectangle {
                radius: T.radiusLg
                color: app.theme.colors.panelAlt
                border.color: app.theme.colors.raisedHover
            }
            contentItem: ColumnLayout {
                spacing: 4
                Text {
                    Layout.fillWidth: true
                    text: filterPanel.controller.tr('Возрастной рейтинг')
                    color: app.theme.colors.ink
                    font.family: T.family; font.pixelSize: 16; font.bold: true
                }
                Text {
                    Layout.fillWidth: true
                    text: filterPanel.controller.tr('TMDB: рейтинг RU или приблизительная международная маркировка. Если данных нет, рейтинг не предполагается.')
                    color: app.theme.colors.muted
                    font.family: T.family; font.pixelSize: 12
                    wrapMode: Text.Wrap
                }
                Repeater {
                    id: ageChoices
                    model: ['', '0+', '6+', '12+', '16+', '18+', 'unknown']
                    UiButton {
                        required property string modelData
                        objectName: 'pick-age-' + (modelData || 'all')
                        Layout.fillWidth: true
                        implicitHeight: 34
                        checked: filterPanel.controller.ageFilter === modelData
                        glyph: checked ? 'radio_button_checked' : 'radio_button_unchecked'
                        flatStyle: true; alignStart: true
                        text: filterPanel.controller.ageCaption(modelData)
                        onClicked: {
                            filterPanel.controller.applyFilters(filterPanel.controller.filterGenres, modelData)
                            agePicker.close()
                        }
                    }
                }
            }
        }
    }
    UiButton {
        objectName: 'picks-age-reset'
        visible: !!filterPanel.controller.ageFilter
        Layout.preferredHeight: 34
        flatStyle: true
        glyph: 'close'
        text: filterPanel.controller.tr('Сбросить возраст')
        Accessible.name: text
        // Also works while the provider is loading. Keep selected genres.
        onClicked: filterPanel.controller.applyFilters(filterPanel.controller.filterGenres, '')
    }
    Item { Layout.fillWidth: true }
}
