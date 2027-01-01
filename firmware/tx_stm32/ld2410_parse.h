/* LD2410C 普通模式上报帧流式解析（与 tools/protocol.py 的 scan_ld2410c_frames 语义一致）。
 *
 * 帧格式：F4 F3 F2 F1 | len(2B, LE) | data(len) | F8 F7 F6 F5
 * 普通模式（data[0] == 0x02）13 字节负载：
 *   0 类型 0x02 | 1 0xAA | 2 目标状态 | 3-4 运动距离 | 5 运动能量 |
 *   6-7 静止距离 | 8 静止能量 | 9-10 探测距离 | 11 0x55 | 12 0x00
 * 工程模式（0x01）等其他类型帧按 len 整帧跳过，不产出数据、不计入垃圾字节。
 */
#ifndef LD2410_PARSE_H
#define LD2410_PARSE_H

#include <stddef.h>
#include <stdint.h>

#define LD2410_MAX_DATA_LEN 64u
/* 最大帧长 = 4 帧头 + 2 长度 + 64 数据 + 4 帧尾 = 74，留余量 */
#define LD2410_PARSER_BUF_SIZE 96u

typedef struct {
    uint8_t state;              /* 0 无人 / 1 运动 / 2 静止 / 3 运动+静止 */
    uint16_t moving_distance_cm;
    uint8_t moving_energy;      /* 0~100（原样透传，组帧时钳位） */
    uint16_t static_distance_cm;
    uint8_t static_energy;      /* 0~100（原样透传，组帧时钳位） */
    uint16_t detection_distance_cm;
} ld2410_frame_t;

typedef struct {
    uint32_t frames_valid;      /* 成功解析的普通模式帧数 */
    uint32_t payload_rejected;  /* 帧尾正确但负载校验失败被丢弃的帧数 */
    uint32_t bad_tail;          /* 帧尾非法的候选帧数 */
    uint32_t bad_len;           /* 长度超限（假帧头）次数 */
    uint32_t junk_bytes;        /* 被跳过的垃圾字节数 */
} ld2410_stats_t;

typedef struct {
    uint8_t buf[LD2410_PARSER_BUF_SIZE];
    size_t len;
    ld2410_stats_t stats;
} ld2410_parser_t;

void ld2410_parser_init(ld2410_parser_t *p);

/* 喂入 1 字节；产出合法普通模式帧时返回 1 并填写 *out（out 可为 NULL）。 */
int ld2410_parser_push_byte(ld2410_parser_t *p, uint8_t byte, ld2410_frame_t *out);

/* 喂入 n 字节的便捷接口；最多写入 max_frames 帧，返回实际产出的帧数
 * （超出 max_frames 的帧计入 stats.frames_valid 但会被丢弃）。 */
size_t ld2410_parser_push(ld2410_parser_t *p, const uint8_t *data, size_t n,
                          ld2410_frame_t *out, size_t max_frames);

#endif /* LD2410_PARSE_H */
