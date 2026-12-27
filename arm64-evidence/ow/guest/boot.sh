#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Run a trusted, self-contained directory of static AArch64 programs.
set -euo pipefail
test -f "$1/run.sh"
case_dir=$(realpath "$1")
kernel=$(realpath "$2")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
qemu-system-aarch64 --version | head -1
sha256sum "$kernel"
gzip -dc "$kernel" > Image
mkdir -p root/{bin,dev,etc,proc,sys,tmp,work,run}
cp "$(command -v busybox)" root/bin/
cp -R "$case_dir"/. root/work
cat >page.c <<'END'
#include <sys/auxv.h>
#include <stdio.h>
int main(void) {
    unsigned long p = getauxval(AT_PAGESZ);
    printf("AT_PAGESZ=%lu\n",p);
    return p != 65536;
}
END
gcc -O2 -static -Wl,-z,max-page-size=65536 page.c -o root/bin/page
cat >root/init <<'END'
#!/bin/busybox sh
export PATH=/bin
/bin/busybox mount -t devtmpfs devtmpfs /dev
exec </dev/console >/dev/console 2>&1
/bin/busybox --install -s /bin
mount -t proc proc /proc
mount -t sysfs sysfs /sys
ip link set lo up
uname -a
cd /work && /bin/page && /bin/sh ./run.sh
echo "OW_GUEST_EXIT=$?"
poweroff -f
END
chmod +x root/init
(cd root; find . -print0 | cpio --null -o -H newc --owner=0:0 --quiet) >initrd
timeout "${OW_TIMEOUT:-300}" qemu-system-aarch64 -machine virt,gic-version=3 -accel tcg \
    -cpu max -smp 4 -m 1024 -nodefaults -serial stdio -display none -nic none \
    -no-reboot -kernel Image -initrd initrd -append 'console=ttyAMA0 rdinit=/init quiet panic=1' \
    | tr -d '\r' | tee console
grep -qx 'AT_PAGESZ=65536' console
grep -qx 'OW_GUEST_EXIT=0' console
