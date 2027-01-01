# Linux guest with 64 KiB pages

Use an isolated Ubuntu 24.04 ARM64 container with GCC and static libc.
As root in that container install `qemu-system-arm busybox-static cpio`
and obtain the kernel without installing it on the host.

```sh
apt-get update
apt-get install -y --no-install-recommends qemu-system-arm busybox-static cpio gcc libc6-dev
image=$(apt-cache depends linux-image-generic-64k | awk '/Depends: linux-image-/{print $2; exit}')
apt-get download "$image"
dpkg-deb -x "$image"_*.deb kernel
bash boot.sh /path/to/cases kernel/boot/vmlinuz-*
```

The cases directory must contain a trusted `run.sh` and static AArch64
binaries linked for 64 KiB pages. The guest runs that script from a copy
in /work. It has four emulated CPUs, 1 GiB RAM, loopback and no external
network interface. The outer timeout defaults to 300 seconds. A missing
exit marker, wrong AT_PAGESZ or failed test fails the command.

The recorded smoke run used the kernel digest in [smoke.log](smoke.log)
and small backend cat from [the archived run](../../cat-both.txt), SHA-256
`81762d7af15d17ed351fe603dfc459ba7087c1554862abc0bbe4d5d10b6ad5b3`.
Place that binary beside this script as `cat.elf` in the cases directory.

```sh
set -eu
echo "ow smoke test" | ./cat.elf > /tmp/actual
cat /tmp/actual
test "$(cat /tmp/actual)" = "ow smoke test"
```

An updated Ubuntu mirror may supply a newer kernel. Compare the version
and digest printed on each run. These are full system QEMU results.
