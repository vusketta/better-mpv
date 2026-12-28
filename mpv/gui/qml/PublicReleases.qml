import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import 'theme.js' as T

ColumnLayout {
    id: page
    required property bool upcoming
    required property string kind
    required property date selected
    required property date today
    signal pick(date value)
    property int number: 1
    property bool ready: false
    readonly property var response: app.discovery.data
    readonly property var locale: Qt.locale(app.languageId === 'en' ? 'en_US' : 'ru_RU')
    readonly property string dateKey: Qt.formatDate(upcoming ? today : selected, 'yyyy-MM-dd')
    readonly property bool online: app.features.online
    readonly property string language: app.languageId
    readonly property var rows: (response.rows || []).filter(r => {
        const q = search.text.trim().toLowerCase()
        return !q || [r.title, r.country, r.genres].join(' ').toLowerCase().includes(q)
    })
    function tr(s) { return app.translations[s] || s }
    function reload(force) {
        if (!ready) return
        app.discovery.load(dateKey, upcoming, kind, number, force)
        list.positionViewAtBeginning()
    }
    function resetPage() {
        if (!ready) return
        number = 1
        search.clear()
        reload(false)
    }
    function dateLabel(s) {
        return locale.toString(new Date(s + 'T12:00:00'), 'd MMM yyyy')
    }
    function subtitle(r) {
        const parts = [dateLabel(r.day)]
        if (r.clock) parts.push(r.clock)
        if (r.premiere) parts.push(tr('Премьера'))
        if (r.episode) parts.push(tr('Серия') + ' ' + r.episode)
        if (r.finale && !r.premiere) parts.push(tr('Финал'))
        if (r.country) parts.push(r.country)
        parts.push(r.source)
        return parts.join('  ·  ')
    }
    onDateKeyChanged: resetPage()
    onKindChanged: resetPage()
    onUpcomingChanged: resetPage()
    onLanguageChanged: resetPage()
    onOnlineChanged: resetPage()
    Component.onCompleted: { ready = true; reload(false) }
    Component.onDestruction: if (typeof app !== 'undefined' && app) app.discovery.cancel()

    spacing: 8
    RowLayout {
        Layout.fillWidth: true
        Text {
            Layout.fillWidth: true
            elide: Text.ElideRight
            text: page.upcoming ? page.tr('Премьеры на 90 дней') : page.tr('Эфиры') + ' · ' + page.dateLabel(page.dateKey)
            font.family: T.family; font.bold: true; font.pixelSize: 19
            color: app.theme.colors.ink
        }
        TextField {
            id: search
            objectName: 'publicSearch'
            Layout.preferredWidth: Math.min(300, page.width * 0.32)
            Layout.preferredHeight: 40
            placeholderText: page.tr('Поиск на странице')
            placeholderTextColor: app.theme.colors.muted
            Accessible.name: placeholderText
            selectByMouse: true
            color: app.theme.colors.ink
            font.family: T.family; font.pixelSize: 15
            background: Rectangle {
                radius: T.radius; color: app.theme.colors.raised
                border.color: search.activeFocus ? app.theme.colors.accent : app.theme.colors.line
            }
        }
        IconButton {
            glyph: 'chevron_left'; hint: page.tr('Назад')
            enabled: page.number > 1 && !page.response.loading
            onClicked: { page.number--; page.reload(false) }
        }
        Text {
            text: page.number; color: app.theme.colors.ink
            font.family: T.family; font.pixelSize: 16
        }
        IconButton {
            objectName: 'nextPublicPage'
            glyph: 'chevron_right'; hint: page.tr('Далее')
            enabled: !!page.response.more && !page.response.loading && page.number < 500
            onClicked: { page.number++; page.reload(false) }
        }
    }
    Text {
        Layout.fillWidth: true
        visible: text.length > 0
        text: {
            if (page.response.loading) return page.tr('Обновление данных…')
            if (page.response.offline) return page.tr('Онлайн-функции отключены')
            const errors = page.response.errors || []
            return errors.map(e => e === 'token' ? page.tr('Для сериалов нужен токен TMDB') :
                page.tr('Не удалось обновить') + ' ' + e).join(' · ')
        }
        wrapMode: Text.Wrap
        color: app.theme.colors.ink2; font.family: T.family; font.pixelSize: 14
    }
    RowLayout {
        Layout.fillWidth: true; Layout.fillHeight: true; spacing: 20
        ReleaseMonth {
            Layout.alignment: Qt.AlignTop
            Layout.fillWidth: false
            Layout.maximumWidth: Math.min(450, page.width * 0.41)
            Layout.preferredWidth: Layout.maximumWidth
            visible: !page.upcoming
            today: page.today; selected: page.selected; counts: ({})
            onPick: function(d) { page.pick(d) }
        }
        ListView {
            id: list
            objectName: 'publicReleaseList'
            Layout.minimumWidth: 350
            Layout.fillWidth: true; Layout.fillHeight: true
            clip: true; spacing: 6
            model: page.rows
            ScrollBar.vertical: ScrollBar {}
            Text {
                anchors.centerIn: parent
                width: parent.width - 32
                horizontalAlignment: Text.AlignHCenter; wrapMode: Text.Wrap
                visible: !list.count && !page.response.loading
                text: search.text ? page.tr('Ничего не найдено') :
                    page.response.more ? page.tr('Нет точных дат на странице. Перейдите дальше.') :
                    page.response.offline || (page.response.errors || []).length ? page.tr('Нет доступных данных') :
                    page.tr('Нет объявленных релизов')
                color: app.theme.colors.ink2; font.family: T.family; font.pixelSize: 16
            }
            delegate: Button {
                id: card
                required property var modelData
                required property int index
                objectName: 'publicRelease-' + index
                width: list.width - 14; height: 82
                focusPolicy: Qt.StrongFocus
                hoverEnabled: true
                Accessible.name: modelData.title + ' · ' + page.subtitle(modelData)
                ToolTip.visible: hovered && (title.truncated || caption.truncated)
                ToolTip.text: Accessible.name
                onClicked: details.showRelease(modelData)
                background: Rectangle {
                    radius: T.radius; color: card.hovered ? app.theme.colors.hover : app.theme.colors.raised
                    border.width: card.visualFocus ? 2 : 0; border.color: app.theme.colors.accent
                }
                contentItem: RowLayout {
                    spacing: 12
                    UiIcon {
                        Layout.leftMargin: 8
                        glyph: card.modelData.kind === 'anime' ? 'auto_awesome' : 'tv'
                        color: app.theme.colors.accent
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        Text {
                            id: title
                            Layout.fillWidth: true; text: card.modelData.title
                            textFormat: Text.PlainText; elide: Text.ElideRight
                            font.family: T.family; font.pixelSize: 17; font.bold: true
                            color: app.theme.colors.ink
                        }
                        Text {
                            id: caption
                            Layout.fillWidth: true; text: page.subtitle(card.modelData)
                            textFormat: Text.PlainText; elide: Text.ElideRight
                            font.family: T.family; font.pixelSize: 14
                            color: app.theme.colors.ink2
                        }
                    }
                    UiIcon { glyph: 'chevron_right'; color: app.theme.colors.ink2 }
                }
            }
        }
    }
    Popup {
        id: details
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: Math.min(parent.width - 48, 620)
        height: Math.min(parent.height - 64, 450)
        padding: 22; modal: true; focus: true
        property var item: null
        property string existing: ''
        function showRelease(r) {
            item = r
            existing = app.discovery.existing(r.kind, r.ref)
            description.contentY = 0
            open()
        }
        background: Rectangle { radius: T.radius; color: app.theme.colors.panelAlt }
        Overlay.modal: Rectangle { color: app.theme.colors.overlay }
        contentItem: ColumnLayout {
            spacing: 12
            RowLayout {
                Layout.fillWidth: true
                Text {
                    Layout.fillWidth: true
                    text: details.item?.title || ''
                    textFormat: Text.PlainText; wrapMode: Text.Wrap
                    maximumLineCount: 2; elide: Text.ElideRight
                    font.family: T.family; font.pixelSize: 22; font.bold: true
                    color: app.theme.colors.ink
                }
                IconButton { glyph: 'close'; hint: page.tr('Закрыть'); onClicked: details.close() }
            }
            Text {
                Layout.fillWidth: true
                text: details.item ? page.subtitle(details.item) : ''
                wrapMode: Text.Wrap; textFormat: Text.PlainText
                color: app.theme.colors.accent; font.family: T.family; font.pixelSize: 15
            }
            Flickable {
                id: description
                Layout.fillWidth: true; Layout.fillHeight: true
                contentHeight: body.implicitHeight; clip: true
                ScrollBar.vertical: ScrollBar {}
                Text {
                    id: body
                    width: parent.width - 12
                    text: [details.item?.genres, details.item?.description || page.tr('Нет описания')].filter(Boolean).join('\n\n')
                    textFormat: Text.PlainText; wrapMode: Text.Wrap
                    font.family: T.family; font.pixelSize: 16
                    color: app.theme.colors.ink
                }
            }
            RowLayout {
                UiButton {
                    glyph: 'open_in_new'; text: details.item?.source || ''
                    onClicked: Qt.openUrlExternally((details.item.kind === 'anime' ?
                        'https://anilist.co/anime/' : 'https://www.themoviedb.org/tv/') + details.item.ref)
                }
                Item { Layout.fillWidth: true }
                UiButton {
                    objectName: 'planPublicRelease'
                    primary: true
                    text: details.existing ? page.tr('Открыть в библиотеке') : page.tr('Добавить в библиотеку')
                    onClicked: {
                        if (details.existing) {
                            details.close()
                            app.openShow(details.existing)
                        } else if (app.discovery.plan(details.item.kind, details.item.ref)) {
                            details.close()
                        }
                    }
                }
            }
        }
    }
}
