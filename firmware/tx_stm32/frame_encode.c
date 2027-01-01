#include "frame_encode.h"

#include <string.h>

static uint8_t clamp_energy(uint8_t v)
{
    return v > 100u ? 100u : v;
}

uint8_t protocol_crc8(const uint8_t *data, size_t len)
{
    uint8_t crc = 0x00u;
    for (size_t i = 0; i < len; i++) {
        crc ^= data[i];
        for (int bit = 0; bit < 8; bit++) {
            if (crc & 0x80u) {
                crc = (uint8_t)((uint8_t)(crc << 1) ^ 0x07u);
            } else {
                crc = (uint8_t)(crc << 1);
            }
        }
    }
    return crc;
}

void frame_encode(const tx_report_t *report, uint8_t out[WIRE_LEN])
{
    uint8_t body[8];
    body[0] = WIRE_TYPE_REPORT;
    body[1] = report->seq;
    body[2] = (uint8_t)(report->state & 0x03u);
    body[3] = (uint8_t)(report->distance_cm & 0xFFu);
    body[4] = (uint8_t)((report->distance_cm >> 8) & 0xFFu);
    body[5] = clamp_energy(report->moving_energy);
    body[6] = clamp_energy(report->static_energy);
    body[7] = report->flags;

    out[0] = WIRE_HEADER0;
    out[1] = WIRE_HEADER1;
    memcpy(out + 2, body, sizeof(body));
    out[10] = protocol_crc8(body, sizeof(body));
}

int frame_decode(const uint8_t frame[WIRE_LEN], tx_report_t *out)
{
    if (frame[0] != WIRE_HEADER0 || frame[1] != WIRE_HEADER1) {
        return 0;
    }
    if (frame[10] != protocol_crc8(frame + 2, 8u)) {
        return 0;
    }
    if (frame[2] != WIRE_TYPE_REPORT) {
        return 0;
    }
    if (frame[4] > 3u) {
        return 0;
    }
    if (out != NULL) {
        out->seq = frame[3];
        out->state = frame[4];
        out->distance_cm = (uint16_t)((uint16_t)frame[5] | ((uint16_t)frame[6] << 8));
        out->moving_energy = frame[7];
        out->static_energy = frame[8];
        out->flags = frame[9];
    }
    return 1;
}
