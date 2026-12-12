-- SPIDERS firmware attack lab: TEST-ONLY probe. Never install on a vehicle.
--
-- Reports every change of a native AP_IDS detector state, and every confidence
-- change of 0.1 or more, read with ids:get_channel(0..7), as STATUSTEXT:
--   IDSPROBE <channel> <state> <confidence x1000> <evidence>
-- channel: 0 GPS, 1 MAVLINK, 2 COMMAND, 3 RC_LINK, 4 IMU, 5 MISSION, 6 PARAMETER, 7 OFFBOARD
-- state:   0 CLEAR, 1 SUSPECTED, 2 CONFIRMED
-- Also sends "IDSPROBE READY" at start and every 30 s, and "IDSPROBE NOBIND" if this build has no
-- ids:get_channel() (then native states cannot be observed from Lua).
-- Read-only: no flight-control call.

local PERIOD_MS = 100
local last = {}
local last_conf = {}
local last_announce = nil
local ANNOUNCE_MS = 30000   -- repeated, so a tool connecting after boot still sees it

local function update()
    local now = millis():toint()
    if last_announce == nil or now - last_announce >= ANNOUNCE_MS then
        last_announce = now
        if ids == nil or ids.get_channel == nil then
            gcs:send_text(6, "IDSPROBE NOBIND")
            return
        end
        gcs:send_text(6, "IDSPROBE READY")
    end
    for ch = 0, 7 do
        local st, conf, ev = ids:get_channel(ch)
        conf = conf or 0
        if st ~= nil and (st ~= last[ch] or math.abs(conf - (last_conf[ch] or -1)) >= 0.1) then
            last[ch] = st
            last_conf[ch] = conf
            gcs:send_text(6, string.format("IDSPROBE %d %d %d %d", ch, st, math.floor(conf * 1000 + 0.5), ev or 0))
        end
    end
    return update, PERIOD_MS
end

return update, 1000
