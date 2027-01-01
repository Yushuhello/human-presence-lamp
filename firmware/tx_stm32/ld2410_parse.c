#include "ld2410_parse.h"

#include <string.h>

static const uint8_t LD_HEADER[4] = {0xF4u, 0xF3u, 0xF2u, 0xF1u};
static const uint8_t LD_TAIL[4] = {0xF8u, 0xF7u, 0xF6u, 0xF5u};

void ld2410_parser_init(ld2410_parser_t *p)
{
    memset(p, 0, sizeof(*p));
}

/* 返回 buf[0..len) 中帧头的起始下标；未找到返回 -1。 */
static int find_header(const uint8_t *buf, size_t len)
{
    if (len < sizeof(LD_HEADER)) {
        return -1;
    }
    for (size_t i = 0; i + sizeof(LD_HEADER) <= len; i++) {
        if (buf[i] == LD_HEADER[0] && buf[i + 1] == LD_HEADER[1] &&
            buf[i + 2] == LD_HEADER[2] && buf[i + 3] == LD_HEADER[3]) {
            return (int)i;
        }
    }
    return -1;
}

/* 末尾可能是帧头前缀的最长后缀长度（0~3）。 */
static size_t partial_header_suffix(const uint8_t *buf, size_t len)
{
    size_t max_k = len < (sizeof(LD_HEADER) - 1u) ? len : (sizeof(LD_HEADER) - 1u);
    for (size_t k = max_k; k >= 1u; k--) {
        int match = 1;
        for (size_t j = 0; j < k; j++) {
            if (buf[len - k + j] != LD_HEADER[j]) {
                match = 0;
                break;
            }
        }
        if (match) {
            return k;
        }
    }
    return 0;
}

static void drop_bytes(ld2410_parser_t *p, size_t n)
{
    if (n >= p->len) {
        p->len = 0;
        return;
    }
    memmove(p->buf, p->buf + n, p->len - n);
    p->len -= n;
}

int ld2410_parser_push_byte(ld2410_parser_t *p, uint8_t byte, ld2410_frame_t *out)
{
    if (p->len >= LD2410_PARSER_BUF_SIZE) {
        /* 理论上不会到达（最大帧 74B < 96B）；防御性丢最旧 1 字节。 */
        p->stats.junk_bytes++;
        drop_bytes(p, 1u);
    }
    p->buf[p->len++] = byte;

    for (;;) {
        int idx = find_header(p->buf, p->len);
        if (idx < 0) {
            size_t keep = partial_header_suffix(p->buf, p->len);
            if (p->len > keep) {
                p->stats.junk_bytes += (uint32_t)(p->len - keep);
                if (keep > 0u) {
                    memmove(p->buf, p->buf + (p->len - keep), keep);
                }
                p->len = keep;
            }
            return 0;
        }
        if (idx > 0) {
            p->stats.junk_bytes += (uint32_t)idx;
            drop_bytes(p, (size_t)idx);
        }
        if (p->len < 6u) {
            return 0; /* 长度字段未到齐 */
        }
        uint16_t plen = (uint16_t)((uint16_t)p->buf[4] | ((uint16_t)p->buf[5] << 8));
        if (plen > LD2410_MAX_DATA_LEN) {
            p->stats.bad_len++;
            p->stats.junk_bytes++;
            drop_bytes(p, 1u); /* 假帧头，后移 1 字节继续找 */
            continue;
        }
        size_t total = 4u + 2u + (size_t)plen + 4u;
        if (p->len < total) {
            return 0; /* 半帧，等后续字节 */
        }
        const uint8_t *payload = p->buf + 6u;
        const uint8_t *tail = payload + plen;
        if (tail[0] != LD_TAIL[0] || tail[1] != LD_TAIL[1] ||
            tail[2] != LD_TAIL[2] || tail[3] != LD_TAIL[3]) {
            p->stats.bad_tail++;
            p->stats.junk_bytes++;
            drop_bytes(p, 1u);
            continue;
        }

        int produced = 0;
        if (plen >= 13u && payload[0] == 0x02u) {
            if (payload[1] == 0xAAu && payload[11] == 0x55u &&
                payload[12] == 0x00u && payload[2] <= 3u) {
                if (out != NULL) {
                    out->state = payload[2];
                    out->moving_distance_cm =
                        (uint16_t)((uint16_t)payload[3] | ((uint16_t)payload[4] << 8));
                    out->moving_energy = payload[5];
                    out->static_distance_cm =
                        (uint16_t)((uint16_t)payload[6] | ((uint16_t)payload[7] << 8));
                    out->static_energy = payload[8];
                    out->detection_distance_cm =
                        (uint16_t)((uint16_t)payload[9] | ((uint16_t)payload[10] << 8));
                }
                p->stats.frames_valid++;
                produced = 1;
            } else {
                p->stats.payload_rejected++;
            }
        }
        drop_bytes(p, total);
        if (produced) {
            return 1;
        }
    }
}

size_t ld2410_parser_push(ld2410_parser_t *p, const uint8_t *data, size_t n,
                          ld2410_frame_t *out, size_t max_frames)
{
    size_t produced = 0;
    for (size_t i = 0; i < n; i++) {
        ld2410_frame_t frame;
        if (ld2410_parser_push_byte(p, data[i], &frame)) {
            if (produced < max_frames && out != NULL) {
                out[produced] = frame;
            }
            produced++;
        }
    }
    return produced;
}
