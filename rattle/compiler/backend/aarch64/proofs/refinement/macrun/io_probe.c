// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

/* Compares what the shim's `write` and `read` do on a Mac with the replies that `MacIoStep` allows.
   It runs the shipped `rat_linux_call` with the registers that a program's call would have.

       xcrun clang -arch arm64 -O1 -Wall io_probe.c ../../../macos/gate.s -o io_probe
       ./io_probe            # every case has to pass
       ./io_probe --plant    # has to fail: it expects a short read to change the whole buffer

   A test of these cases on one Mac, not a proof. */

#define main shim_main
#include "../../../macos/shim.c"
#undef main

const uint64_t rat_entry;

enum { GUARD = 16, ROOM = 64 };
static unsigned char region[GUARD + ROOM + GUARD];
static unsigned char *const buffer = region + GUARD;
static int failed;

static int64_t call(uint64_t number, uint64_t fd, void *at, uint64_t count) {
    struct frame f = {0};
    f.x[8] = number, f.x[0] = fd, f.x[1] = (uint64_t)(uintptr_t)at, f.x[2] = count;
    rat_linux_call(&f);
    return (int64_t)f.x[0];
}

static void fill(void) {
    memset(region, 0xA5, sizeof region);
    for (int i = 0; i < ROOM; i++) buffer[i] = (unsigned char)i;
}

/* Every byte of the region from `changed` on, and the guard in front, is as `fill` left it. */
static int kept(size_t changed) {
    for (int i = 0; i < GUARD; i++)
        if (region[i] != 0xA5 || region[GUARD + ROOM + i] != 0xA5) return 0;
    for (size_t i = changed; i < ROOM; i++)
        if (buffer[i] != (unsigned char)i) return 0;
    return 1;
}

static void check(const char *name, int64_t r, uint64_t count, int64_t expected, int bytes) {
    int allowed = (r >= 0 && (uint64_t)r <= count) || (r < 0 && r >= -4095);
    int ok = allowed && r == expected && bytes;
    printf("%s %-28s result %lld, expected %lld%s%s\n", ok ? "pass" : "FAIL", name, (long long)r,
           (long long)expected, allowed ? "" : ", NOT ALLOWED", bytes ? "" : ", a byte differs");
    failed |= !ok;
}

static void plain_pipe(int p[2]) {
    if (pipe(p) != 0) exit(2);
}

int main(int argc, char **argv) {
    int plant = argc > 1 && strcmp(argv[1], "--plant") == 0;
    int p[2];
    struct frame ignore = {0};
    ignore.x[8] = 134, ignore.x[0] = 13; /* the start code's `rt_sigaction` for SIGPIPE */
    rat_linux_call(&ignore);

    plain_pipe(p);
    fill();
    check("write, full", call(64, p[1], buffer, 8), 8, 8, kept(0));
    unsigned char got[8] = {0};
    check("write, the bytes sent", read(p[0], got, 8), 8, 8, memcmp(got, buffer, 8) == 0);
    fill();
    check("write, zero count", call(64, p[1], buffer, 0), 0, 0, kept(0));
    fill();
    check("write, count below zero", call(64, p[1], buffer, UINT64_MAX), UINT64_MAX, -22, kept(0));

    /* A large write to a pipe that nobody drains takes only a part. */
    static unsigned char large[1 << 20];
    fcntl(p[1], F_SETFL, O_NONBLOCK);
    memset(large, 0x5A, sizeof large);
    int64_t part = call(64, p[1], large, sizeof large);
    int untouched = 1;
    for (size_t i = 0; i < sizeof large; i++) untouched &= large[i] == 0x5A;
    check("write, short", part, sizeof large, part > 0 && part < (int64_t)sizeof large ? part : -1,
          untouched);
    close(p[0]);
    fill();
    check("write, closed pipe", call(64, p[1], buffer, 8), 8, -32, kept(0));
    close(p[1]);
    fill();
    check("write, closed descriptor", call(64, p[1], buffer, 8), 8, -9, kept(0));

    plain_pipe(p);
    if (write(p[1], "abcdefgh", 8) != 8) exit(2);
    fill();
    int64_t r = call(63, p[0], buffer, 8);
    check("read, full", r, 8, 8, memcmp(buffer, "abcdefgh", 8) == 0 && kept(8));
    if (write(p[1], "xyz", 3) != 3) exit(2);
    fill();
    r = call(63, p[0], buffer, 8);
    check("read, short", r, 8, 3, memcmp(buffer, "xyz", 3) == 0 && kept(plant ? 8 : 3)
          && (!plant || memcmp(buffer + 3, "xyz", 3) == 0));
    fill();
    check("read, zero count", call(63, p[0], buffer, 0), 0, 0, kept(0));
    fill();
    check("read, count below zero", call(63, p[0], buffer, UINT64_MAX), UINT64_MAX, -14, kept(0));
    close(p[1]);
    fill();
    check("read, writer closed", call(63, p[0], buffer, 8), 8, 0, kept(0));
    close(p[0]);
    fill();
    check("read, closed descriptor", call(63, p[0], buffer, 8), 8, -9, kept(0));

    puts(failed ? "FAILED" : "PASSED");
    return failed;
}
