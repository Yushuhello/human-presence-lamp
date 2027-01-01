/*
 * rx_protocol.h — 11 字节应用层帧解析 + LED 状态机（纯逻辑，主机可测）
 *
 * 协议对照 docs/04-通信协议设计.md 与 tools/protocol.py：
 *   帧: A5 5A | Type(0x01) | Seq | State | DistL DistH | MovE | StaE | Flags | CRC8
 *   CRC8: poly 0x07, init 0x00, MSB first, 覆盖偏移 2..9（8 字节）
 *   State: 0 无人 / 1 运动 / 2 静止 / 3 运动+静止（>3 视为非法，与 protocol.py 一致）
 *
 * 本头文件只依赖 <stdint.h>/<stdbool.h>/<string.h>，不依赖 Arduino，
 * 供 rx_receiver.ino 与主机端仿真/测试共用。
 */
#ifndef RX_PROTOCOL_H
#define RX_PROTOCOL_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#define RX_WIRE_LEN 11u
#define RX_WIRE_TYPE_REPORT 0x01u

/* LED 行为参数（docs/04-通信协议设计.md §3） */
#define RX_HOLD_MS 1000u /* 有人后保持 1 s（2027-01-01 由 5000 ms 缩短） */
#define RX_LINK_TIMEOUT_MS 2000u
/* 失联闪烁 2 Hz：一个周期 500 ms = 亮 250 ms + 灭 250 ms（每秒 2 次亮灭） */
#define RX_BLINK_PERIOD_MS 500u
#define RX_BLINK_ON_MS 250u

/* 滑动窗口缓冲：每次喂 1 字节，处理完后最多保留 10 字节（未到齐的候选帧） */
#define RX_STREAM_CAP 16u

typedef struct {
  uint8_t seq;
  uint8_t state; /* 0 无人 / 1 运动 / 2 静止 / 3 运动+静止 */
  uint16_t distance_cm;
  uint8_t moving_energy;
  uint8_t static_energy;
  uint8_t flags; /* bit0 工作窗口；bit1 雷达数据异常/超时 */
} RxReport;

typedef enum {
  RX_PARSE_OK = 0,
  RX_PARSE_BAD_HEADER,
  RX_PARSE_BAD_CRC,
  RX_PARSE_BAD_TYPE,
  RX_PARSE_BAD_STATE,
} RxParseResult;

/* CRC-8: poly 0x07, init 0x00, MSB first, 无反射/无异或输出 */
static inline uint8_t rx_crc8(const uint8_t *data, size_t len) {
  uint8_t crc = 0x00u;
  for (size_t i = 0; i < len; i++) {
    crc ^= data[i];
    for (int b = 0; b < 8; b++) {
      crc = (crc & 0x80u) ? (uint8_t)((crc << 1) ^ 0x07u) : (uint8_t)(crc << 1);
    }
  }
  return crc;
}

/* 校验并解包一帧 11 字节候选帧（顺序与 protocol.py unpack_report 一致） */
static inline RxParseResult rx_parse_frame(const uint8_t *frame, RxReport *out) {
  if (frame[0] != 0xA5u || frame[1] != 0x5Au) {
    return RX_PARSE_BAD_HEADER;
  }
  if (rx_crc8(frame + 2, 8u) != frame[10]) {
    return RX_PARSE_BAD_CRC;
  }
  if (frame[2] != RX_WIRE_TYPE_REPORT) {
    return RX_PARSE_BAD_TYPE;
  }
  if (frame[4] > 3u) {
    return RX_PARSE_BAD_STATE;
  }
  if (out) {
    out->seq = frame[3];
    out->state = frame[4];
    out->distance_cm = (uint16_t)frame[5] | (uint16_t)((uint16_t)frame[6] << 8);
    out->moving_energy = frame[7];
    out->static_energy = frame[8];
    out->flags = frame[9];
  }
  return RX_PARSE_OK;
}

/* ---------------------- 字节流解析（A5 5A 滑动窗口） ---------------------- */

typedef struct {
  uint8_t buf[RX_STREAM_CAP];
  uint8_t len;
  uint32_t valid_frames;
  uint32_t bad_crc;
  uint32_t bad_type;
  uint32_t bad_state;
  uint32_t junk_bytes;
} RxStream;

static inline void rx_stream_init(RxStream *s) {
  memset(s, 0, sizeof(*s));
}

/* 断线重连时只丢半帧缓冲，保留累计统计 */
static inline void rx_stream_reset_buffer(RxStream *s) {
  s->len = 0;
}

static inline void rx_stream_drop(RxStream *s, uint8_t n) {
  if (n >= s->len) {
    s->len = 0;
    return;
  }
  memmove(s->buf, s->buf + n, (size_t)(s->len - n));
  s->len = (uint8_t)(s->len - n);
}

/*
 * 向解析器喂 1 字节；若因此凑齐一帧合法帧，写入 *out 并返回 true。
 * 帧头同步、长度 11 固定、CRC/Type/State 校验；候选帧任一校验失败则后移 1 字节
 * 继续在滑动窗口内找下一个 A5 5A，不会因假帧头/坏帧丢失后续真帧。
 */
static inline bool rx_stream_feed(RxStream *s, uint8_t byte, RxReport *out) {
  if (s->len >= RX_STREAM_CAP) { /* 防御：正常逐字节喂入不会走到这里 */
    rx_stream_drop(s, 1u);
    s->junk_bytes++;
  }
  s->buf[s->len++] = byte;

  for (;;) {
    if (s->len < 2u) {
      if (s->len == 1u && s->buf[0] != 0xA5u) {
        s->len = 0;
        s->junk_bytes++;
      }
      return false;
    }

    /* 找帧头 A5 5A */
    int idx = -1;
    for (uint8_t i = 0; (uint8_t)(i + 1u) < s->len; i++) {
      if (s->buf[i] == 0xA5u && s->buf[i + 1u] == 0x5Au) {
        idx = (int)i;
        break;
      }
    }
    if (idx < 0) {
      /* 无完整帧头：只保留末尾可能是帧头前缀的 A5 */
      uint8_t keep = (s->buf[s->len - 1u] == 0xA5u) ? 1u : 0u;
      s->junk_bytes += (uint32_t)(s->len - keep);
      if (keep) {
        s->buf[0] = 0xA5u;
      }
      s->len = keep;
      return false;
    }
    if (idx > 0) {
      s->junk_bytes += (uint32_t)idx;
      rx_stream_drop(s, (uint8_t)idx);
    }
    if (s->len < RX_WIRE_LEN) {
      return false; /* 半帧，等待后续字节 */
    }

    RxParseResult r = rx_parse_frame(s->buf, out);
    if (r == RX_PARSE_OK) {
      s->valid_frames++;
      rx_stream_drop(s, RX_WIRE_LEN);
      return true;
    }
    if (r == RX_PARSE_BAD_CRC) {
      s->bad_crc++;
    } else if (r == RX_PARSE_BAD_TYPE) {
      s->bad_type++;
    } else if (r == RX_PARSE_BAD_STATE) {
      s->bad_state++;
    } else {
      s->junk_bytes++;
    }
    /* 候选帧非法：滑动 1 字节重新同步 */
    rx_stream_drop(s, 1u);
  }
}

/* --------------------------- LED 状态机 --------------------------- */

typedef struct {
  uint32_t last_valid_ms; /* 最近一次合法帧时间；上电初值 0 → 2 s 内无帧即失联闪烁 */
  uint32_t hold_until_ms; /* 保持截止时刻（仅 State!=0 时刷新） */
  bool led_on;
  bool link_lost;
  bool holding;  /* 是否存在有效的 5s 保持窗口（避免 hold_until_ms=0 在 millis 运行约 24.8 天后被误判为未到期） */
} RxLedState;

static inline void rx_led_init(RxLedState *st) {
  st->last_valid_ms = 0;
  st->hold_until_ms = 0;
  st->led_on = false;
  st->link_lost = false;
  st->holding = false;
}

/* 无符号环绕安全的“now 是否到达/超过 deadline”（间隔须 < 2^31 ms） */
static inline bool rx_time_reached(uint32_t now_ms, uint32_t deadline_ms) {
  return (uint32_t)(now_ms - deadline_ms) < 0x80000000u;
}

/*
 * 按当前时刻刷新 LED：
 *   - 距最近合法帧 >= 2000 ms：失联，LED 2 Hz 闪烁（亮 250 / 灭 250 ms）；
 *   - 否则链路正常：保持计时未到 → 亮，否则灭。
 */
static inline void rx_led_update(RxLedState *st, uint32_t now_ms) {
  if (st->holding && rx_time_reached(now_ms, st->hold_until_ms)) {
    st->holding = false;
  }
  if (rx_time_reached(now_ms, st->last_valid_ms + RX_LINK_TIMEOUT_MS)) {
    st->link_lost = true;
    st->led_on = (now_ms % RX_BLINK_PERIOD_MS) < RX_BLINK_ON_MS;
    return;
  }
  st->link_lost = false;
  st->led_on = st->holding;
}

/* 收到一帧合法帧：刷新 last_valid；State!=0 立即点亮并刷新 5 s 保持计时 */
static inline void rx_led_on_frame(RxLedState *st, const RxReport *r, uint32_t now_ms) {
  st->last_valid_ms = now_ms;
  if (r->state != 0u) {
    st->hold_until_ms = now_ms + RX_HOLD_MS;
    st->holding = true;
    st->led_on = true;
    st->link_lost = false;
    return;
  }
  rx_led_update(st, now_ms);
}

#endif /* RX_PROTOCOL_H */
