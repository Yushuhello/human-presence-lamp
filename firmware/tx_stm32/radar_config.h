/* LD2410C 配置命令构造与 ACK 识别（纯 C，主机可测）。
 *
 * 协议依据：HLK-LD2410C Serial communication protocol V1.07（已归档至 docs/manuals/）。
 * 命令帧：FD FC FB FA | len(2B LE = 2 + 参数长度) | cmd(2B LE) | 参数 | 04 03 02 01
 * 参数：
 *   0x00FF 进入配置模式，参数 01 00
 *   0x00FE 退出配置模式，无参数
 *   0x0060 最大距离门(运动/静止) + 无人持续时间(s)
 *   0x0064 距离门首 + 运动灵敏度 + 静止灵敏度
 *   0x00A3 重启模块（配置生效并恢复上报）
 * 灵敏度：目标能量(0~100) > 灵敏度值 才判为目标，数值越小越灵敏，100=不识别。
 * 无人持续时间：雷达从有人到无人的延迟（秒），配置掉电不丢失。
 */
#ifndef RADAR_CONFIG_H
#define RADAR_CONFIG_H

#include <stddef.h>
#include <stdint.h>

#define RADAR_CMD_ENTER_CONFIG 0x00FFu
#define RADAR_CMD_EXIT_CONFIG 0x00FEu
#define RADAR_CMD_SET_MAX_DIST_DURATION 0x0060u
#define RADAR_CMD_QUERY_PARAMS 0x0061u
#define RADAR_CMD_SET_GATE_SENS 0x0064u
#define RADAR_CMD_RESTART 0x00A3u

#define RADAR_GATE_COUNT 9u
/* 最长帧：0x0060 / 0x0064 参数 18B -> 4+2+2+18+4 = 30B */
#define RADAR_CMD_FRAME_MAX 32u

/* 本项目折中参数（2027-01-01）：无人持续时间 1s；最大距离门保持 8（6 m）。 */
#ifndef RADAR_MAX_MOVE_GATE
#define RADAR_MAX_MOVE_GATE 8u
#endif
#ifndef RADAR_MAX_STILL_GATE
#define RADAR_MAX_STILL_GATE 8u
#endif
#ifndef RADAR_NO_ONE_DURATION_SEC
#define RADAR_NO_ONE_DURATION_SEC 1u
#endif

/* 各距离门灵敏度（数值越小越灵敏；出厂运动 50..15、静止 40..20）。
 * 在出厂基础上约降低 25~40%，兼顾近场防误触发与远场灵敏度增强；可按现场调整。 */
extern const uint8_t radar_motion_sens[RADAR_GATE_COUNT];
extern const uint8_t radar_static_sens[RADAR_GATE_COUNT];

/* 构造命令帧；cap 不足或参数非法时返回 0。 */
size_t radar_cmd_build(uint8_t *out, size_t cap, uint16_t cmd,
                       const uint8_t *value, uint16_t value_len);
size_t radar_cmd_enter_config(uint8_t *out, size_t cap);
size_t radar_cmd_exit_config(uint8_t *out, size_t cap);
size_t radar_cmd_restart(uint8_t *out, size_t cap);
size_t radar_cmd_set_max_dist_duration(uint8_t *out, size_t cap,
                                       uint8_t max_move_gate, uint8_t max_still_gate,
                                       uint16_t no_one_sec);
size_t radar_cmd_set_gate_sens(uint8_t *out, size_t cap, uint8_t gate,
                               uint8_t moving_sens, uint8_t static_sens);

/* 在 buf 中查找对 cmd 的成功 ACK（FD FC FB FA ... 04 03 02 01，
 * 负载 >=4B 且 [0]=cmd 低字节、[1]=0x01、[2]=0x00、[3]=0x00）。找到返回 1。 */
int radar_ack_find(const uint8_t *buf, size_t len, uint16_t cmd);

#endif /* RADAR_CONFIG_H */
