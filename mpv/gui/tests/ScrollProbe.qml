import QtQuick

// Sample Qt's animation clock and visible poster readiness without grabbing the window.
FrameAnimation {
    required property Item grid
    required property real speed
    property var samples: []
    property bool backwards
    property int step
    signal finished()

    function beginRun(reverse) {
        backwards = reverse
        samples = []
        step = 0
        running = true
    }

    onTriggered: {
        if (step > 0) {
            const first = Math.floor(grid.contentY / grid.cellHeight)
            const end = Math.ceil((grid.contentY + grid.height) / grid.cellHeight)
            let missing = 0, visible = 0
            for (let r = first; r < end; r++) {
                if (r * grid.cellHeight + grid.cardWidth * 1.5 <= grid.contentY) continue
                for (let c = 0; c < grid.columns; c++) {
                    const row = grid.itemAtIndex(r * grid.columns + c)
                    // Library delegate -> PosterCard -> Poster -> Image (after fallback title).
                    const photo = row && row.children[0].children[0].children[1]
                    if (photo && !(photo instanceof Image)) throw Error("Unexpected poster layout")
                    if (!photo || photo.status !== Image.Ready) missing++
                    visible++
                }
            }
            samples.push([frameTime * 1000, missing, visible])
        }
        if (step === 160) {
            running = false
            finished()
            return
        }
        step++
        grid.contentY = grid.cellHeight * speed * (backwards ? 160 - step : step)
    }
}
