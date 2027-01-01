#!/usr/bin/env bash
# 完整 STM32F103C8T6 固件构建：arm-none-eabi-gcc + STM32CubeF1 HAL/CMSIS
# 用法: sh build.sh          （Git Bash / MSYS2 / WSL 均可）
#       sh build.sh clean
# 依赖环境变量 CUBE_F1 指向 STM32CubeF1 仓库根（默认本机缓存路径）。
#
# 注意：Windows 版 arm-none-eabi-gcc 无法处理含中文的路径参数（会乱码报
# "can't create .../main.o: No such file or directory"）。当工程路径含非 ASCII
# 字符时，本脚本自动把源码复制到 ASCII 临时目录编译，再把 build/ 产物复制回来。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CUBE_F1="${CUBE_F1:-C:/Users/123/.cache/stm32cube/STM32CubeF1}"
CC="${CC:-arm-none-eabi-gcc}"
OBJCOPY="${OBJCOPY:-arm-none-eabi-objcopy}"
SIZE="${SIZE:-arm-none-eabi-size}"
BUILD="$ROOT/build"
OBJ="$BUILD/obj"

if [ "${1:-}" = "clean" ]; then
  rm -rf "$BUILD"
  echo "cleaned $BUILD"
  exit 0
fi

# ---- 中文路径兼容：自动 ASCII 中转编译 ----
if [ "${TX_STAGED:-0}" != "1" ] && printf '%s' "$ROOT" | LC_ALL=C grep -q '[^ -~]'; then
  STAGE="${TX_STAGE_DIR:-${TEMP:-/tmp}/tx_stm32_build}"
  mkdir -p "$STAGE/linker"
  cp -f "$ROOT/main.c" "$ROOT/ld2410_parse.c" "$ROOT/ld2410_parse.h" \
        "$ROOT/frame_encode.c" "$ROOT/frame_encode.h" \
        "$ROOT/tx_schedule.c" "$ROOT/tx_schedule.h" \
        "$ROOT/radar_config.c" "$ROOT/radar_config.h" \
        "$ROOT/stm32f1xx_hal_conf.h" "$ROOT/build.sh" "$STAGE/"
  cp -f "$ROOT/linker/STM32F103C8TX_FLASH.ld" "$STAGE/linker/"
  echo "staging sources -> $STAGE (non-ASCII project path)"
  ( cd "$STAGE" && CUBE_F1="$CUBE_F1" CC="$CC" OBJCOPY="$OBJCOPY" SIZE="$SIZE" \
      TX_STAGED=1 bash build.sh )
  mkdir -p "$ROOT/build"
  cp -f "$STAGE/build/tx_stm32.elf" "$STAGE/build/tx_stm32.bin" \
        "$STAGE/build/tx_stm32.hex" "$STAGE/build/tx_stm32.map" "$ROOT/build/"
  echo "OK: $ROOT/build/tx_stm32.elf / .bin / .hex"
  exit 0
fi

CMSIS="$CUBE_F1/Drivers/CMSIS"
DEV="$CMSIS/Device/ST/STM32F1xx"
HAL="$CUBE_F1/Drivers/STM32F1xx_HAL_Driver"

for f in "$DEV/Source/Templates/gcc/startup_stm32f103xb.s" \
         "$DEV/Source/Templates/system_stm32f1xx.c" \
         "$HAL/Src/stm32f1xx_hal.c" \
         "$HAL/Inc/stm32f1xx_hal.h"; do
  if [ ! -f "$f" ]; then
    echo "missing CubeF1 file: $f" >&2
    echo "请设置 CUBE_F1 指向完整 STM32CubeF1（含 cmsis_device_f1 / stm32f1xx_hal_driver 子模块）" >&2
    exit 1
  fi
done

mkdir -p "$OBJ"

CFLAGS=(
  -mcpu=cortex-m3 -mthumb -std=c99 -Os -g3
  -ffunction-sections -fdata-sections
  -Wall -Wextra -Werror=implicit-function-declaration
  -DSTM32F103xB -DUSE_HAL_DRIVER
  -DTX_EXTERNAL_IRQ_HANDLERS=0
  -DTX_RADAR_POWER_GATE="${TX_RADAR_POWER_GATE:-0}"
  -I"$ROOT"
  -I"$CMSIS/Include"
  -I"$DEV/Include"
  -I"$HAL/Inc"
)

C_SRCS=(
  "$ROOT/main.c"
  "$ROOT/ld2410_parse.c"
  "$ROOT/frame_encode.c"
  "$ROOT/tx_schedule.c"
  "$ROOT/radar_config.c"
  "$DEV/Source/Templates/system_stm32f1xx.c"
  "$HAL/Src/stm32f1xx_hal.c"
  "$HAL/Src/stm32f1xx_hal_cortex.c"
  "$HAL/Src/stm32f1xx_hal_dma.c"
  "$HAL/Src/stm32f1xx_hal_exti.c"
  "$HAL/Src/stm32f1xx_hal_flash.c"
  "$HAL/Src/stm32f1xx_hal_flash_ex.c"
  "$HAL/Src/stm32f1xx_hal_gpio.c"
  "$HAL/Src/stm32f1xx_hal_pwr.c"
  "$HAL/Src/stm32f1xx_hal_rcc.c"
  "$HAL/Src/stm32f1xx_hal_rcc_ex.c"
  "$HAL/Src/stm32f1xx_hal_rtc.c"
  "$HAL/Src/stm32f1xx_hal_rtc_ex.c"
  "$HAL/Src/stm32f1xx_hal_uart.c"
)

OBJS=()
for src in "${C_SRCS[@]}"; do
  obj="$OBJ/$(basename "${src%.c}").o"
  "$CC" "${CFLAGS[@]}" -c "$src" -o "$obj"
  OBJS+=("$obj")
done
"$CC" "${CFLAGS[@]}" -c "$DEV/Source/Templates/gcc/startup_stm32f103xb.s" -o "$OBJ/startup_stm32f103xb.o"
OBJS+=("$OBJ/startup_stm32f103xb.o")

"$CC" -mcpu=cortex-m3 -mthumb \
  -T "$ROOT/linker/STM32F103C8TX_FLASH.ld" \
  -Wl,--gc-sections -Wl,-Map="$BUILD/tx_stm32.map" \
  -Wl,--print-memory-usage \
  --specs=nano.specs --specs=nosys.specs \
  "${OBJS[@]}" -o "$BUILD/tx_stm32.elf"

"$OBJCOPY" -O binary "$BUILD/tx_stm32.elf" "$BUILD/tx_stm32.bin"
"$OBJCOPY" -O ihex   "$BUILD/tx_stm32.elf" "$BUILD/tx_stm32.hex"
"$SIZE" "$BUILD/tx_stm32.elf"
echo "OK: $BUILD/tx_stm32.elf / .bin / .hex"
