#include "radar_config.h"

#include <string.h>

/* 2027-01-01 静置环境底噪标定结果（LD2410C V2.68，30 s 工程模式采集，阈值=底噪 max+8 clamp 5..95）
 * 日志: docs/logs/ld2410_calibrate_20270101.txt */
const uint8_t radar_motion_sens[RADAR_GATE_COUNT] = {
    29u, 21u, 18u, 17u, 13u, 14u, 12u, 13u, 16u
};
const uint8_t radar_static_sens[RADAR_GATE_COUNT] = {
    8u, 8u, 18u, 16u, 13u, 11u, 14u, 12u, 11u
};

static const uint8_t RADAR_CMD_HEADER[4] = {0xFDu, 0xFCu, 0xFBu, 0xFAu};
static const uint8_t RADAR_CMD_FOOTER[4] = {0x04u, 0x03u, 0x02u, 0x01u};

static uint16_t get_le16(const uint8_t *p)
{
    return (uint16_t)((uint16_t)p[0] | ((uint16_t)p[1] << 8));
}

size_t radar_cmd_build(uint8_t *out, size_t cap, uint16_t cmd,
                       const uint8_t *value, uint16_t value_len)
{
    if (out == NULL) {
        return 0;
    }
    if (value_len > 0u && value == NULL) {
        return 0;
    }
    const size_t total = 12u + (size_t)value_len;
    if (cap < total) {
        return 0;
    }
    const uint16_t payload_len = (uint16_t)(2u + value_len);
    out[0] = RADAR_CMD_HEADER[0];
    out[1] = RADAR_CMD_HEADER[1];
    out[2] = RADAR_CMD_HEADER[2];
    out[3] = RADAR_CMD_HEADER[3];
    out[4] = (uint8_t)(payload_len & 0xFFu);
    out[5] = (uint8_t)((payload_len >> 8) & 0xFFu);
    out[6] = (uint8_t)(cmd & 0xFFu);
    out[7] = (uint8_t)((cmd >> 8) & 0xFFu);
    if (value_len > 0u) {
        memcpy(&out[8], value, value_len);
    }
    memcpy(&out[8u + value_len], RADAR_CMD_FOOTER, 4u);
    return total;
}

size_t radar_cmd_enter_config(uint8_t *out, size_t cap)
{
    const uint8_t value[2] = {0x01u, 0x00u};
    return radar_cmd_build(out, cap, RADAR_CMD_ENTER_CONFIG, value, 2u);
}

size_t radar_cmd_exit_config(uint8_t *out, size_t cap)
{
    return radar_cmd_build(out, cap, RADAR_CMD_EXIT_CONFIG, NULL, 0u);
}

size_t radar_cmd_restart(uint8_t *out, size_t cap)
{
    return radar_cmd_build(out, cap, RADAR_CMD_RESTART, NULL, 0u);
}

size_t radar_cmd_set_max_dist_duration(uint8_t *out, size_t cap,
                                       uint8_t max_move_gate, uint8_t max_still_gate,
                                       uint16_t no_one_sec)
{
    uint8_t v[18];
    v[0] = 0x00u; v[1] = 0x00u;            /* 参数字：最大运动距离门 0x0000 */
    v[2] = max_move_gate;
    v[3] = 0x00u;
    v[4] = 0x00u;
    v[5] = 0x00u;
    v[6] = 0x01u; v[7] = 0x00u;            /* 参数字：最大静止距离门 0x0001 */
    v[8] = max_still_gate;
    v[9] = 0x00u;
    v[10] = 0x00u;
    v[11] = 0x00u;
    v[12] = 0x02u; v[13] = 0x00u;          /* 参数字：无人持续时间 0x0002 */
    v[14] = (uint8_t)(no_one_sec & 0xFFu);
    v[15] = (uint8_t)((no_one_sec >> 8) & 0xFFu);
    v[16] = 0x00u;
    v[17] = 0x00u;
    return radar_cmd_build(out, cap, RADAR_CMD_SET_MAX_DIST_DURATION, v, sizeof v);
}

size_t radar_cmd_set_gate_sens(uint8_t *out, size_t cap, uint8_t gate,
                               uint8_t moving_sens, uint8_t static_sens)
{
    uint8_t v[18];
    v[0] = 0x00u; v[1] = 0x00u;            /* 参数字：距离门 0x0000 */
    v[2] = gate;
    v[3] = 0x00u;
    v[4] = 0x00u;
    v[5] = 0x00u;
    v[6] = 0x01u; v[7] = 0x00u;            /* 参数字：运动灵敏度 0x0001 */
    v[8] = moving_sens;
    v[9] = 0x00u;
    v[10] = 0x00u;
    v[11] = 0x00u;
    v[12] = 0x02u; v[13] = 0x00u;          /* 参数字：静止灵敏度 0x0002 */
    v[14] = static_sens;
    v[15] = 0x00u;
    v[16] = 0x00u;
    v[17] = 0x00u;
    return radar_cmd_build(out, cap, RADAR_CMD_SET_GATE_SENS, v, sizeof v);
}

int radar_ack_find(const uint8_t *buf, size_t len, uint16_t cmd)
{
    if (buf == NULL || len < 12u) {
        return 0;
    }
    for (size_t i = 0; i + 10u <= len; i++) {
        if (buf[i] != RADAR_CMD_HEADER[0] || buf[i + 1u] != RADAR_CMD_HEADER[1] ||
            buf[i + 2u] != RADAR_CMD_HEADER[2] || buf[i + 3u] != RADAR_CMD_HEADER[3]) {
            continue;
        }
        const uint16_t payload_len = get_le16(&buf[i + 4u]);
        const size_t total = 6u + (size_t)payload_len + 4u;
        if (payload_len < 4u || total > len - i) {
            continue;
        }
        const uint8_t *payload = &buf[i + 6u];
        const uint8_t *footer = &buf[i + 6u + payload_len];
        if (footer[0] != RADAR_CMD_FOOTER[0] || footer[1] != RADAR_CMD_FOOTER[1] ||
            footer[2] != RADAR_CMD_FOOTER[2] || footer[3] != RADAR_CMD_FOOTER[3]) {
            continue;
        }
        if (payload[0] == (uint8_t)(cmd & 0xFFu) && payload[1] == 0x01u &&
            payload[2] == 0x00u && payload[3] == 0x00u) {
            return 1;
        }
    }
    return 0;
}
