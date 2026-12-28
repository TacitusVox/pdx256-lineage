#!/bin/sh
# SPDX-License-Identifier: MIT
# Builds pdx256-super for the phone: one file without shared libraries.
#   sh rom/build.sh ZLIB_SOURCE MUSL [OUT]
# ZLIB_SOURCE is a checkout of https://github.com/madler/zlib. MUSL is the folder that holds
# "include" and "lib" of musl for aarch64, from Debian's or Ubuntu's musl-dev for arm64.
# The program in the zip comes from zlib 1.3.1, musl 1.2.4 and GCC 13.3 (Ubuntu 24.04). The
# same three give the same file. Without arguments the program prints the SHA-256 of its super.c.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
z=$1 m=$2 out=${3:-$here/pdx256-super}
cc=${CC:-aarch64-linux-gnu-gcc}
gcc=$(dirname "$($cc -print-libgcc-file-name)")
source=$(sha256sum < "$here/super.c" | cut -c1-64)
$cc -DSOURCE="\"$source\"" -std=c11 -O2 -Wall -Wextra -Wno-overflow -march=armv8-a+crypto -static -no-pie -s \
 -nostdlib -nostdinc -isystem "$m/include" -isystem "$gcc/include" -isystem "${KERNEL_HEADERS:-/usr/aarch64-linux-gnu/include}" -I "$z" \
 -ffile-prefix-map="$z=zlib" -ffile-prefix-map="$here=rom" -fno-ident -Wl,--build-id=none -Wl,-z,noexecstack -Wl,--gc-sections -ffunction-sections \
 -o "$out" "$m/lib/crt1.o" "$m/lib/crti.o" "$here/super.c" \
 "$z/adler32.c" "$z/crc32.c" "$z/inflate.c" "$z/inffast.c" "$z/inftrees.c" "$z/zutil.c" \
 "$m/lib/libc.a" "$gcc/libgcc.a" "$m/lib/crtn.o"
