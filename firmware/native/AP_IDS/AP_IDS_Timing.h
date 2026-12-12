/*
 * AP_IDS_Timing: run-time measurement of the AP_IDS 5 Hz task (SPIDERS FW-01).
 *
 * Portable and header-only: no ArduPilot includes, fixed memory, no heap. The
 * caller supplies every timestamp (AP_HAL::micros() on the flight controller),
 * so the logic is unit-tested on the host (firmware/native/tests/test_idst_timing.cpp).
 *
 * Passive by construction: it only reads a clock the caller already has and
 * updates its own counters. It never touches detector state, MAVLink traffic or
 * any control path (FW-12).
 *
 * What is measured
 *   One "run" is one call of AP_IDS::update() (the Copter scheduler task
 *   update_ids, 5 Hz). The lazy one-time init is excluded on purpose: it is a
 *   boot-time spike, not steady-state cost.
 *   Event-driven work in AP_IDS::handle_mavlink() runs from packetReceived, not
 *   from update_ids, so it has its own monitor and its own record (IDSP, below):
 *   one run per MAVLink packet.
 *
 * What is kept (fixed memory, about 280 bytes)
 *   * max run time, and the stage that dominated the run that set it
 *   * a 64-bin histogram of run times, for percentiles
 *   * the number of runs longer than the budget
 *   All of it is cumulative since boot. At 5 Hz a one-second window holds only
 *   five samples, so a windowed p99 would be meaningless; the cumulative
 *   figures are monotonic, so the LAST IDST row in a log summarises the session
 *   and a dropped row loses nothing.
 *
 * IDST record (DataFlash, written about once per second by AP_IDS):
 *   IDST  QIIIIH   TimeUS, Boot, MaxUs, P99Us, Overruns, Det
 *     TimeUS    Q  FC monotonic time (us)
 *     Boot      I  AP_IDS boot id (FW-06; 0 until implemented)
 *     MaxUs     I  longest run since boot (us)
 *     P99Us     I  99th percentile of run time (us). Upper bound with 16 us
 *                  resolution, never above MaxUs. Runs >= 1008 us share one
 *                  overflow bin, so a p99 in that bin is reported as MaxUs.
 *     Overruns  I  runs longer than the budget (kBudgetUs)
 *     Det       H  stage that took longest in the run that set MaxUs:
 *                    0..7  AP_IDS::Detector index (GPS, MAVLINK, COMMAND,
 *                          RC_LINK, IMU, MISSION, PARAMETER, OFFBOARD)
 *                    8     GNSS integrity engine logging (kStageEngine)
 *                    9     adapters: RC link poll + event-driven publishes (kStageAdapters)
 *                    0xFFFF  time outside every marked stage (kNoStage)
 *                  Note: FW-01 words this field "detector with the longest last
 *                  run". Because the other fields are cumulative, it is tied to
 *                  the worst run instead, which is the one worth explaining.
 *
 * IDSP record (second monitor: AP_IDS::handle_mavlink(), one run per MAVLink packet):
 *   IDSP  QIIIIIH   TimeUS, Boot, MaxUs, P99Us, Overruns, Pkts, Msg
 *     TimeUS, Boot, MaxUs, P99Us   as IDST, but per packet. 4 us bins: 0..251 us, runs of
 *                  252 us or more share the overflow bin (p99 there is reported as MaxUs).
 *     Overruns  I  packets longer than kPktBudgetUs (180 us). The Copter scheduler declares
 *                  the WHOLE GCS update_receive task as 180 us, so one packet over that
 *                  breaks the task budget by itself.
 *     Pkts      I  packets handled since boot (the load the figures above were taken under)
 *     Msg       H  MAVLink message id of the packet that set MaxUs; 65535 if unknown or if
 *                  the id does not fit in 16 bits (kNoStage)
 *   For this monitor the "stage" of a run is the message id, so max_stage() is that id.
 */
#pragma once

#include <stdint.h>

#ifndef AP_IDS_TIMING_ENABLED
#define AP_IDS_TIMING_ENABLED 1
#endif

// Overrun threshold. FW-01 text: 900 us. The scheduler entry in the Copter patch
// (SCHED_TASK(update_ids, 5, 500, 170)) declares 500 us; to count against that
// instead, change this value or define AP_IDS_TIMING_BUDGET_US before including.
#ifndef AP_IDS_TIMING_BUDGET_US
#define AP_IDS_TIMING_BUDGET_US 900
#endif

// Per-packet overrun threshold for IDSP. The Copter scheduler declares the whole GCS
// update_receive task as 180 us (SCHED_TASK_CLASS(GCS, ..., update_receive, 400, 180, 102)),
// so a single packet that takes longer than that breaks the task budget by itself.
#ifndef AP_IDS_TIMING_PKT_BUDGET_US
#define AP_IDS_TIMING_PKT_BUDGET_US 180
#endif

namespace IDSTiming {

static const uint8_t  kBins          = 64;
static const uint32_t kBinWidthUs    = 16;     // 64 x 16 us: bins cover 0..1023 us, last bin is overflow
static const uint32_t kBudgetUs      = AP_IDS_TIMING_BUDGET_US;
static const uint32_t kLogIntervalMs = 1000;

static const uint16_t kStageEngine   = 8;      // == AP_IDS::Detector::COUNT
static const uint16_t kStageAdapters = 9;
static const uint16_t kNoStage       = 0xFFFF;

static const uint32_t kPktBinWidthUs = 4;      // packets are short: 64 x 4 us covers 0..255 us, last bin is overflow
static const uint32_t kPktBudgetUs   = AP_IDS_TIMING_PKT_BUDGET_US;

// IDSP "Msg" field: the MAVLink message id, or kNoStage if it does not fit in 16 bits.
static inline uint16_t msg_stage(uint32_t msgid)
{
    return msgid < static_cast<uint32_t>(kNoStage) ? static_cast<uint16_t>(msgid) : kNoStage;
}

class Monitor
{
public:
    // bin_width_us sets the histogram resolution (and so the range: 64 bins).
    explicit Monitor(uint32_t bin_width_us = kBinWidthUs) : _bin_width(bin_width_us != 0 ? bin_width_us : 1U)
    {
        reset();
    }

    void reset()
    {
        for (uint8_t i = 0; i < kBins; i++) {
            _bins[i] = 0;
        }
        _runs = 0;
        _overruns = 0;
        _max_us = 0;
        _max_stage = kNoStage;
        _active = false;
        _t_begin = 0;
        _t_mark = 0;
        _run_stage = kNoStage;
        _run_stage_us = 0;
    }

    // Start a run.
    void begin(uint32_t now_us)
    {
        _active = true;
        _t_begin = now_us;
        _t_mark = now_us;
        _run_stage = kNoStage;
        _run_stage_us = 0;
    }

    // Charge the time since the previous marker (or begin) to `stage`.
    void lap(uint16_t stage, uint32_t now_us)
    {
        if (!_active) {
            return;
        }
        consider(stage, now_us - _t_mark);
        _t_mark = now_us;
    }

    // Finish the run and fold it into the statistics. Time after the last lap is
    // charged to kNoStage. Unsigned subtraction keeps it correct across the
    // 32-bit micros() wrap (every 71.6 minutes).
    void end(uint32_t now_us, uint32_t budget_us = kBudgetUs)
    {
        if (!_active) {
            return;
        }
        consider(kNoStage, now_us - _t_mark);
        _active = false;

        const uint32_t dt = now_us - _t_begin;
        uint32_t idx = dt / _bin_width;
        if (idx >= kBins) {
            idx = kBins - 1U;
        }
        _bins[idx]++;
        _runs++;
        if (dt > budget_us) {
            _overruns++;
        }
        if (dt > _max_us) {
            _max_us = dt;
            _max_stage = _run_stage;
        }
    }

    uint32_t runs() const { return _runs; }
    uint32_t overruns() const { return _overruns; }
    uint32_t max_us() const { return _max_us; }
    uint16_t max_stage() const { return _max_stage; }
    uint32_t bin(uint8_t i) const { return i < kBins ? _bins[i] : 0U; }
    uint32_t bin_width_us() const { return _bin_width; }

    // Smallest bin upper edge that covers `pct` percent of the runs, clamped to
    // the observed maximum. Always >= the true percentile, and at most one bin
    // width above it, except in the overflow bin where MaxUs is returned.
    uint32_t percentile_us(uint8_t pct) const
    {
        if (_runs == 0) {
            return 0;
        }
        uint64_t target = (static_cast<uint64_t>(_runs) * pct + 99U) / 100U;   // ceil(runs * pct / 100)
        if (target == 0) {
            target = 1;
        }
        uint64_t seen = 0;
        for (uint8_t i = 0; i < kBins; i++) {
            seen += _bins[i];
            if (seen >= target) {
                if (i == kBins - 1U) {
                    return _max_us;
                }
                const uint32_t upper = (static_cast<uint32_t>(i) + 1U) * _bin_width;
                return upper < _max_us ? upper : _max_us;
            }
        }
        return _max_us;
    }

    uint32_t p99_us() const { return percentile_us(99); }

private:
    void consider(uint16_t stage, uint32_t dur_us)
    {
        if (dur_us > _run_stage_us) {
            _run_stage = stage;
            _run_stage_us = dur_us;
        }
    }

    uint32_t _bin_width;
    uint32_t _bins[kBins];
    uint32_t _runs;
    uint32_t _overruns;
    uint32_t _max_us;
    uint16_t _max_stage;
    bool _active;
    uint32_t _t_begin;
    uint32_t _t_mark;
    uint16_t _run_stage;
    uint32_t _run_stage_us;
};

} // namespace IDSTiming
