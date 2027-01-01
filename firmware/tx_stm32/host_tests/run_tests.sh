#!/usr/bin/env sh
# Host tests with gcc/clang (C99). Run from anywhere.
set -eu
cd "$(dirname "$0")"
python gen_vectors.py
CC="${CC:-gcc}"
mkdir -p build
"$CC" -std=c99 -Wall -Wextra -Werror -O2 -I.. -I. \
    test_core.c ../ld2410_parse.c ../frame_encode.c ../tx_schedule.c \
    -o build/test_core
./build/test_core
