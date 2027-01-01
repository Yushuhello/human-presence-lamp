#!/usr/bin/env bash
# 用 ST-Link (SWD) 烧录 tx_stm32.bin 到 STM32F103C8T6（0x08000000）
# 用法: sh flash_stlink.sh [probe|flash]
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STLINK_BIN="${STLINK_BIN:-C:/Users/123/.cache/stlink/stlink-1.9.0-x86_64-w64-mingw32/bin}"
ST_FLASH="$STLINK_BIN/st-flash.exe"
ST_INFO="$STLINK_BIN/st-info.exe"
ACTION="${1:-flash}"

if [ ! -x "$ST_FLASH" ] && [ ! -f "$ST_FLASH" ]; then
  echo "missing $ST_FLASH (set STLINK_BIN)" >&2
  exit 1
fi

echo "== probe =="
"$ST_INFO" --probe 2>&1 | grep -E "version:|serial:|flash:|sram:|chipid:|INFO common_legacy" | tail -8

if [ "$ACTION" = "probe" ]; then
  exit 0
fi

BIN="$ROOT/build/tx_stm32.bin"
if [ ! -f "$BIN" ]; then
  echo "missing $BIN, run build.sh first" >&2
  exit 1
fi

echo "== flash $BIN =="
# st-flash 写完会自行回读校验，成功时输出 "Flash written and verified! jolly good!"
"$ST_FLASH" --reset write "$BIN" 0x08000000 > "$ROOT/build/flash.log" 2>&1
STATUS=$?
grep -a -vE "^.* DEBUG " "$ROOT/build/flash.log" | tail -12 || true
if [ $STATUS -ne 0 ] || ! grep -aq "Flash written and verified" "$ROOT/build/flash.log"; then
  echo "FLASH FAILED (status=$STATUS, see build/flash.log)" >&2
  exit 1
fi
echo "verify OK (st-flash write + internal verification passed)"
