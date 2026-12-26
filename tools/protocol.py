#!/usr/bin/env python3
"""人体感应小灯协议参考实现（PC 端自测 / 固件对照用）。

包含三部分：
1. CRC8（poly 0x07, init 0x00, MSB first）
2. 无线应用层 11 字节帧：pack_report / unpack_report / parse_wire_frames
3. LD2410C 串口上报帧解析：parse_ld2410c_frames

直接运行本文件执行自测：
    python tools/protocol.py
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

# ----------------------------- 常量 ------------------------------

WIRE_HEADER = b"\xA5\x5A"
WIRE_LEN = 11
WIRE_TYPE_REPORT = 0x01

FLAG_IN_WINDOW = 0x01   # 发射端处于每日工作窗口
FLAG_SENSOR_FAULT = 0x02  # 雷达 8s 内无有效数据

STATE_NONE = 0
STATE_MOVING = 1
STATE_STATIC = 2
STATE_BOTH = 3

LD_HEADER = b"\xF4\xF3\xF2\xF1"
LD_TAIL = b"\xF8\xF7\xF6\xF5"
LD_TYPE_ENGINEERING = 0x01
LD_TYPE_NORMAL = 0x02
LD_MAX_DATA_LEN = 64  # 只关心基础目标上报(13B)/常见工程帧；超过视为假帧头


# ----------------------------- CRC8 ------------------------------


def crc8(data: bytes) -> int:
    """CRC-8：poly=0x07, init=0x00, MSB first, 无反射, 无异或输出。"""
    crc = 0x00
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ 0x07) & 0xFF if (crc & 0x80) else (crc << 1) & 0xFF
    return crc


# ------------------------- 无线应用层帧 --------------------------


@dataclass(frozen=True)
class Report:
    """一帧人体感应上报数据。"""

    seq: int
    state: int              # 0 无人 / 1 运动 / 2 静止 / 3 运动+静止
    distance_cm: int        # 探测距离 cm
    moving_energy: int      # 运动能量 0~100
    static_energy: int      # 静止能量 0~100
    flags: int = 0

    def is_presence(self) -> bool:
        return self.state != STATE_NONE


def pack_report(report: Report) -> bytes:
    """按应用层协议打包为 11 字节。"""
    if not 0 <= report.state <= 3:
        raise ValueError(f"state 非法: {report.state}")
    if not 0 <= report.seq <= 255:
        raise ValueError(f"seq 非法: {report.seq}")
    if not 0 <= report.distance_cm <= 0xFFFF:
        raise ValueError(f"distance_cm 非法: {report.distance_cm}")
    if not 0 <= report.moving_energy <= 100:
        raise ValueError(f"moving_energy 非法: {report.moving_energy}")
    if not 0 <= report.static_energy <= 100:
        raise ValueError(f"static_energy 非法: {report.static_energy}")
    if not 0 <= report.flags <= 255:
        raise ValueError(f"flags 非法: {report.flags}")

    body = struct.pack(
        "<BBBHBBB",
        WIRE_TYPE_REPORT,
        report.seq,
        report.state,
        report.distance_cm,
        report.moving_energy,
        report.static_energy,
        report.flags,
    )
    return WIRE_HEADER + body + bytes([crc8(body)])


def unpack_report(frame: bytes) -> Report:
    """解包一帧 11 字节无线帧；长度/帧头/类型/CRC 非法时抛 ValueError。"""
    if len(frame) != WIRE_LEN:
        raise ValueError(f"帧长度应为 {WIRE_LEN}，实际 {len(frame)}")
    if frame[:2] != WIRE_HEADER:
        raise ValueError("帧头不是 A5 5A")
    body = frame[2:10]
    if frame[10] != crc8(body):
        raise ValueError("CRC8 校验失败")
    wtype, seq, state, distance, mov_e, sta_e, flags = struct.unpack("<BBBHBBB", body)
    if wtype != WIRE_TYPE_REPORT:
        raise ValueError(f"未知帧类型: 0x{wtype:02X}")
    if state > 3:
        raise ValueError(f"state 非法: {state}")
    return Report(seq, state, distance, mov_e, sta_e, flags)


def _partial_suffix(buf: bytes, header: bytes) -> bytes:
    """返回 buf 末尾可能是 header 前缀的最长后缀。"""
    for k in range(min(len(buf), len(header) - 1), 0, -1):
        if buf[-k:] == header[:k]:
            return buf[-k:]
    return b""


def parse_wire_frames(buf: bytes) -> tuple[list[Report], bytes]:
    """从字节流中解析全部合法无线帧，返回 (帧列表, 剩余未完成字节)。"""
    reports: list[Report] = []
    pos = 0
    n = len(buf)
    while True:
        idx = buf.find(WIRE_HEADER, pos)
        if idx < 0:
            return reports, _partial_suffix(buf[pos:], WIRE_HEADER)
        if n - idx < WIRE_LEN:
            return reports, buf[idx:]  # 半帧，等后续字节
        candidate = buf[idx : idx + WIRE_LEN]
        try:
            reports.append(unpack_report(candidate))
        except ValueError:
            pos = idx + 1  # CRC 错或假帧头，后移 1 字节继续找
            continue
        pos = idx + WIRE_LEN



# ------------------------- LD2410C 解析 ---------------------------


def _parse_ld2410c_payload(payload: bytes) -> dict:
    """解析 LD2410C 帧内数据（不含帧头/长度/帧尾）。"""
    if len(payload) < 13:
        raise ValueError(f"LD2410C 负载过短: {len(payload)}")
    data_type = payload[0]
    if payload[1] != 0xAA or payload[11] != 0x55 or payload[12] != 0x00:
        raise ValueError("LD2410C 数据头/尾校验失败")
    state = payload[2]
    if state > 3:
        raise ValueError(f"LD2410C 目标状态非法: {state}")
    return {
        "data_type": data_type,
        "state": state,
        "moving_distance_cm": int.from_bytes(payload[3:5], "little"),
        "moving_energy": payload[5],
        "static_distance_cm": int.from_bytes(payload[6:8], "little"),
        "static_energy": payload[8],
        "detection_distance_cm": int.from_bytes(payload[9:11], "little"),
    }


def parse_ld2410c_frames(buf: bytes) -> tuple[list[dict], bytes]:
    """从字节流中解析 LD2410C 上报帧，返回 (帧列表, 剩余字节)。

    只解析基础目标信息（类型 0x02；工程模式 0x01 等其他类型忽略）。
    帧格式：F4 F3 F2 F1 | len(2, LE) | data(len) | F8 F7 F6 F5
    """
    frames: list[dict] = []
    pos = 0
    n = len(buf)
    while True:
        idx = buf.find(LD_HEADER, pos)
        if idx < 0:
            return frames, _partial_suffix(buf[pos:], LD_HEADER)
        if n - idx < 6:
            return frames, buf[idx:]  # 连长度字段都没到齐
        length = int.from_bytes(buf[idx + 4 : idx + 6], "little")
        if length > LD_MAX_DATA_LEN:
            pos = idx + 1  # 假帧头，避免大长度把后续真帧卡住
            continue
        total = 4 + 2 + length + 4
        if n - idx < total:
            return frames, buf[idx:]  # 半帧
        payload = buf[idx + 6 : idx + 6 + length]
        tail = buf[idx + 6 + length : idx + 6 + length + 4]
        if tail != LD_TAIL:
            pos = idx + 1
            continue
        if length >= 13 and payload[0] == LD_TYPE_NORMAL:
            try:
                frames.append(_parse_ld2410c_payload(payload))
            except ValueError:
                pass  # 非法负载直接丢弃，继续找下一帧
        pos = idx + total


# ------------------------------- 自测 -----------------------------


def _self_test() -> None:
    # 1) CRC8 基本性质
    assert crc8(b"") == 0
    assert crc8(b"123456789") == 0xF4  # CRC-8/SMBUS 标准校验值

    # 2) 无线帧打包/解包往返
    r = Report(seq=7, state=STATE_BOTH, distance_cm=185, moving_energy=64, static_energy=59, flags=FLAG_IN_WINDOW)
    frame = pack_report(r)
    assert len(frame) == WIRE_LEN
    assert frame[:2] == b"\xA5\x5A"
    assert unpack_report(frame) == r
    assert frame[:10] == bytes.fromhex("A55A010703B900403B01")
    assert frame[10] == crc8(frame[2:10])

    # 3) 坏帧拒绝：CRC 错 / 长度错 / 帧头错
    bad = bytearray(frame)
    bad[10] ^= 0xFF
    for f in (bytes(bad), frame[:-1], b"\x00\x00" + frame[2:]):
        try:
            unpack_report(f)
        except ValueError:
            pass
        else:
            raise AssertionError("坏帧未被拒绝")

    # 4) 流解析：垃圾字节 + 两帧 + 半帧
    stream = b"\x00\x11" + frame + b"\x99" + pack_report(Report(8, STATE_NONE, 0, 0, 0)) + frame[:5]
    reports, rest = parse_wire_frames(stream)
    assert [x.seq for x in reports] == [7, 8]
    assert rest == frame[:5]
    # 补全半帧后可继续解析
    reports2, rest2 = parse_wire_frames(rest + frame[5:])
    assert [x.seq for x in reports2] == [7] and rest2 == b""

    # 5) LD2410C 手册示例帧
    ld_example = bytes.fromhex(
        "F4F3F2F10D0002AA0251000000003B00005500F8F7F6F5"
    )
    frames, rest = parse_ld2410c_frames(ld_example)
    assert len(frames) == 1 and rest == b""
    f = frames[0]
    assert f["data_type"] == 0x02
    assert f["state"] == STATE_STATIC
    assert f["moving_distance_cm"] == 81
    assert f["moving_energy"] == 0
    assert f["static_distance_cm"] == 0
    assert f["static_energy"] == 59
    assert f["detection_distance_cm"] == 0

    # 6) LD2410C 实测风格帧：
    #    F4F3F2F1 0D00 02AA 03 4900 64 3F00 64 2000 5500 F8F7F6F5
    #    state=3, moveDist=73, moveE=100, staticDist=63, staticE=100, detect=32
    real = bytes.fromhex("F4F3F2F10D0002AA034900643F006420005500F8F7F6F5")
    frames, rest = parse_ld2410c_frames(real + real[:7])
    assert len(frames) == 1
    f = frames[0]
    assert (f["state"], f["moving_distance_cm"], f["moving_energy"]) == (3, 73, 100)
    assert (f["static_distance_cm"], f["static_energy"], f["detection_distance_cm"]) == (63, 100, 32)
    assert rest == real[:7]

    # 7) 假帧头（超大长度）不得卡住后续真帧；能量必须限制在 0..100
    fake_hdr = LD_HEADER + (999).to_bytes(2, "little") + b"\x00" * 10
    frames, rest = parse_ld2410c_frames(fake_hdr + ld_example)
    assert len(frames) == 1 and frames[0]["state"] == STATE_STATIC and rest == b""
    for field in ("moving_energy", "static_energy"):
        try:
            pack_report(Report(1, STATE_MOVING, 10, 101, 0))
        except ValueError:
            pass
        else:
            raise AssertionError("energy > 100 未被拒绝")
        break

    # 8) 工程模式 0x01 应被忽略（不能按 0x02 布局误解析）
    eng = bytearray(ld_example)
    eng[6] = LD_TYPE_ENGINEERING
    frames, rest = parse_ld2410c_frames(bytes(eng))
    assert frames == [] and rest == b""

    print("all self-tests passed")
    print("wire frame demo:", frame.hex(" ").upper())
    print("  ->", upload_demo(r))


def upload_demo(r: Report) -> str:
    return (
        f"seq={r.seq} state={r.state} dist={r.distance_cm}cm "
        f"movE={r.moving_energy} staE={r.static_energy} flags=0x{r.flags:02X}"
    )


if __name__ == "__main__":
    _self_test()
