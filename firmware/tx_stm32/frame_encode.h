/* 无线应用层 11 字节帧组帧 / CRC8 / 解包（与 tools/protocol.py 完全一致）。
 *
 * 帧格式（小端多字节字段）：
 *   0 A5 | 1 5A | 2 01(Type) | 3 Seq | 4 State | 5-6 Distance(cm, LE) |
 *   7 MovingEnergy | 8 StaticEnergy | 9 Flags | 10 CRC8(offset 2..9)
 * CRC8：poly 0x07, init 0x00, MSB first, 无反射, 无异或输出。
 * Flags: bit0 发射端处于工作窗口；bit1 雷达数据异常/超时；其余保留 0。
 */
#ifndef FRAME_ENCODE_H
#define FRAME_ENCODE_H

#include <stddef.h>
#include <stdint.h>

#define WIRE_LEN 11u
#define WIRE_HEADER0 0xA5u
#define WIRE_HEADER1 0x5Au
#define WIRE_TYPE_REPORT 0x01u

#define FLAG_IN_WINDOW 0x01u
#define FLAG_SENSOR_FAULT 0x02u

#define TX_STATE_NONE 0u
#define TX_STATE_MOVING 1u
#define TX_STATE_STATIC 2u
#define TX_STATE_BOTH 3u

typedef struct {
    uint8_t seq;
    uint8_t state;          /* 0..3 */
    uint16_t distance_cm;   /* 探测距离 cm，小端 */
    uint8_t moving_energy;  /* 0..100 */
    uint8_t static_energy;  /* 0..100 */
    uint8_t flags;
} tx_report_t;

/* CRC-8: poly=0x07, init=0x00, MSB first. */
uint8_t protocol_crc8(const uint8_t *data, size_t len);

/* 组 11 字节帧。state 钳位到 0..3，能量钳位到 0..100（越界不报错，保证固件健壮）。 */
void frame_encode(const tx_report_t *report, uint8_t out[WIRE_LEN]);

/* 解包校验一帧（供主机测试/对照用）。合法返回 1，非法返回 0。 */
int frame_decode(const uint8_t frame[WIRE_LEN], tx_report_t *out);

#endif /* FRAME_ENCODE_H */
