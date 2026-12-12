/*
 * Host unit tests for AP_IDS_Timing.h (SPIDERS FW-01, IDST record).
 *
 * The header is portable (no ArduPilot includes); every timestamp is supplied by
 * the test, so wrap-around, overruns, percentiles and stage attribution are all
 * checked deterministically. Build and run: tests/run_timing_tests.sh
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#include "../AP_IDS/AP_IDS_Timing.h"

using namespace IDSTiming;

static int g_checks = 0;
static int g_failures = 0;

#define CHECK(cond)                                                              \
    do {                                                                         \
        g_checks++;                                                              \
        if (!(cond)) {                                                           \
            g_failures++;                                                        \
            printf("FAIL %s:%d  %s\n", __FILE__, __LINE__, #cond);               \
        }                                                                        \
    } while (0)

#define CHECK_EQ(a, b)                                                           \
    do {                                                                         \
        g_checks++;                                                              \
        const unsigned long long va_ = static_cast<unsigned long long>(a);       \
        const unsigned long long vb_ = static_cast<unsigned long long>(b);       \
        if (va_ != vb_) {                                                        \
            g_failures++;                                                        \
            printf("FAIL %s:%d  %s == %s  (%llu vs %llu)\n", __FILE__, __LINE__, \
                   #a, #b, va_, vb_);                                            \
        }                                                                        \
    } while (0)

static void run(Monitor &m, uint32_t t0, uint32_t dt)
{
    m.begin(t0);
    m.end(t0 + dt);
}

static void test_empty()
{
    Monitor m;
    CHECK_EQ(m.runs(), 0);
    CHECK_EQ(m.max_us(), 0);
    CHECK_EQ(m.p99_us(), 0);
    CHECK_EQ(m.overruns(), 0);
    CHECK_EQ(m.max_stage(), kNoStage);
}

static void test_single_run_clamped_to_max()
{
    Monitor m;
    run(m, 1000, 100);
    CHECK_EQ(m.runs(), 1);
    CHECK_EQ(m.max_us(), 100);
    // Bin 6 covers 96..111, upper edge 112, but p99 may never exceed the observed max.
    CHECK_EQ(m.p99_us(), 100);
    CHECK_EQ(m.overruns(), 0);
}

static void test_p99_with_one_outlier()
{
    // 99 runs at 100 us and one at 800 us: the 99th sample (ceil(0.99 * 100)) is still 100 us.
    Monitor m;
    for (int i = 0; i < 99; i++) {
        run(m, static_cast<uint32_t>(i) * 200000U, 100);
    }
    run(m, 99U * 200000U, 800);
    CHECK_EQ(m.runs(), 100);
    CHECK_EQ(m.max_us(), 800);
    CHECK_EQ(m.p99_us(), 112);      // bin upper edge for 100 us
    CHECK_EQ(m.overruns(), 0);      // 800 < 900
}

static void test_p99_with_two_outliers()
{
    // 98 + 2: the 99th sample is an outlier, so p99 reaches the maximum.
    Monitor m;
    for (int i = 0; i < 98; i++) {
        run(m, static_cast<uint32_t>(i) * 200000U, 100);
    }
    run(m, 98U * 200000U, 800);
    run(m, 99U * 200000U, 800);
    CHECK_EQ(m.p99_us(), 800);      // bin edge 816 clamped to max
    CHECK_EQ(m.max_us(), 800);
}

static void test_overrun_threshold_is_strict()
{
    Monitor m;
    run(m, 0, 900);                 // exactly the budget: not an overrun
    CHECK_EQ(m.overruns(), 0);
    run(m, 10000, 901);
    CHECK_EQ(m.overruns(), 1);
    run(m, 20000, 5000);
    CHECK_EQ(m.overruns(), 2);
    // A custom budget can be passed per run.
    m.begin(30000);
    m.end(30500, 400);
    CHECK_EQ(m.overruns(), 3);
}

static void test_overflow_bin_reports_max()
{
    Monitor m;
    for (int i = 0; i < 99; i++) {
        run(m, static_cast<uint32_t>(i) * 200000U, 100);
    }
    run(m, 99U * 200000U, 5000);
    CHECK_EQ(m.max_us(), 5000);
    CHECK_EQ(m.p99_us(), 112);                       // outlier is the 100th sample
    CHECK_EQ(m.bin(kBins - 1), 1);                   // it landed in the overflow bin
    // Make the overflow bin hold the percentile: p99 must be the true max, not an edge.
    Monitor n;
    run(n, 0, 3000);
    run(n, 100000, 4000);
    CHECK_EQ(n.p99_us(), 4000);
}

static void test_micros_wraparound()
{
    Monitor m;
    m.begin(0xFFFFFF00U);
    m.end(0x00000100U);             // 512 us across the 32-bit wrap
    CHECK_EQ(m.max_us(), 512);
    CHECK_EQ(m.runs(), 1);
    m.begin(0xFFFFFFF0U);
    m.lap(3, 0x00000010U);          // 32 us charged to stage 3 across the wrap
    m.end(0x00000020U);
    CHECK_EQ(m.runs(), 2);
}

static void test_stage_attribution_follows_worst_run()
{
    Monitor m;
    // Run 1: GPS 200, IMU 500, MISSION 50, tail 50 -> total 800, worst stage IMU (4).
    m.begin(1000);
    m.lap(0, 1200);
    m.lap(4, 1700);
    m.lap(5, 1750);
    m.end(1800);
    CHECK_EQ(m.max_us(), 800);
    CHECK_EQ(m.max_stage(), 4);

    // Run 2 is shorter: the recorded stage must not change, even though GPS dominates it.
    m.begin(10000);
    m.lap(0, 10300);
    m.lap(4, 10350);
    m.end(10400);
    CHECK_EQ(m.max_us(), 800);
    CHECK_EQ(m.max_stage(), 4);

    // Run 3 is the new worst: adapters dominate.
    m.begin(20000);
    m.lap(kStageEngine, 20100);
    m.lap(0, 20200);
    m.lap(kStageAdapters, 21500);
    m.end(21550);
    CHECK_EQ(m.max_us(), 1550);
    CHECK_EQ(m.max_stage(), kStageAdapters);
}

static void test_tail_and_unmarked_time()
{
    Monitor m;
    m.begin(0);
    m.lap(0, 10);
    m.end(700);                     // 690 us after the last lap
    CHECK_EQ(m.max_us(), 700);
    CHECK_EQ(m.max_stage(), kNoStage);

    Monitor n;
    run(n, 0, 250);                 // no laps at all
    CHECK_EQ(n.max_stage(), kNoStage);
}

static void test_ties_keep_first_stage()
{
    Monitor m;
    m.begin(0);
    m.lap(1, 100);
    m.lap(2, 200);
    m.end(200);
    CHECK_EQ(m.max_stage(), 1);
    // An equal total later does not replace the recorded worst run.
    m.begin(5000);
    m.lap(7, 5200);
    m.end(5200);
    CHECK_EQ(m.max_us(), 200);
    CHECK_EQ(m.max_stage(), 1);
}

static void test_calls_without_begin_are_ignored()
{
    Monitor m;
    m.lap(1, 100);
    m.end(500);
    CHECK_EQ(m.runs(), 0);
    CHECK_EQ(m.max_us(), 0);
    m.begin(0);
    m.end(100);
    m.end(900);                     // second end of the same run is ignored
    CHECK_EQ(m.runs(), 1);
    CHECK_EQ(m.max_us(), 100);
}

static void test_reset()
{
    Monitor m;
    run(m, 0, 2000);
    m.reset();
    CHECK_EQ(m.runs(), 0);
    CHECK_EQ(m.max_us(), 0);
    CHECK_EQ(m.overruns(), 0);
    CHECK_EQ(m.bin(kBins - 1), 0);
}

static int cmp_u32(const void *a, const void *b)
{
    const uint32_t x = *static_cast<const uint32_t *>(a);
    const uint32_t y = *static_cast<const uint32_t *>(b);
    return x < y ? -1 : (x > y ? 1 : 0);
}

// Oracle: compare the histogram percentile with the exact one from a sorted copy.
static void test_percentile_against_exact()
{
    static uint32_t sorted[5000];
    const int n = 5000;
    uint32_t seed = 12345;
    Monitor m;
    uint32_t t = 0;
    uint32_t over = 0;
    uint32_t mx = 0;
    for (int i = 0; i < n; i++) {
        seed = seed * 1664525U + 1013904223U;
        uint32_t d = 20U + (seed >> 8) % 1380U;               // 20..1399 us, crosses the overflow edge
        if ((seed & 0x3F) == 0) {
            d += 3000U;                                       // occasional long outlier
        }
        sorted[i] = d;
        if (d > kBudgetUs) {
            over++;
        }
        if (d > mx) {
            mx = d;
        }
        run(m, t, d);
        t += 200000U;                                         // 5 Hz spacing, wraps eventually
    }
    qsort(sorted, static_cast<size_t>(n), sizeof(uint32_t), cmp_u32);

    CHECK_EQ(m.runs(), n);
    CHECK_EQ(m.max_us(), mx);
    CHECK_EQ(m.overruns(), over);

    static const uint8_t pcts[] = {50, 90, 95, 99, 100};
    for (unsigned k = 0; k < sizeof(pcts); k++) {
        const uint64_t idx = (static_cast<uint64_t>(n) * pcts[k] + 99U) / 100U - 1U;   // ceil(n*p/100) - 1
        const uint32_t exact = sorted[idx];
        const uint32_t got = m.percentile_us(pcts[k]);
        CHECK(got >= exact);                                  // never under-reports
        CHECK(got <= m.max_us());                             // never above the observed max
        if (exact < static_cast<uint32_t>(kBins - 1) * kBinWidthUs) {
            CHECK(got <= exact + kBinWidthUs);                // within one bin width below the overflow bin
        }
    }
}

// ------------------------------------------------------------------ IDSP: per-packet monitor
static void test_bin_width_parameter()
{
    Monitor d;
    CHECK_EQ(d.bin_width_us(), kBinWidthUs);          // default keeps the IDST resolution
    Monitor z(0);
    CHECK_EQ(z.bin_width_us(), 1);                    // zero is guarded, never a divide by zero
    run(z, 0, 7);
    CHECK_EQ(z.max_us(), 7);
    Monitor p(kPktBinWidthUs);
    CHECK_EQ(p.bin_width_us(), 4);
    // 99 packets at 30 us (bin 7: 28..31, edge 32) and one at 100 us.
    for (int i = 0; i < 99; i++) {
        run(p, static_cast<uint32_t>(i) * 1000U, 30);
    }
    run(p, 99U * 1000U, 100);
    CHECK_EQ(p.max_us(), 100);
    CHECK_EQ(p.p99_us(), 32);                          // upper edge of the 4 us bin holding 30 us
    CHECK_EQ(p.bin(7), 99);
    CHECK_EQ(p.bin(25), 1);                            // 100 / 4
}

static void test_packet_bins_overflow_edge()
{
    // With 4 us bins, 251 us is the last in-range value and 252 us the first overflow value.
    Monitor a(kPktBinWidthUs);
    run(a, 0, 251);
    CHECK_EQ(a.bin(62), 1);
    CHECK_EQ(a.p99_us(), 251);                         // edge 252 clamped to max
    Monitor b(kPktBinWidthUs);
    run(b, 0, 252);
    CHECK_EQ(b.bin(kBins - 1), 1);
    CHECK_EQ(b.p99_us(), 252);                         // overflow bin: reports the true max
    Monitor c(kPktBinWidthUs);
    run(c, 0, 90000);
    CHECK_EQ(c.bin(kBins - 1), 1);
    CHECK_EQ(c.p99_us(), 90000);
}

static void test_msg_stage_clamp()
{
    CHECK_EQ(msg_stage(0), 0);                         // HEARTBEAT
    CHECK_EQ(msg_stage(76), 76);                       // COMMAND_LONG
    CHECK_EQ(msg_stage(23), 23);                       // PARAM_SET
    CHECK_EQ(msg_stage(65534), 65534);
    CHECK_EQ(msg_stage(65535), kNoStage);              // would collide with "unknown"
    CHECK_EQ(msg_stage(0x1FFFFU), kNoStage);
    CHECK_EQ(msg_stage(0xFFFFFFU), kNoStage);          // largest 24-bit MAVLink2 id
}

// The way AP_IDS::handle_mavlink() uses the monitor: one run per packet, the whole run charged to
// the message id, so max_stage() names the message that was slowest.
static void packet(Monitor &m, uint32_t t_us, uint32_t dur_us, uint32_t msgid)
{
    m.begin(t_us);
    const uint32_t now = t_us + dur_us;
    m.lap(msg_stage(msgid), now);
    m.end(now, kPktBudgetUs);
}

static void test_packet_monitor_names_the_slowest_message()
{
    Monitor m(kPktBinWidthUs);
    for (int i = 0; i < 100; i++) {
        packet(m, static_cast<uint32_t>(i) * 10000U, 20, 0);          // heartbeats
    }
    packet(m, 2000000U, 150, 76);                                       // COMMAND_LONG: slow but within 180 us
    CHECK_EQ(m.max_us(), 150);
    CHECK_EQ(m.max_stage(), 76);
    CHECK_EQ(m.overruns(), 0);
    packet(m, 2100000U, 200, 23);                                       // PARAM_SET: over the 180 us budget
    CHECK_EQ(m.max_us(), 200);
    CHECK_EQ(m.max_stage(), 23);
    CHECK_EQ(m.overruns(), 1);
    packet(m, 2200000U, 60, 84);                                        // faster later packet changes nothing
    CHECK_EQ(m.max_stage(), 23);
    CHECK_EQ(m.runs(), 103);                                            // "Pkts"
    // 103 packets: the 99th percentile is the 102nd smallest = the 150 us one (bin 37, edge 152).
    CHECK_EQ(m.p99_us(), 152);
    // Exactly at the budget is not an overrun; one over is.
    packet(m, 2300000U, 180, 1);
    CHECK_EQ(m.overruns(), 1);
    packet(m, 2400000U, 181, 1);
    CHECK_EQ(m.overruns(), 2);
}

static void test_packet_zero_length_and_wide_ids()
{
    Monitor m(kPktBinWidthUs);
    packet(m, 0, 0, 76);                                                // below clock resolution
    CHECK_EQ(m.runs(), 1);
    CHECK_EQ(m.max_us(), 0);
    CHECK_EQ(m.max_stage(), kNoStage);                                  // unknown, never a wrong id
    packet(m, 1000, 40, 0x1234U);
    CHECK_EQ(m.max_stage(), 0x1234);
    packet(m, 2000, 90, 0x12345U);                                      // id too wide for 16 bits
    CHECK_EQ(m.max_us(), 90);
    CHECK_EQ(m.max_stage(), kNoStage);
}

static void test_percentile_against_exact_packet_bins()
{
    static uint32_t sorted[4000];
    const int n = 4000;
    uint32_t seed = 987654321U;
    Monitor m(kPktBinWidthUs);
    uint32_t t = 0;
    uint32_t over = 0;
    uint32_t mx = 0;
    for (int i = 0; i < n; i++) {
        seed = seed * 1664525U + 1013904223U;
        uint32_t d = 1U + (seed >> 8) % 300U;                  // 1..300 us, crosses the 252 us overflow edge
        sorted[i] = d;
        if (d > kPktBudgetUs) {
            over++;
        }
        if (d > mx) {
            mx = d;
        }
        m.begin(t);
        m.end(t + d, kPktBudgetUs);                            // run() would use the 900 us task budget
        t += 3000U;
    }
    qsort(sorted, static_cast<size_t>(n), sizeof(uint32_t), cmp_u32);
    CHECK_EQ(m.runs(), n);
    CHECK_EQ(m.max_us(), mx);
    CHECK_EQ(m.overruns(), over);
    static const uint8_t pcts[] = {50, 90, 99, 100};
    for (unsigned k = 0; k < sizeof(pcts); k++) {
        const uint64_t idx = (static_cast<uint64_t>(n) * pcts[k] + 99U) / 100U - 1U;
        const uint32_t exact = sorted[idx];
        const uint32_t got = m.percentile_us(pcts[k]);
        CHECK(got >= exact);
        CHECK(got <= m.max_us());
        if (exact < static_cast<uint32_t>(kBins - 1) * kPktBinWidthUs) {
            CHECK(got <= exact + kPktBinWidthUs);               // within one 4 us bin
        }
    }
}

int main()
{
    test_empty();
    test_single_run_clamped_to_max();
    test_p99_with_one_outlier();
    test_p99_with_two_outliers();
    test_overrun_threshold_is_strict();
    test_overflow_bin_reports_max();
    test_micros_wraparound();
    test_stage_attribution_follows_worst_run();
    test_tail_and_unmarked_time();
    test_ties_keep_first_stage();
    test_calls_without_begin_are_ignored();
    test_reset();
    test_percentile_against_exact();
    test_bin_width_parameter();
    test_packet_bins_overflow_edge();
    test_msg_stage_clamp();
    test_packet_monitor_names_the_slowest_message();
    test_packet_zero_length_and_wide_ids();
    test_percentile_against_exact_packet_bins();
    printf("%d checks, %d failures\n", g_checks, g_failures);
    return g_failures == 0 ? 0 : 1;
}
