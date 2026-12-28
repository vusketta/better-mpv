.pragma library

// Геометрия, типографика и вспомогательные функции.
// Цветовые токены активной темы доступны через app.theme.colors (theme.py).
var family = 'Manrope'
var display = 'Oswald'
var mono = 'Consolas'
var radius = 8
var radiusLg = 10
var radiusXl = radiusLg
var transparent = '#00000000'
var gap = 12
var speed = 140
var speedSlow = 210

function alpha(color, opacity) {
    var c = String(color || '#000000').replace('#', '')
    if (c.length === 8) c = c.slice(2)
    if (c.length !== 6) c = '000000'
    return Qt.rgba(parseInt(c.slice(0, 2), 16) / 255,
                   parseInt(c.slice(2, 4), 16) / 255,
                   parseInt(c.slice(4, 6), 16) / 255,
                   Math.max(0, Math.min(1, Number(opacity))))
}

function two(n) {
    return (n < 10 ? '0' : '') + n
}

function time(n) {
    var total = Math.max(0, Math.floor(Number(n) || 0))
    var h = Math.floor(total / 3600)
    var m = Math.floor((total % 3600) / 60)
    var s = total % 60
    return h > 0 ? h + ':' + two(m) + ':' + two(s) : m + ':' + two(s)
}

function plural(count, one, few, many) {
    var n = Math.abs(Math.floor(Number(count) || 0))
    var n10 = n % 10
    var n100 = n % 100
    if (n10 === 1 && n100 !== 11) return one
    if (n10 >= 2 && n10 <= 4 && (n100 < 12 || n100 > 14)) return few
    return many
}
