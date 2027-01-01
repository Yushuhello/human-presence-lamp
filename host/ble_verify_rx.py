#!/usr/bin/env python3
"""ble_verify_rx.py — PC 端用 bleak 实测 ESP32-S3 接收端 BLE 外设（HumanLamp-RX / NUS）。

验证项（全部通过退出码 0，否则 1）：
  1. 扫描到广播名 HumanLamp-RX（或携带 Nordic UART Service UUID）的设备；
  2. 连接后 GATT 存在 NUS Service 6E400001-... 及 RX（Write/WriteNR）、TX（Notify）特征；
  3. 订阅 TX Notify，写 RX "PING\\n" 收到 "PONG"；
  4. 写 RX "STATUS\\n" 收到 "STATUS ..." 行；
  5. 等待至少 1 条 "FRAME ..." 通知（JDY-29 -> STM32 链路正常时 10 Hz 转发）。

可选 --serial COM6 同时用 pyserial 抓取串口日志（DTR/RTS 复位后读取），
--log 把全部输出写入日志文件。

用法:
  python host/ble_verify_rx.py --serial COM6 --log docs/logs/rx_receiver_ble_peripheral_20270101.txt
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

NUS_SVC = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
NUS_RX = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"
NUS_TX = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"
DEFAULT_NAME = "HumanLamp-RX"


class Logger:
    def __init__(self, path: str | None):
        self.path = Path(path) if path else None
        self.lines: list[str] = []
        self.lock = threading.Lock()

    def log(self, msg: str) -> None:
        with self.lock:
            self.lines.append(msg)
            print(msg, flush=True)

    def save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.lock:
            self.path.write_text("\n".join(self.lines) + "\n", encoding="utf-8")


class SerialCapture(threading.Thread):
    """后台线程读取 COM 口日志；打开时通过 DTR/RTS 复位 ESP32-S3。"""

    def __init__(self, port: str, baudrate: int, log: Logger):
        super().__init__(daemon=True)
        import serial  # 延迟导入：未用 --serial 时不依赖 pyserial

        self.ser = serial.Serial(port, baudrate, timeout=0.2)
        self.ser.dtr = False
        self.ser.rts = True
        time.sleep(0.15)
        self.ser.rts = False
        self.log = log
        self.stop_event = threading.Event()
        self.lines = 0
        self.frames = 0

    def run(self) -> None:
        try:
            while not self.stop_event.is_set():
                raw = self.ser.readline()
                if not raw:
                    continue
                line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                if not line:
                    continue
                self.lines += 1
                if line.startswith("FRAME "):
                    self.frames += 1
                self.log.log(f"[SERIAL] {line}")
        finally:
            try:
                self.ser.close()
            except Exception:
                pass

    def stop(self) -> None:
        self.stop_event.set()
        self.join(timeout=2.0)


async def wait_for_line(queue: asyncio.Queue, pred, timeout: float) -> str | None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        remaining = deadline - loop.time()
        if remaining <= 0:
            return None
        try:
            line = await asyncio.wait_for(queue.get(), remaining)
        except asyncio.TimeoutError:
            return None
        if pred(line):
            return line


async def verify(args, log: Logger) -> int:
    from bleak import BleakClient, BleakScanner

    checks: dict[str, bool] = {
        "scan": False,
        "nus_service": False,
        "rx_tx_chars": False,
        "ping_pong": False,
        "status": False,
        "frame": False,
    }

    # 1. 扫描
    log.log(f"[SCAN] discovering for {args.scan_timeout:.1f}s (name={args.name}, service={NUS_SVC}) ...")
    found = await BleakScanner.discover(timeout=args.scan_timeout, return_adv=True)
    log.log(f"[SCAN] discovered {len(found)} device(s)")
    match = None
    fallback = None
    for addr, (dev, adv) in found.items():
        name = adv.local_name or dev.name or ""
        uuids = [str(u).lower() for u in (adv.service_uuids or [])]
        if name.lower() == args.name.lower():
            match = (dev, adv)
            break
        if NUS_SVC in uuids and fallback is None:
            fallback = (dev, adv)
    if match is None:
        match = fallback
    if match is None:
        log.log("[SCAN] FAIL: HumanLamp-RX / NUS not found")
        for addr, (dev, adv) in found.items():
            log.log(f"[SCAN]   seen addr={addr} name={adv.local_name or dev.name or '(none)'} rssi={adv.rssi}")
        return 1
    target, target_adv = match
    checks["scan"] = True
    log.log(
        f"[SCAN] matched addr={target.address} name={target_adv.local_name or target.name} "
        f"rssi={target_adv.rssi} service_uuids={[str(u).lower() for u in (target_adv.service_uuids or [])]}"
    )

    client = BleakClient(target, timeout=args.connect_timeout)
    queue: asyncio.Queue[str] = asyncio.Queue()
    notify_buf = bytearray()

    def on_notify(_chr, data: bytearray) -> None:
        notify_buf.extend(data)
        while True:
            idx = notify_buf.find(b"\n")
            if idx < 0:
                break
            line = bytes(notify_buf[:idx]).decode("utf-8", errors="replace").rstrip("\r")
            del notify_buf[: idx + 1]
            log.log(f"[NOTIFY] {line}")
            queue.put_nowait(line)

    try:
        await client.connect()
        log.log(f"[CONNECT] connected={client.is_connected} address={target.address}")

        try:
            mtu = client.mtu_size
        except Exception as exc:  # 平台后端未暴露 MTU
            mtu = None
            log.log(f"[GATT] mtu_size unavailable: {exc}")
        log.log(f"[GATT] mtu={mtu}")

        services = list(client.services)
        for svc in services:
            log.log(f"[GATT] service {str(svc.uuid).lower()} handle=0x{svc.handle:04X}")
            for ch in svc.characteristics:
                props = ",".join(ch.properties)
                log.log(f"[GATT]   char {str(ch.uuid).lower()} handle=0x{ch.handle:04X} props=[{props}]")

        svc_uuids = [str(s.uuid).lower() for s in services]
        checks["nus_service"] = NUS_SVC in svc_uuids
        try:
            rx_chr = client.services.get_characteristic(NUS_RX)
            tx_chr = client.services.get_characteristic(NUS_TX)
        except Exception:
            rx_chr, tx_chr = None, None
        rx_props = set(rx_chr.properties) if rx_chr else set()
        tx_props = set(tx_chr.properties) if tx_chr else set()
        rx_ok = ("write" in rx_props) or ("write-without-response" in rx_props)
        tx_ok = "notify" in tx_props
        checks["rx_tx_chars"] = bool(checks["nus_service"] and rx_ok and tx_ok)
        log.log(
            f"[GATT] nus={checks['nus_service']} rx_write={rx_ok} tx_notify={tx_ok} "
            f"(rx_props={sorted(rx_props)}, tx_props={sorted(tx_props)})"
        )
        if not checks["rx_tx_chars"]:
            log.log("[FAIL] NUS characteristics missing/incorrect; aborting interaction")
            return 1

        await client.start_notify(NUS_TX, on_notify)
        log.log("[NOTIFY] subscribed TX")

        # 3. PING -> PONG
        await client.write_gatt_char(NUS_RX, b"PING\n", response=True)
        log.log("[WRITE] PING\\n")
        line = await wait_for_line(queue, lambda s: s == "PONG", args.step_timeout)
        checks["ping_pong"] = line is not None
        log.log(f"[CHECK] ping_pong={'PASS' if checks['ping_pong'] else 'FAIL'}")

        # 4. STATUS -> STATUS line
        await client.write_gatt_char(NUS_RX, b"STATUS\n", response=True)
        log.log("[WRITE] STATUS\\n")
        line = await wait_for_line(queue, lambda s: s.startswith("STATUS "), args.step_timeout)
        checks["status"] = line is not None
        log.log(f"[CHECK] status={'PASS' if checks['status'] else 'FAIL'} example={line!r}")

        # 5. FRAME notifications
        got_frames = 0
        example_frame = None
        loop = asyncio.get_running_loop()
        deadline = loop.time() + args.frame_timeout
        while got_frames < args.frames:
            remaining = deadline - loop.time()
            if remaining <= 0:
                break
            try:
                line = await asyncio.wait_for(queue.get(), remaining)
            except asyncio.TimeoutError:
                break
            if line.startswith("FRAME "):
                got_frames += 1
                if example_frame is None:
                    example_frame = line
        checks["frame"] = got_frames >= args.frames
        log.log(f"[CHECK] frame={'PASS' if checks['frame'] else 'FAIL'} got={got_frames} example={example_frame!r}")

        try:
            await client.stop_notify(NUS_TX)
        except Exception:
            pass
    except Exception as exc:
        log.log(f"[ERROR] {type(exc).__name__}: {exc}")
    finally:
        try:
            if client.is_connected:
                await client.disconnect()
                log.log("[DISCONNECT] done")
        except Exception as exc:
            log.log(f"[WARN] disconnect: {exc}")

    passed = all(checks.values())
    log.log("[SUMMARY] " + " ".join(f"{k}={'PASS' if v else 'FAIL'}" for k, v in checks.items()))
    return 0 if passed else 1


def main() -> int:
    # Windows 控制台默认 GBK：串口/通知里偶发的非 UTF-8 字节替换字符不能导致打印异常
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(errors="replace")
            except Exception:
                pass
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--name", default=DEFAULT_NAME, help="advertised device name to scan for")
    parser.add_argument("--scan-timeout", type=float, default=10.0)
    parser.add_argument("--connect-timeout", type=float, default=15.0)
    parser.add_argument("--step-timeout", type=float, default=8.0, help="timeout for PONG / STATUS reply")
    parser.add_argument("--frame-timeout", type=float, default=10.0, help="timeout waiting for FRAME notifications")
    parser.add_argument("--frames", type=int, default=1, help="number of FRAME notifications required")
    parser.add_argument("--serial", default=None, help="optional serial port to capture device log (e.g. COM6)")
    parser.add_argument("--serial-baud", type=int, default=115200)
    parser.add_argument("--log", default=None, help="optional log file path")
    args = parser.parse_args()

    log = Logger(args.log)
    log.log(f"=== ble_verify_rx {datetime.now().isoformat(timespec='seconds')} ===")

    serial_cap: SerialCapture | None = None
    if args.serial:
        try:
            serial_cap = SerialCapture(args.serial, args.serial_baud, log)
            serial_cap.start()
            log.log(f"[SERIAL] capturing {args.serial} @ {args.serial_baud} (reset via DTR/RTS)")
            time.sleep(0.3)  # 让复位后的设备开始启动
        except Exception as exc:
            log.log(f"[ERROR] open serial {args.serial} failed: {exc}")
            return 1

    rc = 1
    try:
        rc = asyncio.run(verify(args, log))
    finally:
        if serial_cap is not None:
            time.sleep(0.5)
            serial_cap.stop()
            log.log(f"[SERIAL] closed lines={serial_cap.lines} frames={serial_cap.frames}")
            # 复位后串口仍应先看到 Central 正常接收帧
            if not checks_serial_ok(serial_cap):
                log.log("[CHECK] serial_frames=FAIL (no FRAME on serial during capture)")
                if rc == 0:
                    rc = 1
            else:
                log.log("[CHECK] serial_frames=PASS")
        log.save()
    return rc


def checks_serial_ok(cap: SerialCapture) -> bool:
    return cap.frames >= 1


if __name__ == "__main__":
    sys.exit(main())
