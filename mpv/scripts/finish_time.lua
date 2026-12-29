-- Estimate uninterrupted playback from now, including when paused.
local function elapsed(seconds)
    local total = math.ceil(seconds)
    local hours = math.floor(total / 3600)
    local prefix = hours > 0 and string.format("%d:", hours) or ""
    return prefix .. string.format("%02d:%02d", math.floor(total / 60) % 60, total % 60)
end

local function show_finish_time()
    local en = mp.get_property_native("user-data/better_mpv/language") == "en"
    local duration = mp.get_property_number("duration")
    local position = mp.get_property_number("time-pos")
    local speed = mp.get_property_number("speed", 1)
    if not duration or duration <= 0 or not position or speed <= 0 then
        mp.osd_message(en and "Finish time unavailable" or "Время окончания неизвестно")
        return
    end

    local remaining = math.max(0, duration - position) / speed
    local now = os.time()
    local finish = now + math.ceil(remaining)
    local clock = os.date("%H:%M", finish)
    if os.date("%Y-%m-%d", now) ~= os.date("%Y-%m-%d", finish) then
        clock = os.date("%d.%m ", finish) .. clock
    end
    local lines = {
        (en and "Remaining: " or "Осталось: ") .. elapsed(remaining),
        (en and "Finish: " or "Окончание: ") .. clock,
    }
    local chapter = mp.get_property_number("chapter", -1)
    if chapter >= 0 then
        local boundary = mp.get_property_number("chapter-list/" .. (chapter + 1) .. "/time")
        if boundary and boundary > position and boundary < duration then
            table.insert(lines, (en and "Next chapter: " or "До следующей главы: ")
                .. elapsed((boundary - position) / speed))
        end
    end
    mp.osd_message(table.concat(lines, "\n"), 4)
end

mp.add_key_binding("Ctrl+t", "show-finish-time", show_finish_time)
