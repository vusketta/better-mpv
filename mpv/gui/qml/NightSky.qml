import QtQuick

Canvas {
    antialiasing: true
    // Во время перетаскивания края окна не рисуем тысячи линий на каждом шаге.
    id: sky
    // Палитра ночного пейзажа следует выбранной теме (theme.py → sky).
    readonly property var skyPalette: app.theme.sky
    onSkyPaletteChanged: requestPaint()
    onWidthChanged: redraw.restart()
    onHeightChanged: redraw.restart()
    Timer {
        id: redraw
        interval: 90
        onTriggered: sky.requestPaint()
    }
    onPaint: {
        if (width < 1 || height < 1)
            return;
        const pal = sky.skyPalette;
        if (!pal || !pal.stops || pal.stops.length < 7)
            return;
        const c = getContext('2d');
        c.reset();
        // Стабильное расположение звёзд и рельефа при перерисовке.
        let seed = 427;
        function rand() {
            seed = (seed * 16807) % 2147483647;
            return seed / 2147483647;
        }
        function line(points, col, weight) {
            c.beginPath();
            c.moveTo(points[0], points[1]);
            for (let i = 2; i < points.length; i += 2)
                c.lineTo(points[i], points[i + 1]);
            c.strokeStyle = col;
            c.lineWidth = weight || 1;
            c.stroke();
        }
        function finish(fill, stroke, lw) {
            if (fill) {
                c.fillStyle = fill;
                c.fill();
            }
            if (stroke) {
                c.lineWidth = lw || 2;
                c.strokeStyle = stroke;
                c.stroke();
            }
        }
        function poly(points, col, stroke, lw) {
            c.beginPath();
            c.moveTo(points[0], points[1]);
            for (let i = 2; i < points.length; i += 2)
                c.lineTo(points[i], points[i + 1]);
            c.closePath();
            finish(col, stroke, lw);
        }
        function disk(x, y, r, col, stroke, lw) {
            c.beginPath();
            c.arc(x, y, r, 0, Math.PI * 2);
            finish(col, stroke, lw);
        }
        function box(x, y, w, h, r, col, stroke, lw) {
            c.beginPath();
            c.roundedRect(x, y, w, h, r, r);
            finish(col, stroke, lw);
        }
        function star(x, y, r, col) {
            poly([x - r, y, x - r * .2, y - r * .2, x, y - r * 1.35, x + r * .2, y - r * .2, x + r, y, x + r * .2, y + r * .2, x, y + r * 1.35, x - r * .2, y + r * .2], col);
        }
        const w = width, h = height;
        const X = w * .737, Y = h * .374, R = Math.min(h * .147, w * .12);
        let g = c.createLinearGradient(0, 0, 0, h);
        [0, .26, .5, .61, .63, .82, 1].forEach((t, i) => g.addColorStop(t, pal.stops[i]));
        box(0, 0, w, h, 0, g);
        let glow = c.createRadialGradient(X, Y, 0, X, Y, R * 2.7);
        glow.addColorStop(0, pal.glow);
        glow.addColorStop(.4, pal.glowMid);
        glow.addColorStop(1, pal.glowOut);
        box(0, 0, w, h, 0, glow);
        for (let i = 0; i < 680; i++) {
            let x = rand() * w, y = rand() * h * .55;
            c.globalAlpha = rand() * .65 + .12;
            disk(x, y, .23 + rand() * .9, '#ffffff');
            if (i % 75 === 0)
                star(x, y, 3, '#ffffff');
        }
        c.globalAlpha = 1;
        g = c.createLinearGradient(0, Y - R, 0, Y + R);
        g.addColorStop(0, pal.moonTop);
        g.addColorStop(1, pal.moonBottom);
        disk(X, Y, R, g);
        for (let i = 0; i < 24; i++) {
            let x = X + (rand() - .5) * R * 4, y = Y + (.2 + rand()) * R;
            poly([x, y, x + rand() * 120, y - 1, x + rand() * 220, y, x + 22, y + rand() * 3], pal.cloud);
        }
        line([X - R * 1.9, Y - R * .76, X - R * 1.24, Y - R * 1.17], pal.streak, 1.2);
        star(X - R * 1.9, Y - R * .76, 3, '#ffffff');
        for (let layer = 0; layer < 4; layer++) {
            let pts = [0, h * .633], noise = 0, clr = pal.hills[layer];
            for (let x = 0; x <= w + 2; x += 2) {
                let t = x / w, d = Math.abs(t - .76);
                noise = noise * .962 + (rand() - .5) * .009;
                let y = h * (.515 + layer * .037 - Math.min(.25, d) * .51 + Math.sin(30 * t + layer * 7) * .033 + Math.sin(83 * t + layer) * .009 + noise);
                pts.push(x, Math.min(y, h * .631));
            }
            pts.push(w, .633 * h);
            poly(pts, clr);
        }
        for (let i = 0; i < 1150; i++) {
            let x = rand() * w, y = (.633 + .31 * rand()) * h;
            let l = rand() * 44;
            c.globalAlpha = .05 + rand() * .25;
            line([x, y, x + l, y], rand() > .5 ? pal.reflectLight : pal.reflectDark, rand() * 2 + .3);
        }
        for (let i = 0; i < 230; i++) {
            let t = rand(), x = X + (rand() + rand() - 1) * (R * (1.15 - t * .5)), y = h * (.635 + .25 * t);
            c.globalAlpha = rand() * (1 - t) * .9;
            line([x, y, x + 3 + rand() * 41, y], pal.path, .5 + rand() * 1.8);
        }
        c.globalAlpha = 1;
        // Дальний берег и лес на переднем плане.
        function pine(x, y, s, ink) {
            box(x - s * .015, y - s, s * .03, s, 0, ink);
            for (let i = 0; i < 9; i++) {
                let z = i * s * .092, b = (.05 + i * .02) * s;
                poly([x, y - s + z, x - b * (.5 + rand() * .4), y - s + z + s * .21, x, y - s + z + s * .16, x + b * .67, y - s + z + s * .21], ink);
            }
        }
        for (let i = 0; i < 180; i++) {
            let t = rand(), x = w * (.78 + .22 * t), y = h * (.795 - .095 * t * t + .008 * rand());
            box(x, y, 22, h - y, 0, pal.forest);
            pine(x, y, (.04 + rand() * .31) * h * t * t, pal.forest);
        }
        let a = w * .855, b = h * .781;
        box(a, b - 21, 38, 26, 0, pal.forest);
        poly([a - 6, b - 21, a + 12, b - 39, a + 32, b - 39, a + 45, b - 21], pal.forest);
        for (let j = 0; j < 3; j++)
            box(a + 5 + j * 11, b - 16, 6, 9, 0, pal.window);
        for (let j = 0; j < 22; j++)
            line([a + rand() * 38, b + 15 + j * 2, a + rand() * 31, b + 15 + j * 2], pal.windowGlow, 1);
        g = c.createLinearGradient(0, 0, w, 0);
        g.addColorStop(0, pal.vignette);
        g.addColorStop(.23, pal.vignetteStrong);
        g.addColorStop(.55, pal.vignetteSoft);
        g.addColorStop(.72, pal.vignetteClear);
        box(0, 0, w, h, 0, g);
        g = c.createLinearGradient(0, 0, 0, h);
        g.addColorStop(0, pal.vignette);
        g.addColorStop(.17, pal.vignetteClear);
        g.addColorStop(.72, pal.vignetteClear);
        g.addColorStop(.96, pal.vignette);
        box(0, 0, w, h, 0, g);
    }
}
