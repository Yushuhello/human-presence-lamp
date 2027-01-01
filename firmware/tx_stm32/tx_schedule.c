#include "tx_schedule.h"

#include <string.h>

static uint8_t clamp_energy(uint8_t v)
{
    return v > 100u ? 100u : v;
}

void tx_scheduler_init(tx_scheduler_t *s)
{
    memset(s, 0, sizeof(*s));
}

int tx_window_is_open(uint8_t hour, uint8_t minute)
{
    if (hour > 23u || minute > 59u) {
        return 0;
    }
#if defined(TX_WINDOW_FULL_DAY) && TX_WINDOW_FULL_DAY
    return 1; /* 24 h 测试窗口 */
#else
    uint16_t now = (uint16_t)((uint16_t)hour * 60u + minute);
    uint16_t start = (uint16_t)((uint16_t)TX_WINDOW_START_HOUR * 60u + TX_WINDOW_START_MINUTE);
    uint16_t end = (uint16_t)((uint16_t)TX_WINDOW_END_HOUR * 60u + TX_WINDOW_END_MINUTE);
    if (start == end) {
        return 0;
    }
    if (start < end) {
        return now >= start && now < end;
    }
    return now >= start || now < end; /* 跨午夜窗口 */
#endif
}

void tx_scheduler_on_radar_frame(tx_scheduler_t *s, const ld2410_frame_t *frame,
                                 uint32_t now_ms)
{
    s->latest.state = frame->state <= 3u ? frame->state : TX_STATE_NONE;
    /* 应用层 Distance = LD2410C 探测距离（detection_distance_cm）。 */
    s->latest.distance_cm = frame->detection_distance_cm;
    s->latest.moving_energy = clamp_energy(frame->moving_energy);
    s->latest.static_energy = clamp_energy(frame->static_energy);
    s->latest.flags = 0u;
    s->latest.seq = 0u;
    s->last_valid_ms = now_ms;
    s->have_valid = 1u;
}

int tx_scheduler_tick(tx_scheduler_t *s, uint32_t now_ms, int in_window,
                      tx_report_t *out)
{
    if (!in_window) {
        s->prev_in_window = 0u;
        return 0;
    }

    int entered_window = (s->prev_in_window == 0u);
    if (entered_window) {
        s->prev_in_window = 1u;
        s->have_sent = 0u;
        /* 窗口刚打开时给雷达启动留出 8s 宽限：重置超时起点并丢弃上一窗口的旧数据，
         * 避免把昨天的状态当成本窗口数据发出。 */
        s->have_valid = 0u;
        s->last_valid_ms = now_ms;
    }

    int fault = ((uint32_t)(now_ms - s->last_valid_ms) > TX_SENSOR_TIMEOUT_MS) ? 1 : 0;

    tx_report_t rep;
    if (fault || !s->have_valid) {
        rep.seq = 0u;
        rep.state = TX_STATE_NONE;
        rep.distance_cm = 0u;
        rep.moving_energy = 0u;
        rep.static_energy = 0u;
    } else {
        rep = s->latest;
    }
    rep.flags = (uint8_t)(FLAG_IN_WINDOW | (fault ? FLAG_SENSOR_FAULT : 0u));

    int fault_flag = (rep.flags & FLAG_SENSOR_FAULT) ? 1 : 0;
    int state_changed = (s->have_sent == 0u) || (rep.state != s->last_sent_state) ||
                        (fault_flag != (int)s->last_sent_fault);
    int periodic_due = (s->have_sent == 0u) ||
                       ((uint32_t)(now_ms - s->last_tx_ms) >= TX_PERIOD_MS);

    if (!entered_window && !state_changed && !periodic_due) {
        return 0;
    }

    rep.seq = s->seq;
    if (out != NULL) {
        *out = rep;
    }
    s->seq++;
    s->last_tx_ms = now_ms;
    s->last_sent_state = rep.state;
    s->last_sent_fault = (uint8_t)fault_flag;
    s->have_sent = 1u;
    return 1;
}
