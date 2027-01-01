/* 发射端窗口调度：RTC 每日 19:00–22:00（默认；TX_WINDOW_FULL_DAY=1 时 24 h 测试窗口）
 * + 窗口内 10 Hz 周期上报 +
 * 状态变化立即补发 + State=0 心跳 + 雷达 8s 无有效数据故障标志。
 *
 * 纯 C、无硬件依赖、时间由调用方传入（ms），便于主机测试与主循环复用。
 */
#ifndef TX_SCHEDULE_H
#define TX_SCHEDULE_H

#include <stdint.h>

#include "frame_encode.h"
#include "ld2410_parse.h"

/* 测试期开关：TX_WINDOW_FULL_DAY=1 时窗口恒开（24 h，方便联调测试）；
 * 定稿恢复每天 19:00–22:00（3 h）时改为 0（或编译加 -DTX_WINDOW_FULL_DAY=0）。 */
#ifndef TX_WINDOW_FULL_DAY
#define TX_WINDOW_FULL_DAY 1
#endif

/* 默认工作窗口：每天 19:00–22:00（连续 3 小时）。参数集中在此便于修改。 */
#ifndef TX_WINDOW_START_HOUR
#define TX_WINDOW_START_HOUR 19u
#endif
#ifndef TX_WINDOW_START_MINUTE
#define TX_WINDOW_START_MINUTE 0u
#endif
#ifndef TX_WINDOW_END_HOUR
#define TX_WINDOW_END_HOUR 22u
#endif
#ifndef TX_WINDOW_END_MINUTE
#define TX_WINDOW_END_MINUTE 0u
#endif

#define TX_PERIOD_MS 100u           /* 10 Hz（匹配 LD2410C 约 10Hz 原生上报；原 5 Hz） */
#define TX_SENSOR_TIMEOUT_MS 8000u  /* 8 s 无有效 LD2410C 帧 -> SENSOR_FAULT */

typedef struct {
    tx_report_t latest;        /* 最近一次有效雷达数据（distance_cm=探测距离） */
    uint32_t last_valid_ms;    /* 最近一次有效帧时间；窗口开始时重置为宽限起点 */
    uint32_t last_tx_ms;
    uint8_t seq;
    uint8_t have_valid;
    uint8_t have_sent;
    uint8_t last_sent_state;
    uint8_t last_sent_fault;
    uint8_t prev_in_window;
} tx_scheduler_t;

void tx_scheduler_init(tx_scheduler_t *s);

/* hour 0..23, minute 0..59；支持跨午夜窗口（start > end 时）。 */
int tx_window_is_open(uint8_t hour, uint8_t minute);

/* 收到一帧合法 LD2410C 普通模式数据。 */
void tx_scheduler_on_radar_frame(tx_scheduler_t *s, const ld2410_frame_t *frame,
                                 uint32_t now_ms);

/* 主循环周期调用（建议 ≤1ms 一次或每收到字节后调用）。
 * in_window 为当前 RTC 窗口状态；需要发送时返回 1 并填写 *out（seq 已递增）。 */
int tx_scheduler_tick(tx_scheduler_t *s, uint32_t now_ms, int in_window,
                      tx_report_t *out);

#endif /* TX_SCHEDULE_H */
