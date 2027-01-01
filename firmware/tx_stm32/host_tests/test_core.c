/* 主机测试：LD2410C 解析 / 11 字节帧编码 / 窗口调度。
 * 期望帧向量由 gen_vectors.py 调用 tools/protocol.py 生成到 protocol_vectors.h。
 */
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "frame_encode.h"
#include "ld2410_parse.h"
#include "protocol_vectors.h"
#include "radar_config.h"
#include "tx_schedule.h"

static int g_checks;
static int g_failures;

#define CHECK(cond)                                                          \
    do {                                                                     \
        g_checks++;                                                          \
        if (!(cond)) {                                                       \
            g_failures++;                                                    \
            printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond);           \
        }                                                                    \
    } while (0)

#define CHECK_EQ(actual, expected)                                           \
    do {                                                                     \
        unsigned long a_ = (unsigned long)(actual);                          \
        unsigned long e_ = (unsigned long)(expected);                        \
        g_checks++;                                                          \
        if (a_ != e_) {                                                      \
            g_failures++;                                                    \
            printf("FAIL %s:%d: %s = %lu (0x%lX), expected %lu (0x%lX)\n",   \
                   __FILE__, __LINE__, #actual, a_, a_, e_, e_);             \
        }                                                                    \
    } while (0)

static void test_crc8(void)
{
    CHECK_EQ(protocol_crc8((const uint8_t *)"", 0u), 0u);
    CHECK_EQ(protocol_crc8((const uint8_t *)"123456789", 9u), VECTOR_CRC8_123456789);
}

static void test_frame_vectors(void)
{
    for (size_t i = 0; i < PROTOCOL_FRAME_VECTOR_COUNT; i++) {
        const protocol_frame_vector_t *v = &PROTOCOL_FRAME_VECTORS[i];
        tx_report_t r;
        r.seq = v->seq;
        r.state = v->state;
        r.distance_cm = v->distance_cm;
        r.moving_energy = v->moving_energy;
        r.static_energy = v->static_energy;
        r.flags = v->flags;

        uint8_t frame[WIRE_LEN];
        frame_encode(&r, frame);
        CHECK(memcmp(frame, v->frame, WIRE_LEN) == 0);
        CHECK_EQ(frame[0], 0xA5u);
        CHECK_EQ(frame[1], 0x5Au);
        CHECK_EQ(frame[2], 0x01u);
        CHECK_EQ(frame[10], protocol_crc8(frame + 2, 8u));

        tx_report_t decoded;
        memset(&decoded, 0, sizeof(decoded));
        CHECK(frame_decode(frame, &decoded) == 1);
        CHECK_EQ(decoded.seq, r.seq);
        CHECK_EQ(decoded.state, r.state);
        CHECK_EQ(decoded.distance_cm, r.distance_cm);
        CHECK_EQ(decoded.moving_energy, r.moving_energy);
        CHECK_EQ(decoded.static_energy, r.static_energy);
        CHECK_EQ(decoded.flags, r.flags);
    }
}

static void test_frame_validation_and_clamp(void)
{
    const protocol_frame_vector_t *v = &PROTOCOL_FRAME_VECTORS[0];
    uint8_t bad[WIRE_LEN];
    tx_report_t out;

    memcpy(bad, v->frame, WIRE_LEN);
    bad[10] ^= 0xFFu;
    CHECK(frame_decode(bad, &out) == 0); /* CRC 错 */

    memcpy(bad, v->frame, WIRE_LEN);
    bad[0] = 0x00u;
    CHECK(frame_decode(bad, &out) == 0); /* 帧头错 */

    memcpy(bad, v->frame, WIRE_LEN);
    bad[2] = 0x02u;
    bad[10] = protocol_crc8(bad + 2, 8u);
    CHECK(frame_decode(bad, &out) == 0); /* 未知类型 */

    memcpy(bad, v->frame, WIRE_LEN);
    bad[4] = 0x04u;
    bad[10] = protocol_crc8(bad + 2, 8u);
    CHECK(frame_decode(bad, &out) == 0); /* state 非法 */

    /* 固件健壮性：越界 state/能量组帧时钳位。 */
    tx_report_t over;
    over.seq = 9u;
    over.state = 7u;
    over.distance_cm = 0x1234u;
    over.moving_energy = 150u;
    over.static_energy = 101u;
    over.flags = 0xFFu;
    uint8_t frame[WIRE_LEN];
    frame_encode(&over, frame);
    CHECK_EQ(frame[4], 3u);
    CHECK_EQ(frame[7], 100u);
    CHECK_EQ(frame[8], 100u);
    CHECK_EQ(frame[5], 0x34u);
    CHECK_EQ(frame[6], 0x12u);
    CHECK(frame_decode(frame, &out) == 1);
    CHECK_EQ(out.state, 3u);
    CHECK_EQ(out.moving_energy, 100u);
    CHECK_EQ(out.static_energy, 100u);
}

static int feed_all(ld2410_parser_t *p, const uint8_t *data, size_t n, ld2410_frame_t *last)
{
    int count = 0;
    for (size_t i = 0; i < n; i++) {
        ld2410_frame_t f;
        if (ld2410_parser_push_byte(p, data[i], &f)) {
            count++;
            if (last != NULL) {
                *last = f;
            }
        }
    }
    return count;
}

static void test_ld2410_manual_and_real(void)
{
    ld2410_parser_t p;
    ld2410_frame_t f;

    /* 1) 手册示例帧（docs/04 §1.2） */
    ld2410_parser_init(&p);
    CHECK_EQ(feed_all(&p, LD_VECTOR_MANUAL, sizeof(LD_VECTOR_MANUAL), &f), 1);
    CHECK_EQ(f.state, 2u);
    CHECK_EQ(f.moving_distance_cm, 81u);
    CHECK_EQ(f.moving_energy, 0u);
    CHECK_EQ(f.static_distance_cm, 0u);
    CHECK_EQ(f.static_energy, 59u);
    CHECK_EQ(f.detection_distance_cm, 0u);
    CHECK_EQ(p.len, 0u);
    CHECK_EQ(p.stats.frames_valid, 1u);
    CHECK_EQ(p.stats.payload_rejected, 0u);
    CHECK_EQ(p.stats.bad_tail, 0u);
    CHECK_EQ(p.stats.bad_len, 0u);
    CHECK_EQ(p.stats.junk_bytes, 0u);

    /* 2) 实测风格帧，半帧分两次喂入 */
    ld2410_parser_init(&p);
    CHECK_EQ(feed_all(&p, LD_VECTOR_REAL, 7u, &f), 0);
    CHECK_EQ(p.len, 7u);
    CHECK_EQ(p.stats.junk_bytes, 0u);
    CHECK_EQ(feed_all(&p, LD_VECTOR_REAL + 7u, sizeof(LD_VECTOR_REAL) - 7u, &f), 1);
    CHECK_EQ(f.state, 3u);
    CHECK_EQ(f.moving_distance_cm, 73u);
    CHECK_EQ(f.moving_energy, 100u);
    CHECK_EQ(f.static_distance_cm, 63u);
    CHECK_EQ(f.static_energy, 100u);
    CHECK_EQ(f.detection_distance_cm, 32u);
    CHECK_EQ(p.len, 0u);
    CHECK_EQ(p.stats.junk_bytes, 0u);

    /* 3) 一次喂入两帧（push 接口） */
    uint8_t two[sizeof(LD_VECTOR_REAL) * 2u];
    memcpy(two, LD_VECTOR_REAL, sizeof(LD_VECTOR_REAL));
    memcpy(two + sizeof(LD_VECTOR_REAL), LD_VECTOR_MANUAL, sizeof(LD_VECTOR_MANUAL));
    ld2410_frame_t frames[2];
    ld2410_parser_init(&p);
    CHECK_EQ(ld2410_parser_push(&p, two, sizeof(two), frames, 2u), 2u);
    CHECK_EQ(frames[0].state, 3u);
    CHECK_EQ(frames[0].detection_distance_cm, 32u);
    CHECK_EQ(frames[1].state, 2u);
    CHECK_EQ(frames[1].static_energy, 59u);
    CHECK_EQ(p.len, 0u);
}

static void test_ld2410_resync_and_rejects(void)
{
    ld2410_parser_t p;
    ld2410_frame_t f;

    /* 1) 垃圾字节 + 尾部帧头前缀保留（与 tools/protocol.py 测试 #11 对齐） */
    ld2410_parser_init(&p);
    const uint8_t prefix[2] = {0x12u, 0x34u};
    const uint8_t suffix[3] = {0x99u, 0xF4u, 0xF3u};
    CHECK_EQ(feed_all(&p, prefix, sizeof(prefix), NULL), 0);
    CHECK_EQ(feed_all(&p, LD_VECTOR_MANUAL, sizeof(LD_VECTOR_MANUAL), &f), 1);
    CHECK_EQ(f.state, 2u);
    CHECK_EQ(feed_all(&p, suffix, sizeof(suffix), NULL), 0);
    CHECK_EQ(p.stats.junk_bytes, 3u); /* 0x12 0x34 + 0x99；F4 F3 保留 */
    CHECK_EQ(p.len, 2u);
    CHECK_EQ(p.buf[0], 0xF4u);
    CHECK_EQ(p.buf[1], 0xF3u);
    CHECK_EQ(feed_all(&p, LD_VECTOR_REAL + 2u, sizeof(LD_VECTOR_REAL) - 2u, &f), 1);
    CHECK_EQ(f.state, 3u);
    CHECK_EQ(p.len, 0u);
    CHECK_EQ(p.stats.junk_bytes, 3u);

    /* 2) 坏帧尾：统计 bad_tail，跳过 1 字节重扫（Python 测试 #12） */
    uint8_t bad_tail[sizeof(LD_VECTOR_MANUAL)];
    memcpy(bad_tail, LD_VECTOR_MANUAL, sizeof(bad_tail));
    bad_tail[sizeof(bad_tail) - 1u] = 0x00u;
    ld2410_parser_init(&p);
    CHECK_EQ(feed_all(&p, bad_tail, sizeof(bad_tail), NULL), 0);
    CHECK_EQ(p.stats.bad_tail, 1u);
    CHECK_EQ(p.stats.junk_bytes, sizeof(bad_tail));
    CHECK_EQ(p.len, 0u);
    CHECK_EQ(feed_all(&p, LD_VECTOR_MANUAL, sizeof(LD_VECTOR_MANUAL), &f), 1);
    CHECK_EQ(f.state, 2u);
    CHECK_EQ(p.stats.bad_tail, 1u);
    CHECK_EQ(p.stats.junk_bytes, sizeof(bad_tail));

    /* 3) 超大长度假帧头不得卡住后续真帧（Python 测试 #13） */
    uint8_t fake_hdr[16] = {0xF4u, 0xF3u, 0xF2u, 0xF1u, 0xE7u, 0x03u,
                            0u, 0u, 0u, 0u, 0u, 0u, 0u, 0u, 0u, 0u}; /* len=999 */
    ld2410_parser_init(&p);
    CHECK_EQ(feed_all(&p, fake_hdr, sizeof(fake_hdr), NULL), 0);
    CHECK_EQ(feed_all(&p, LD_VECTOR_MANUAL, sizeof(LD_VECTOR_MANUAL), &f), 1);
    CHECK_EQ(f.state, 2u);
    CHECK_EQ(p.stats.bad_len, 1u);
    CHECK_EQ(p.stats.junk_bytes, sizeof(fake_hdr));
    CHECK_EQ(p.len, 0u);

    /* 4) 工程模式类型 0x01 忽略，不计垃圾（Python 测试 #14） */
    uint8_t eng[sizeof(LD_VECTOR_MANUAL)];
    memcpy(eng, LD_VECTOR_MANUAL, sizeof(eng));
    eng[6] = 0x01u;
    ld2410_parser_init(&p);
    CHECK_EQ(feed_all(&p, eng, sizeof(eng), NULL), 0);
    CHECK_EQ(p.len, 0u);
    CHECK_EQ(p.stats.frames_valid, 0u);
    CHECK_EQ(p.stats.payload_rejected, 0u);
    CHECK_EQ(p.stats.bad_tail, 0u);
    CHECK_EQ(p.stats.bad_len, 0u);
    CHECK_EQ(p.stats.junk_bytes, 0u);

    /* 5) 普通模式负载中 0xAA / 0x55 / 0x00 / state 校验失败 -> 整帧丢弃并计数 */
    static const size_t bad_offsets[] = {6u + 1u, 6u + 2u, 6u + 11u, 6u + 12u};
    static const uint8_t bad_values[] = {0xABu, 0x04u, 0x54u, 0x01u};
    for (size_t i = 0; i < sizeof(bad_offsets) / sizeof(bad_offsets[0]); i++) {
        uint8_t bad[sizeof(LD_VECTOR_MANUAL)];
        memcpy(bad, LD_VECTOR_MANUAL, sizeof(bad));
        bad[bad_offsets[i]] = bad_values[i];
        ld2410_parser_init(&p);
        CHECK_EQ(feed_all(&p, bad, sizeof(bad), NULL), 0);
        CHECK_EQ(p.len, 0u);
        CHECK_EQ(p.stats.payload_rejected, 1u);
        CHECK_EQ(p.stats.frames_valid, 0u);
        CHECK_EQ(p.stats.bad_tail, 0u);
        CHECK_EQ(p.stats.junk_bytes, 0u);
        /* 后续真帧仍可解析 */
        CHECK_EQ(feed_all(&p, LD_VECTOR_MANUAL, sizeof(LD_VECTOR_MANUAL), &f), 1);
        CHECK_EQ(p.stats.payload_rejected, 1u);
        CHECK_EQ(p.stats.frames_valid, 1u);
    }

    /* 6) 前缀 F4 F3 后接完整帧：前两个字节计垃圾，帧正常解析 */
    const uint8_t lead[2] = {0xF4u, 0xF3u};
    ld2410_parser_init(&p);
    CHECK_EQ(feed_all(&p, lead, sizeof(lead), NULL), 0);
    CHECK_EQ(feed_all(&p, LD_VECTOR_MANUAL, sizeof(LD_VECTOR_MANUAL), &f), 1);
    CHECK_EQ(p.stats.junk_bytes, 2u);
    CHECK_EQ(f.state, 2u);
}

static void feed_ld(tx_scheduler_t *s, uint8_t state, uint16_t moving_cm, uint8_t moving_energy,
                    uint16_t static_cm, uint8_t static_energy, uint16_t detect_cm, uint32_t now_ms)
{
    ld2410_frame_t f;
    f.state = state;
    f.moving_distance_cm = moving_cm;
    f.moving_energy = moving_energy;
    f.static_distance_cm = static_cm;
    f.static_energy = static_energy;
    f.detection_distance_cm = detect_cm;
    tx_scheduler_on_radar_frame(s, &f, now_ms);
}

static void test_window(void)
{
#if defined(TX_WINDOW_FULL_DAY) && TX_WINDOW_FULL_DAY
    /* 24 h 测试窗口：合法时间恒开，非法时间仍拒绝 */
    CHECK(tx_window_is_open(0u, 0u) == 1);
    CHECK(tx_window_is_open(12u, 34u) == 1);
    CHECK(tx_window_is_open(18u, 59u) == 1);
    CHECK(tx_window_is_open(19u, 0u) == 1);
    CHECK(tx_window_is_open(22u, 0u) == 1);
    CHECK(tx_window_is_open(23u, 59u) == 1);
    CHECK(tx_window_is_open(24u, 0u) == 0);
    CHECK(tx_window_is_open(19u, 60u) == 0);
#else
    CHECK(tx_window_is_open(18u, 59u) == 0);
    CHECK(tx_window_is_open(19u, 0u) == 1);
    CHECK(tx_window_is_open(21u, 59u) == 1);
    CHECK(tx_window_is_open(22u, 0u) == 0);
    CHECK(tx_window_is_open(0u, 0u) == 0);
    CHECK(tx_window_is_open(12u, 0u) == 0);
    CHECK(tx_window_is_open(24u, 0u) == 0);
    CHECK(tx_window_is_open(19u, 60u) == 0);
#endif
}

static void test_scheduler_basic(void)
{
    tx_scheduler_t s;
    tx_report_t r;

    tx_scheduler_init(&s);
    /* 窗口外不发送 */
    CHECK(tx_scheduler_tick(&s, 1000u, 0, &r) == 0);
    CHECK(tx_scheduler_tick(&s, 10200u, 0, &r) == 0);

    /* 进入窗口立即发一帧 State=0 心跳（Flags=IN_WINDOW），seq=0 */
    CHECK(tx_scheduler_tick(&s, 10300u, 1, &r) == 1);
    CHECK_EQ(r.seq, 0u);
    CHECK_EQ(r.state, 0u);
    CHECK_EQ(r.distance_cm, 0u);
    CHECK_EQ(r.moving_energy, 0u);
    CHECK_EQ(r.static_energy, 0u);
    CHECK_EQ(r.flags, FLAG_IN_WINDOW);

    /* 10 Hz（100 ms）周期；不足 100 ms 不发 */
    CHECK(tx_scheduler_tick(&s, 10399u, 1, &r) == 0);
    CHECK(tx_scheduler_tick(&s, 10500u, 1, &r) == 1);
    CHECK_EQ(r.seq, 1u);
    CHECK_EQ(r.state, 0u);
    CHECK_EQ(r.flags, FLAG_IN_WINDOW);
    CHECK(tx_scheduler_tick(&s, 10599u, 1, &r) == 0);
    CHECK(tx_scheduler_tick(&s, 10700u, 1, &r) == 1);
    CHECK_EQ(r.seq, 2u);

    /* 收到雷达帧：状态 0 -> 3，立即补发（不必等 100 ms） */
    feed_ld(&s, 3u, 73u, 100u, 63u, 100u, 42u, 10800u);
    CHECK(tx_scheduler_tick(&s, 10800u, 1, &r) == 1);
    CHECK_EQ(r.seq, 3u);
    CHECK_EQ(r.state, 3u);
    CHECK_EQ(r.distance_cm, 42u); /* Distance = 探测距离 */
    CHECK_EQ(r.moving_energy, 100u);
    CHECK_EQ(r.static_energy, 100u);
    CHECK_EQ(r.flags, FLAG_IN_WINDOW);
    /* 状态未变且不足 100 ms 不发 */
    CHECK(tx_scheduler_tick(&s, 10801u, 1, &r) == 0);
    CHECK(tx_scheduler_tick(&s, 10899u, 1, &r) == 0);
    CHECK(tx_scheduler_tick(&s, 11000u, 1, &r) == 1);
    CHECK_EQ(r.seq, 4u);
    CHECK_EQ(r.state, 3u);

    /* 状态 3 -> 1 立即补发 */
    feed_ld(&s, 1u, 73u, 80u, 0u, 0u, 49u, 11050u);
    CHECK(tx_scheduler_tick(&s, 11050u, 1, &r) == 1);
    CHECK_EQ(r.seq, 5u);
    CHECK_EQ(r.state, 1u);
    CHECK_EQ(r.distance_cm, 49u);
    CHECK_EQ(r.moving_energy, 80u);
    CHECK_EQ(r.static_energy, 0u);

    /* 状态 1 -> 0 立即补发，随后 State=0 心跳继续 10 Hz */
    feed_ld(&s, 0u, 0u, 0u, 0u, 0u, 0u, 11100u);
    CHECK(tx_scheduler_tick(&s, 11100u, 1, &r) == 1);
    CHECK_EQ(r.seq, 6u);
    CHECK_EQ(r.state, 0u);
    CHECK_EQ(r.flags, FLAG_IN_WINDOW);
    CHECK(tx_scheduler_tick(&s, 11199u, 1, &r) == 0);
    CHECK(tx_scheduler_tick(&s, 11300u, 1, &r) == 1);
    CHECK_EQ(r.seq, 7u);
    CHECK_EQ(r.state, 0u);
    CHECK(tx_scheduler_tick(&s, 11500u, 1, &r) == 1);
    CHECK_EQ(r.seq, 8u);
    CHECK_EQ(r.state, 0u);
    CHECK_EQ(r.flags, FLAG_IN_WINDOW);

    tx_report_t bad;
    CHECK(tx_scheduler_tick(&s, 11501u, 1, &bad) == 0);
}

static void test_scheduler_timeout_and_reentry(void)
{
    tx_scheduler_t s;
    tx_report_t r;

    tx_scheduler_init(&s);
    CHECK(tx_scheduler_tick(&s, 20000u, 1, &r) == 1);
    CHECK_EQ(r.seq, 0u);
    CHECK_EQ(r.flags, FLAG_IN_WINDOW);
    CHECK(tx_scheduler_tick(&s, 20800u, 1, &r) == 1);
    CHECK_EQ(r.seq, 1u);
    CHECK_EQ(r.flags, FLAG_IN_WINDOW);

    feed_ld(&s, 3u, 100u, 100u, 90u, 100u, 42u, 21000u);
    CHECK(tx_scheduler_tick(&s, 21000u, 1, &r) == 1);
    CHECK_EQ(r.seq, 2u);
    CHECK_EQ(r.state, 3u);
    CHECK_EQ(r.flags, FLAG_IN_WINDOW);
    CHECK(tx_scheduler_tick(&s, 21200u, 1, &r) == 1);
    CHECK_EQ(r.seq, 3u);

    /* 不再有新帧：21200 后周期发送直到 29000（21000+8000 仍不算超时） */
    CHECK(tx_scheduler_tick(&s, 28800u, 1, &r) == 1);
    CHECK_EQ(r.seq, 4u);
    CHECK_EQ(r.state, 3u);
    CHECK_EQ(r.flags, FLAG_IN_WINDOW);
    CHECK(tx_scheduler_tick(&s, 28899u, 1, &r) == 0);
    CHECK(tx_scheduler_tick(&s, 29000u, 1, &r) == 1);
    CHECK_EQ(r.seq, 5u);
    CHECK_EQ(r.state, 3u);
    CHECK_EQ(r.flags, FLAG_IN_WINDOW);

    /* 29001：超过 8 s -> SENSOR_FAULT，state 归 0，立即补发 */
    CHECK(tx_scheduler_tick(&s, 29001u, 1, &r) == 1);
    CHECK_EQ(r.seq, 6u);
    CHECK_EQ(r.state, 0u);
    CHECK_EQ(r.distance_cm, 0u);
    CHECK_EQ(r.moving_energy, 0u);
    CHECK_EQ(r.static_energy, 0u);
    CHECK_EQ(r.flags, FLAG_IN_WINDOW | FLAG_SENSOR_FAULT);
    CHECK(tx_scheduler_tick(&s, 29002u, 1, &r) == 0);

    /* 新帧恢复：故障清除并立即补发 */
    feed_ld(&s, 2u, 0u, 0u, 30u, 55u, 30u, 29100u);
    CHECK(tx_scheduler_tick(&s, 29100u, 1, &r) == 1);
    CHECK_EQ(r.seq, 7u);
    CHECK_EQ(r.state, 2u);
    CHECK_EQ(r.distance_cm, 30u);
    CHECK_EQ(r.moving_energy, 0u);
    CHECK_EQ(r.static_energy, 55u);
    CHECK_EQ(r.flags, FLAG_IN_WINDOW);

    /* 故障期间 state 原本就是 0：故障标志变化也立即补发 */
    tx_scheduler_init(&s);
    CHECK(tx_scheduler_tick(&s, 40000u, 1, &r) == 1); /* 进入窗口 seq=0 flags=1 */
    CHECK_EQ(r.seq, 0u);
    CHECK(tx_scheduler_tick(&s, 48001u, 1, &r) == 1); /* 超时 8001ms */
    CHECK_EQ(r.seq, 1u);
    CHECK_EQ(r.state, 0u);
    CHECK_EQ(r.flags, FLAG_IN_WINDOW | FLAG_SENSOR_FAULT);

    /* 窗口关闭再打开：清旧数据、给 8 s 宽限、立即发 State=0 心跳（无故障位） */
    tx_scheduler_init(&s);
    CHECK(tx_scheduler_tick(&s, 1000u, 1, &r) == 1);
    CHECK_EQ(r.seq, 0u);
    feed_ld(&s, 3u, 100u, 100u, 90u, 100u, 50u, 1100u);
    CHECK(tx_scheduler_tick(&s, 1100u, 1, &r) == 1);
    CHECK_EQ(r.seq, 1u);
    CHECK_EQ(r.state, 3u);
    CHECK(tx_scheduler_tick(&s, 1200u, 0, &r) == 0);
    CHECK(tx_scheduler_tick(&s, 90000u, 0, &r) == 0);
    CHECK(tx_scheduler_tick(&s, 90001u, 1, &r) == 1);
    CHECK_EQ(r.seq, 2u);
    CHECK_EQ(r.state, 0u);
    CHECK_EQ(r.distance_cm, 0u);
    CHECK_EQ(r.flags, FLAG_IN_WINDOW);
    CHECK(tx_scheduler_tick(&s, 90002u, 1, &r) == 0);
    /* 宽限内仍不算故障 */
    CHECK(tx_scheduler_tick(&s, 98001u, 1, &r) == 1);
    CHECK_EQ(r.seq, 3u);
    CHECK_EQ(r.flags, FLAG_IN_WINDOW);
    CHECK(tx_scheduler_tick(&s, 98002u, 1, &r) == 1);
    CHECK_EQ(r.seq, 4u);
    CHECK_EQ(r.flags, FLAG_IN_WINDOW | FLAG_SENSOR_FAULT);
}

static void test_scheduler_encode_end_to_end(void)
{
    tx_scheduler_t s;
    tx_report_t r;
    uint8_t frame[WIRE_LEN];

    tx_scheduler_init(&s);
    CHECK(tx_scheduler_tick(&s, 0u, 1, &r) == 1);
    frame_encode(&r, frame);
    /* 与 tools/protocol.py: Report(seq=0, state=0, dist=0, mov=0, sta=0, flags=1) 一致 */
    CHECK(memcmp(frame, PROTOCOL_FRAME_VECTORS[1].frame, WIRE_LEN) == 0);

    feed_ld(&s, 1u, 73u, 100u, 0u, 0u, 73u, 50u);
    CHECK(tx_scheduler_tick(&s, 50u, 1, &r) == 1);
    frame_encode(&r, frame);
    /* 与 tools/protocol.py: Report(seq=1, state=1, dist=73, mov=100, sta=0, flags=1) 一致 */
    CHECK(memcmp(frame, PROTOCOL_FRAME_VECTORS[5].frame, WIRE_LEN) == 0);
}

static void test_radar_config_commands(void)
{
    uint8_t f[RADAR_CMD_FRAME_MAX];
    size_t n;

    /* 手册 2.2.1 进入配置模式 */
    static const uint8_t ENTER_REF[] = {
        0xFD, 0xFC, 0xFB, 0xFA, 0x04, 0x00, 0xFF, 0x00, 0x01, 0x00, 0x04, 0x03, 0x02, 0x01
    };
    n = radar_cmd_enter_config(f, sizeof(f));
    CHECK_EQ(n, sizeof(ENTER_REF));
    CHECK(n == sizeof(ENTER_REF) && memcmp(f, ENTER_REF, sizeof(ENTER_REF)) == 0);

    /* 手册 2.2.2 退出配置模式 */
    static const uint8_t EXIT_REF[] = {
        0xFD, 0xFC, 0xFB, 0xFA, 0x02, 0x00, 0xFE, 0x00, 0x04, 0x03, 0x02, 0x01
    };
    n = radar_cmd_exit_config(f, sizeof(f));
    CHECK_EQ(n, sizeof(EXIT_REF));
    CHECK(n == sizeof(EXIT_REF) && memcmp(f, EXIT_REF, sizeof(EXIT_REF)) == 0);

    /* 手册 2.2.3：最大距离门 8/8，无人持续时间 5s */
    static const uint8_t MAXDIST_REF[] = {
        0xFD, 0xFC, 0xFB, 0xFA, 0x14, 0x00, 0x60, 0x00,
        0x00, 0x00, 0x08, 0x00, 0x00, 0x00,
        0x01, 0x00, 0x08, 0x00, 0x00, 0x00,
        0x02, 0x00, 0x05, 0x00, 0x00, 0x00,
        0x04, 0x03, 0x02, 0x01
    };
    n = radar_cmd_set_max_dist_duration(f, sizeof(f), 8u, 8u, 5u);
    CHECK_EQ(n, sizeof(MAXDIST_REF));
    CHECK(n == sizeof(MAXDIST_REF) && memcmp(f, MAXDIST_REF, sizeof(MAXDIST_REF)) == 0);

    /* 本项目参数：最大门 8/8、无人持续时间 1s */
    n = radar_cmd_set_max_dist_duration(f, sizeof(f), RADAR_MAX_MOVE_GATE,
                                        RADAR_MAX_STILL_GATE, RADAR_NO_ONE_DURATION_SEC);
    CHECK_EQ(n, 30u);
    CHECK_EQ(f[4], 0x14u);
    CHECK_EQ(f[6], 0x60u);
    CHECK_EQ(f[10], RADAR_MAX_MOVE_GATE);
    CHECK_EQ(f[16], RADAR_MAX_STILL_GATE);
    CHECK_EQ(f[22], RADAR_NO_ONE_DURATION_SEC & 0xFFu);
    CHECK_EQ(f[23], (RADAR_NO_ONE_DURATION_SEC >> 8) & 0xFFu);
    CHECK_EQ(f[26], 0x04u);
    CHECK_EQ(f[29], 0x01u);

    /* 手册 2.2.7：距离门 3 运动/静止灵敏度 40 */
    static const uint8_t GATE_REF[] = {
        0xFD, 0xFC, 0xFB, 0xFA, 0x14, 0x00, 0x64, 0x00,
        0x00, 0x00, 0x03, 0x00, 0x00, 0x00,
        0x01, 0x00, 0x28, 0x00, 0x00, 0x00,
        0x02, 0x00, 0x28, 0x00, 0x00, 0x00,
        0x04, 0x03, 0x02, 0x01
    };
    n = radar_cmd_set_gate_sens(f, sizeof(f), 3u, 40u, 40u);
    CHECK_EQ(n, sizeof(GATE_REF));
    CHECK(n == sizeof(GATE_REF) && memcmp(f, GATE_REF, sizeof(GATE_REF)) == 0);

    /* 9 个距离门逐门配置：门号/运动/静止灵敏度字节正确 */
    for (uint8_t gate = 0u; gate < RADAR_GATE_COUNT; gate++) {
        n = radar_cmd_set_gate_sens(f, sizeof(f), gate,
                                    radar_motion_sens[gate], radar_static_sens[gate]);
        CHECK_EQ(n, 30u);
        CHECK_EQ(f[6], 0x64u);
        CHECK_EQ(f[10], gate);
        CHECK_EQ(f[16], radar_motion_sens[gate]);
        CHECK_EQ(f[22], radar_static_sens[gate]);
        CHECK(radar_motion_sens[gate] < 50u);
        CHECK(radar_static_sens[gate] <= 30u);
    }

    n = radar_cmd_restart(f, sizeof(f));
    CHECK_EQ(n, 12u);
    CHECK_EQ(f[4], 0x02u);
    CHECK_EQ(f[6], 0xA3u);

    /* 容量不足应返回 0 */
    CHECK_EQ(radar_cmd_build(f, 11u, RADAR_CMD_EXIT_CONFIG, NULL, 0u), 0u);
    CHECK_EQ(radar_cmd_build(NULL, sizeof(f), RADAR_CMD_EXIT_CONFIG, NULL, 0u), 0u);
    CHECK_EQ(radar_cmd_build(f, sizeof(f), RADAR_CMD_EXIT_CONFIG, NULL, 1u), 0u);

    /* ACK 识别：成功、带噪声前缀、错误命令/失败状态/截断 */
    static const uint8_t ACK_60[] = {
        0xFD, 0xFC, 0xFB, 0xFA, 0x04, 0x00, 0x60, 0x01, 0x00, 0x00, 0x04, 0x03, 0x02, 0x01
    };
    static const uint8_t ACK_60_NOISY[] = {
        0x11, 0x22, 0xFD, 0xFC, 0xFB, 0xFA, 0x04, 0x00, 0x60, 0x01, 0x00, 0x00, 0x04, 0x03, 0x02, 0x01
    };
    static const uint8_t ACK_60_BAD[] = {
        0xFD, 0xFC, 0xFB, 0xFA, 0x04, 0x00, 0x60, 0x01, 0x01, 0x00, 0x04, 0x03, 0x02, 0x01
    };
    CHECK(radar_ack_find(ACK_60, sizeof(ACK_60), RADAR_CMD_SET_MAX_DIST_DURATION) == 1);
    CHECK(radar_ack_find(ACK_60_NOISY, sizeof(ACK_60_NOISY), RADAR_CMD_SET_MAX_DIST_DURATION) == 1);
    CHECK(radar_ack_find(ACK_60, sizeof(ACK_60), RADAR_CMD_SET_GATE_SENS) == 0);
    CHECK(radar_ack_find(ACK_60_BAD, sizeof(ACK_60_BAD), RADAR_CMD_SET_MAX_DIST_DURATION) == 0);
    CHECK(radar_ack_find(ACK_60, sizeof(ACK_60) - 1u, RADAR_CMD_SET_MAX_DIST_DURATION) == 0);
    CHECK(radar_ack_find(NULL, 0u, RADAR_CMD_SET_MAX_DIST_DURATION) == 0);
}

int main(void)
{
    test_crc8();
    test_frame_vectors();
    test_frame_validation_and_clamp();
    test_ld2410_manual_and_real();
    test_ld2410_resync_and_rejects();
    test_window();
    test_scheduler_basic();
    test_scheduler_timeout_and_reentry();
    test_scheduler_encode_end_to_end();
    test_radar_config_commands();

    printf("%d checks, %d failures\n", g_checks, g_failures);
    if (g_failures == 0) {
        printf("ALL TESTS PASSED\n");
        return 0;
    }
    return 1;
}
