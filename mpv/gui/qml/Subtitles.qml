import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import 'theme.js' as T

Popup {
    id: editor
    parent: Overlay.overlay
    anchors.centerIn: parent
    readonly property bool compactHeight: parent && parent.height < 630
    width: Math.min(660, parent ? parent.width - 24 : 660)
    padding: compactHeight ? 12 : 22
    modal: true; focus: true
    property string face
    property string ink
    property real sync
    readonly property var fonts: ['Segoe UI','Arial','Verdana','Georgia','Consolas']
    readonly property var colors: ['#FFFFFF','#FFF1AD','#9CE8FF','#ACFFD8','#FFCABB']
    onAboutToShow: {
        let style = app.subtitleStyle
        face = style['sub-font']
        ink = style['sub-color']
        size.value = style['sub-font-size']
        outline.value = style['sub-outline-size']
        pos.value = style['sub-pos']
        sync = Number(app.playerPanel.delay || 0)
    }
    function adjust(value) {
        sync = Math.max(-30, Math.min(30, Math.round(value * 100) / 100))
        app.subtitleDelay(sync)
    }
    background: Rectangle { radius: 22; color: app.theme.colors.panelAlt; border.color: app.theme.colors.raisedHover }
    Overlay.modal: Rectangle { color: app.theme.colors.overlay }
    component LabelText: Text {
        font.family: T.family; color: app.theme.colors.ink2; font.pixelSize: editor.compactHeight ? 14 : 15
    }
    component Adjust: RowLayout {
        id: row
        required property string title
        required property real low
        required property real high
        property alias value: slider.value
        LabelText { text: row.title; Layout.preferredWidth: 105 }
        Slider {
            id: slider
            Layout.fillWidth: true; from: row.low; to: row.high; stepSize: 1
            snapMode: Slider.SnapAlways; palette.highlight: app.theme.colors.accent; palette.window: app.theme.colors.raised
        }
        LabelText { text: Math.round(row.value); Layout.preferredWidth: 40; horizontalAlignment: Text.AlignRight }
    }
    contentItem: ColumnLayout {
        spacing: editor.compactHeight ? 4 : 10
        RowLayout {
            LabelText { text: (app.translations['Субтитры'] || 'Субтитры'); font.pixelSize: 24; color: app.theme.colors.ink; font.bold: true }
            Item { Layout.fillWidth: true }
            IconButton { glyph: 'close'; hint: (app.translations['Закрыть'] || 'Закрыть'); flatStyle: true; onClicked: editor.close() }
        }
        Item {
            Layout.fillWidth: true; Layout.preferredHeight: editor.compactHeight ? 64 : 116
            NightSky { anchors.fill: parent }
            Canvas {
                id: preview
                anchors.fill: parent
                property string face: editor.face
                property string ink: editor.ink
                property real pixels: size.value * 0.62
                property real line: outline.value
                property real placement: pos.value
                onFaceChanged: requestPaint()
                onInkChanged: requestPaint()
                onPixelsChanged: requestPaint()
                onLineChanged: requestPaint()
                onPlacementChanged: requestPaint()
                onPaint: {
                    let ctx = getContext('2d')
                    ctx.reset()
                    ctx.font = Math.max(8, pixels) + 'px "' + face + '"'
                    ctx.textAlign = 'center'
                    ctx.textBaseline = 'middle'
                    ctx.lineJoin = 'round'
                    ctx.strokeStyle = '#000000'
                    ctx.lineWidth = line * 1.25
                    ctx.fillStyle = ink
                    let y = pixels * .65 + 6 + (height - pixels * 1.3 - 12) * placement / 100
                    let sample = (app.translations['Видишь звёзды над озером?'] || 'Видишь звёзды над озером?')
                    if (line > 0) ctx.strokeText(sample, width/2, y)
                    ctx.fillText(sample, width/2, y)
                }
            }
        }
        RowLayout {
            Repeater {
                model: editor.fonts
                UiButton {
                    required property string modelData
                    Layout.fillWidth: true; implicitHeight: editor.compactHeight ? 30 : 36
                    checked: editor.face === modelData; text: modelData
                    onClicked: editor.face = modelData
                }
            }
        }
        RowLayout {
            spacing: 14
            LabelText { text: (app.translations['Цвет'] || 'Цвет'); Layout.preferredWidth: 92 }
            Repeater {
                model: editor.colors
                Button {
                    id: swatch
                    required property string modelData
                    implicitHeight: editor.compactHeight ? 24 : 30; implicitWidth: implicitHeight
                    Accessible.name: (app.translations['Цвет '] || 'Цвет ') + modelData
                    background: Rectangle {
                        radius: height / 2; color: swatch.modelData
                        border.color: swatch.visualFocus ? app.theme.colors.danger : app.theme.colors.ink; border.width: swatch.visualFocus ? 3 : 0
                    }
                    contentItem: UiIcon { glyph: editor.ink === swatch.modelData ? 'check' : ''; color: app.theme.colors.bg; size: 19 }
                    onClicked: editor.ink = modelData
                }
            }
        }
        Adjust { id: size; title: (app.translations['Размер'] || 'Размер'); low: 18; high: 76 }
        Adjust { id: outline; title: (app.translations['Обводка'] || 'Обводка'); low: 0; high: 8 }
        Adjust { id: pos; title: (app.translations['Положение'] || 'Положение'); low: 0; high: 100 }
        RowLayout {
            visible: app.playerPanel.playerState === 'playing'
            LabelText { text: (app.translations['Сдвиг в этом видео'] || 'Сдвиг в этом видео'); Layout.fillWidth: true }
            UiButton { implicitHeight: editor.compactHeight ? 34 : 44; text: (app.translations['−0,1 с'] || '−0,1 с'); onClicked: editor.adjust(editor.sync - 0.1) }
            LabelText {
                Layout.preferredWidth: 84; horizontalAlignment: Text.AlignHCenter
                text: (editor.sync > 0 ? '+' : '') + editor.sync.toFixed(2) + (app.translations[' с'] || ' с')
            }
            UiButton { implicitHeight: editor.compactHeight ? 34 : 44; text: (app.translations['+0,1 с'] || '+0,1 с'); onClicked: editor.adjust(editor.sync + 0.1) }
            IconButton { glyph: 'restart_alt'; hint: (app.translations['Сбросить сдвиг'] || 'Сбросить сдвиг'); onClicked: editor.adjust(0) }
        }
        LabelText {
            Layout.fillWidth: true; wrapMode: Text.Wrap
            text: (app.translations['Стиль применяется к текстовым субтитрам. Сдвиг меняется сразу, плюс показывает текст позже.'] || 'Стиль применяется к текстовым субтитрам. Сдвиг меняется сразу, плюс показывает текст позже.')
            color: app.theme.colors.muted; font.pixelSize: 13
        }
        RowLayout {
            UiButton {
                implicitHeight: editor.compactHeight ? 34 : 44
                text: (app.translations['Вернуть стиль mpv'] || 'Вернуть стиль mpv'); flatStyle: true
                onClicked: { app.saveSubtitles('', 0, '', 0, 0); editor.close() }
            }
            Item { Layout.fillWidth: true }
            UiButton {
                implicitHeight: editor.compactHeight ? 34 : 44
                text: (app.translations['Применить стиль'] || 'Применить стиль'); primary: true
                onClicked: { app.saveSubtitles(editor.face, size.value, editor.ink, outline.value, pos.value); editor.close() }
            }
        }
    }
}
