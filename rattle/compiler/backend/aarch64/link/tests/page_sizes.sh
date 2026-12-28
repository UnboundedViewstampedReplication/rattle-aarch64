#!/bin/sh
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

# Runs arm64 programs under kernels with 4, 16 and 64 KiB pages, in QEMU, and compares what they print.
#
# Usage: page_sizes.sh WORKDIR PROGRAM...
# Each PROGRAM is a static arm64 Linux executable that reads no input, or one followed by its arguments
# in the same word, as in "./deep /tmp 1000". Each runs with a stack limit of
# 8192 KiB, again with one of 1001 KiB, which is no multiple of 16 or 64 KiB, and with one of 512.
#
# Programs to give it, built by rattle: hello, `tests/programs/mutex` (threads), `tests/deep` as
# "deep /tmp 1000", and `stacks.rt` and `remap.rt` beside this script, which touch what depends on the
# page size. With these five it takes about 15 minutes on an arm64 machine.
#
# Needs qemu-system-aarch64, curl, xz, cpio, gzip and dpkg-deb. It downloads Ubuntu's 4 and 64 KiB
# kernels, Debian's 16 KiB one and a static busybox into WORKDIR (about 70 MB), once. It needs no KVM.
# What WORKDIR/k4, k16, k64 and busybox already hold is used as it is, so a caller can put pinned packages there.
# It exits with 1 if a kernel doesn't print what the 4 KiB one prints, or if any run exits with a status
# other than 0, so that a program that only printed its usage doesn't pass.
set -eu
[ $# -ge 2 ] || { sed -n 2,18p "$0"; exit 2; }
work=$1; shift
mkdir -p "$work"

UBUNTU=http://ports.ubuntu.com/ubuntu-ports
DEBIAN=http://deb.debian.org/debian

# fetch MIRROR SUITE PATTERN NAME: unpacks the newest package whose name matches PATTERN into WORKDIR/NAME.
fetch() {
  [ -d "$work/$4" ] && return
  path=$(curl -fsS "$1/dists/$2/main/binary-arm64/Packages.xz" | xz -d |
    awk -v want="^$3\$" '$1 == "Package:" { on = $2 ~ want } on && $1 == "Filename:" { print $2 }' |
    sort -V | tail -1)
  [ -n "$path" ] || { echo "no package $3 in $2" >&2; exit 1; }
  curl -fsS -o "$work/$4.deb" "$1/$path"
  dpkg-deb -x "$work/$4.deb" "$work/$4"
  rm "$work/$4.deb"
}

fetch "$UBUNTU" noble-updates 'linux-image-6[.][0-9.]*-[0-9]*-generic' k4
fetch "$UBUNTU" noble-updates 'linux-image-6[.][0-9.]*-[0-9]*-generic-64k' k64
fetch "$DEBIAN" trixie 'linux-image-6[.][0-9.]*[+]deb13-arm64-16k' k16
fetch "$UBUNTU" noble-updates 'busybox-static' busybox

root=$work/root
rm -rf "$root"
mkdir -p "$root/bin" "$root/proc" "$root/dev" "$root/t"
cp "$(find "$work/busybox" -name busybox -type f | head -1)" "$root/bin/busybox"
mkdir -p "$root/tmp"
for program; do
  file=${program%% *}
  cp "$file" "$root/t/$(basename "$file")"
  echo "$(basename "$file")${program#"$file"}"
done > "$root/t.list"
cat > "$root/init" <<INIT
#!/bin/busybox sh
/bin/busybox mount -t proc proc /proc
/bin/busybox mount -t devtmpfs dev /dev
exec >/dev/ttyAMA0 2>&1
echo "PAGE \$(/bin/busybox getconf PAGESIZE 2>/dev/null || /bin/busybox awk '/KernelPageSize/ { print \$2 * 1024; exit }' /proc/self/smaps)"
echo "KERNEL \$(/bin/busybox uname -r)"
cd /t
/bin/busybox sha256sum * | while read -r hash name; do echo "HASH \$hash \$name"; done
for limit in 8192 1001 512; do
  while read -r name arguments <&3; do
    echo "RUN \$name \$arguments stack=\$limit"
    ( ulimit -s \$limit; exec ./\$name \$arguments </dev/null 3<&- )
    echo "END \$?"
  done 3</t.list
done
echo DONE
/bin/busybox poweroff -f
INIT
chmod +x "$root/init" "$root/bin/busybox" "$root"/t/*
(cd "$root" && find . | cpio -o -H newc --quiet | gzip -1) > "$work/initramfs"

status=0
for k in k4 k16 k64; do
  kernel=$(find "$work/$k" -name 'vmlinuz-*' | head -1)
  timeout 900 qemu-system-aarch64 -M virt -cpu max -smp 2 -m 2048 -nic none -nographic -no-reboot \
    -kernel "$kernel" -initrd "$work/initramfs" -append 'console=ttyAMA0 quiet panic=-1' \
    </dev/null 2>/dev/null | tr -d '\r' > "$work/$k.log" || true
  grep -q '^DONE' "$work/$k.log" || { echo "$k: the run didn't finish, see $work/$k.log"; status=1; continue; }
  sed -n '/^RUN/,/^DONE/p' "$work/$k.log" | grep -v '^\[ *[0-9]*[.][0-9]*]' > "$work/$k.out"
  good=$(grep -c '^END 0$' "$work/$k.out" || true)
  echo "$k: $(grep '^PAGE' "$work/$k.log"), $good of $(($# * 3)) runs exited with 0"
  [ "$good" = $(($# * 3)) ] || status=1
  cmp -s "$work/k4.out" "$work/$k.out" || { diff "$work/k4.out" "$work/$k.out" | head -20; status=1; }
done
exit $status
