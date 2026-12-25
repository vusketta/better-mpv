-- Better UI bridge: передаёт состояние наших скриптов в uosc (кнопки на панели).
--
-- Кнопки: Блюр (b), Ночной режим (F6), Сон-таймер (F7), Продолжить просмотр (F8).
-- uosc получает их через script-message-to uosc set-button; без uosc скрипт
-- молча работает как обычно (кнопки просто некому показать).

local mp = require "mp"
local function tr(ru, en)
    return mp.get_property("user-data/better_mpv/language") == "en" and en or ru
end

local utils = require "mp.utils"

local BLUR_LABEL = "censor_blur"

-- Полный набор ключей comfort.conf, чтобы mp.options.read_options не ругался
-- на «неизвестные» параметры; нам нужен только night_filter_label.
local comfort_opts = {
    night_mode_key = "F6",
    night_filter_label = "night_mode",
    night_filter = "lavfi=[dynaudnorm=f=500:g=15:p=0.9:m=20]",
    sleep_key = "F7",
    sleep_presets = "15,30,45,60,90",
    sleep_fade_seconds = 10,
    sleep_action = "pause",
    pause_on_minimize = false,
    show_osd = true,
    osd_duration_ms = 2500,
}
local ok, options_mod = pcall(require, "mp.options")
if ok and options_mod and options_mod.read_options then
    pcall(options_mod.read_options, comfort_opts, "comfort")
end
local NIGHT_LABEL = tostring(comfort_opts.night_filter_label or "night_mode")
if NIGHT_LABEL == "" then
    NIGHT_LABEL = "night_mode"
end

local last_sent = {}

local function has_label(list, label)
    if type(list) ~= "table" then
        return false
    end
    for _, filter in ipairs(list) do
        if type(filter) == "table" and filter.label == label and filter.enabled ~= false then
            return true
        end
    end
    return false
end

local function format_remaining(seconds)
    local total = math.max(0, math.floor(tonumber(seconds) or 0))
    local h = math.floor(total / 3600)
    local m = math.floor((total % 3600) / 60)
    local s = total % 60
    if h > 0 then
        return string.format("%d:%02d:%02d", h, m, s)
    end
    return string.format("%d:%02d", m, s)
end

local function send_button(name, data, force)
    local ok_json, encoded = pcall(utils.format_json, data)
    if not ok_json or type(encoded) ~= "string" then
        return
    end
    if not force and last_sent[name] == encoded then
        return
    end
    last_sent[name] = encoded
    mp.commandv("script-message-to", "uosc", "set-button", name, encoded)
end

local function update(force)
    local vf = mp.get_property_native("vf")
    local af = mp.get_property_native("af")
    local sleep_active = mp.get_property_native("user-data/better_mpv/sleep_active") == true
    local sleep_remaining = mp.get_property_native("user-data/better_mpv/sleep_remaining")

    local sleep_tip = tr(tr("Сон-таймер (F7)", "Sleep timer (F7)"), "Sleep timer (F7)")
    if sleep_active then
        if type(sleep_remaining) == "number" and sleep_remaining > 0 then
            sleep_tip = tr(tr("Сон-таймер: ", "Sleep timer: "), "Sleep timer: ") .. format_remaining(sleep_remaining) .. " (F7)"
        else
            sleep_tip = tr(tr("Сон-таймер включён (F7)", "Sleep timer on (F7)"), "Sleep timer on (F7)")
        end
    end

    send_button("blur", {
        icon = "blur_on",
        active = has_label(vf, BLUR_LABEL),
        command = "script-binding censor-blur-toggle",
        tooltip = tr(tr("Блюр: вкл/выкл (b)", "Blur: on/off (b)"), "Blur: on/off (b)"),
    }, force)

    send_button("night", {
        icon = "mode_night",
        active = has_label(af, NIGHT_LABEL),
        command = "script-binding comfort-night-mode",
        tooltip = tr(tr("Ночной режим звука (F6)", "Night audio mode (F6)"), "Night audio mode (F6)"),
    }, force)

    send_button("sleep", {
        icon = "timer",
        active = sleep_active,
        command = "script-binding comfort-sleep-timer",
        tooltip = sleep_tip,
    }, force)

    send_button("continue", {
        icon = "playlist_play",
        command = "script-binding resume-last-menu",
        tooltip = tr(tr("Продолжить просмотр (F8)", "Continue watching (F8)"), "Continue watching (F8)"),
    }, force)
end

mp.observe_property("vf", "native", function() update(false) end)
mp.observe_property("af", "native", function() update(false) end)
mp.observe_property("user-data/better_mpv/sleep_active", "native", function() update(false) end)
mp.observe_property("user-data/better_mpv/sleep_remaining", "native", function() update(false) end)
mp.register_event("file-loaded", function()
    update(true)
end)

-- uosc может загрузиться позже нашего скрипта: периодически повторяем
-- состояние кнопок, чтобы оно точно дошло до его обработчика.
update(true)
mp.add_periodic_timer(2.5, function()
    update(true)
end)
