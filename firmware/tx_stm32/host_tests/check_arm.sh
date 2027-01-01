#!/usr/bin/env sh
# Cross-compile check with arm-none-eabi-gcc (Cortex-M3 syntax/object only).
# main.c is compiled against host_tests/hal_stub/stm32f1xx_hal.h (syntax/type check
# only, NOT a real HAL build). Objects go to a temp dir and are removed.
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
TX="$(dirname "$HERE")"
CC="${ARM_CC:-arm-none-eabi-gcc}"
OUT="$(mktemp -d "${TMPDIR:-/tmp}/tx_stm32_arm.XXXXXX")"
trap 'rm -rf "$OUT"' EXIT
FLAGS="-mcpu=cortex-m3 -mthumb -std=c99 -Wall -Wextra -Werror -Os -ffunction-sections -fdata-sections"
for src in ld2410_parse frame_encode tx_schedule; do
    "$CC" $FLAGS -I"$TX" -c "$TX/$src.c" -o "$OUT/$src.o"
done
"$CC" $FLAGS -I"$HERE/hal_stub" -I"$TX" -c "$TX/main.c" -o "$OUT/main.o"
echo "arm-none-eabi-gcc OK: ld2410_parse.o frame_encode.o tx_schedule.o main.o (main.c checked against hal_stub)"
