// Copyright 2026 Anthropic PBC
// SPDX-License-Identifier: Apache-2.0

// Runs the generated start code and the thread routines as a program, with no libc.
typedef unsigned long u64;
typedef long i64;
typedef unsigned int u32;
typedef unsigned char u8;

extern char rt_start[], rt_spawn[], rt_wait[], rt_wake[], rt_report[], rt_clock_gettime[], rt_clock_getres[], rt_write[],
    rt_pipe[], rt_close[], rt_panic[], rt_overflow[], rt_map_pages[], rt_unmap_pages[], rt_read[];
extern u64 rt_settings[];
extern u64 rt_input_bounds[];
extern u64 pointer_slot, pointer_target;
extern char thread_desc[];
extern u64 saved_regs[];
extern char m_FirstLocal[];

i64 call_rt(void *fn, i64 a0, i64 a1, i64 a2, i64 a3, i64 a4, i64 a5);

static i64 sys(i64 n, i64 a, i64 b, i64 c) {
  register i64 x8 asm("x8") = n;
  register i64 x0 asm("x0") = a;
  register i64 x1 asm("x1") = b;
  register i64 x2 asm("x2") = c;
  asm volatile("svc #0" : "+r"(x0) : "r"(x8), "r"(x1), "r"(x2) : "memory");
  return x0;
}

static i64 sys4(i64 n, i64 a, i64 b, i64 c, i64 d) {
  register i64 x8 asm("x8") = n;
  register i64 x0 asm("x0") = a;
  register i64 x1 asm("x1") = b;
  register i64 x2 asm("x2") = c;
  register i64 x3 asm("x3") = d;
  asm volatile("svc #0" : "+r"(x0) : "r"(x8), "r"(x1), "r"(x2), "r"(x3) : "memory");
  return x0;
}

static u64 length(const char *s) { u64 n = 0; while (s[n]) n++; return n; }
static void out(const char *s) { sys(64, 1, (i64)s, (i64)length(s)); }
static void out_num(const char *what, i64 v) {
  char buf[40];
  int i = 39;
  buf[i] = 0;
  int negative = v < 0;
  u64 u = negative ? -v : v;
  do { buf[--i] = '0' + u % 10; u /= 10; } while (u);
  if (negative) buf[--i] = '-';
  out(what);
  out(buf + i);
  out("\n");
}

static int fails = 0, checks = 0;
#define CHECK(cond) do { checks++; if (!(cond)) { fails++; out("FAIL: " #cond "\n"); out_num("   line ", __LINE__); } } while (0)
#define CHECK_EQ(a, b) do { i64 _a = (a), _b = (b); checks++; if (_a != _b) { fails++; out("FAIL: " #a " == " #b "\n"); out_num("   line ", __LINE__); out_num("   got ", _a); out_num("   want ", _b); } } while (0)

// Threads.
static volatile u32 done_flag[64];
static volatile u64 thread_locals[64];
static volatile u64 thread_x28[64];
static volatile u64 thread_limit[64];
static volatile u64 thread_sp[64];
static volatile u64 thread_stack_used[64];

static u64 depth(u64 n) {
  volatile char pad[256];
  pad[0] = (char)n;
  if (n == 0) return pad[0];
  return depth(n - 1) + pad[0] + 1;
}

void c_thread(i64 arg, char *locals, u64 x28, u64 x27) {
  u64 here;
  asm volatile("mov %0, sp" : "=r"(here));
  thread_locals[arg] = (u64)locals;
  thread_x28[arg] = x28;
  thread_limit[arg] = x27;
  thread_sp[arg] = here;
  // The locals are this thread's own: write a pattern in the first page, and check it stays.
  for (int i = 0; i < 4096; i += 8) *(volatile u64 *)(locals + i) = 0x7700000000000000ul + arg;
  depth(arg % 2 ? 100 : 400);
  for (int i = 0; i < 4096; i += 8) {
    if (*(volatile u64 *)(locals + i) != 0x7700000000000000ul + arg) { thread_stack_used[arg] = 1; break; }
  }
  done_flag[arg] = 1;
  call_rt(rt_wake, (i64)&done_flag[arg], 1, 0, 0, 0, 0);
}

static void join(int arg) {
  while (!done_flag[arg]) call_rt(rt_wait, (i64)&done_flag[arg], 0, 1, 100000000, 0, 0);
}

// A signal's frame is built at the `sp` of the code it interrupts, with nothing kept below it, as
// AArch64 Linux has no red zone. This counts the signals that arrive.
static volatile u64 signals_seen;
static void on_alarm(i64 signal) { (void)signal; signals_seen++; }

static u64 stack_probe(u64 kib) {
  volatile char pad[1024];
  pad[0] = 1;
  if (kib == 0) return pad[0];
  return stack_probe(kib - 1) + pad[0];
}

i64 c_main(void) {
  u64 argv0_ptr = *(u64 *)rt_input_bounds[3];
  const char *argv0 = (const char *)argv0_ptr;
  u64 *p_args = (u64 *)rt_input_bounds[3];
  const char *arg1 = (const char *)p_args[1];
  out("hello from main: ");
  out(argv0);
  out("\n");
  CHECK(rt_input_bounds[0] == argv0_ptr);
  CHECK(arg1 && arg1[0] == 'o');
  CHECK(p_args[2] != 0 && p_args[3] == 0);
  CHECK(rt_input_bounds[4] == (u64)(p_args + 4));  // the environment follows the arguments' null
  CHECK(rt_input_bounds[1] > rt_input_bounds[0]);
  CHECK(rt_input_bounds[2] >= rt_input_bounds[1]);

  if (arg1[1] == 'n' && arg1[2] == 'e' && arg1[3] == 0) {
    // "one": the tests below.
  } else if (arg1[0] == 'p') {
    call_rt(rt_panic, 0, 0, 0, 0, 0, 0);
  } else {
    call_rt(rt_overflow, 0, 0, 0, 0, 0, 0);
  }

  // The pointer list was filled in.
  CHECK(pointer_slot == (u64)&pointer_target);
  // The registers that start set.
  CHECK_EQ(saved_regs[1], 0);   // x28
  CHECK_EQ(saved_regs[2], 0);   // x29
  u64 sp_now;
  asm volatile("mov %0, sp" : "=r"(sp_now));
  u64 limit = saved_regs[0];
  CHECK(limit < sp_now);
  out_num("main's stack, in KiB: ", (sp_now - limit) / 1024);
  CHECK(sp_now - limit > 7 * 1024 * 1024 && sp_now - limit < 9 * 1024 * 1024);
  CHECK_EQ(saved_regs[3] + 4112, limit);  // x19 is the lowest address, and x27 keeps the reserve above it
  // Settings.
  CHECK_EQ(rt_settings[0], (u64)rt_settings + 128);
  CHECK_EQ(rt_settings[1], 256ul << 20);
  CHECK_EQ(rt_settings[2], 8ul << 20);
  CHECK(rt_settings[3] != 0);
  out_num("clock at ", (i64)rt_settings[3]);

  // All of the stack that is claimed can be used.
  CHECK(stack_probe(6 * 1024) > 0);

  // The clock, through the vDSO. Compare it with the system call.
  {
    u64 ts[2], ts2[2], ts3[2];
    CHECK_EQ(call_rt(rt_clock_gettime, 1 | 0xdead00000000L, (i64)ts, 0, 0, 0, 0), 0);
    sys(113, 1, (i64)ts2, 0);
    CHECK_EQ(call_rt(rt_clock_gettime, 1, (i64)ts3, 0, 0, 0, 0), 0);
    i64 a = (i64)ts[0] * 1000000000 + (i64)ts[1];
    i64 b = (i64)ts2[0] * 1000000000 + (i64)ts2[1];
    i64 c = (i64)ts3[0] * 1000000000 + (i64)ts3[1];
    CHECK(b >= a && c >= b && c - a < 200000000);
    CHECK_EQ(call_rt(rt_clock_gettime, 0, (i64)ts, 0, 0, 0, 0), 0);
    CHECK(ts[0] > 1700000000);
    CHECK(call_rt(rt_clock_gettime, 9999, (i64)ts, 0, 0, 0, 0) < 0);
    // The vDSO function lies in the library that Linux mapped.
    u64 *aux = (u64 *)rt_input_bounds[5];
    u64 vdso = 0;
    for (; aux[0]; aux += 2) if (aux[0] == 33) vdso = aux[1];
    CHECK(vdso != 0 && rt_settings[3] > vdso && rt_settings[3] < vdso + 16384);

    // Each clock, those that the vDSO keeps and those that it passes to Linux, answers as the system
    // call does: the same error, or a time that is near.
    static const int clocks[] = {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 100, 9999, -1};
    for (unsigned i = 0; i < sizeof clocks / sizeof *clocks; i++) {
      u64 v[2] = {0, 0}, s[2] = {0, 0};
      i64 by_routine = call_rt(rt_clock_gettime, (u32)clocks[i], (i64)v, 0, 0, 0, 0);
      i64 by_call = sys(113, (u32)clocks[i], (i64)s, 0);
      CHECK_EQ(by_routine, by_call);
      if (by_call == 0) {
        i64 d = ((i64)v[0] - (i64)s[0]) * 1000000000 + ((i64)v[1] - (i64)s[1]);
        CHECK(d > -100000000 && d < 100000000);
      }
    }

    // Without the address, as when the library isn't there, the system call answers.
    u64 kept = rt_settings[3];
    rt_settings[3] = 0;
    CHECK_EQ(call_rt(rt_clock_gettime, 1, (i64)ts, 0, 0, 0, 0), 0);
    sys(113, 1, (i64)ts2, 0);
    CHECK(((i64)ts2[0] - (i64)ts[0]) * 1000000000 + ((i64)ts2[1] - (i64)ts[1]) < 100000000);
    CHECK_EQ(call_rt(rt_clock_gettime, 9999, (i64)ts, 0, 0, 0, 0), -22);
    rt_settings[3] = kept;
    CHECK_EQ(call_rt(rt_clock_gettime, 9999, (i64)ts, 0, 0, 0, 0), -22);

    // The resolution is a system call, as on x86-64.
    u64 r1[2], r2[2];
    CHECK_EQ(call_rt(rt_clock_getres, 1, (i64)r1, 0, 0, 0, 0), 0);
    CHECK_EQ(sys(114, 1, (i64)r2, 0), 0);
    CHECK(r1[0] == r2[0] && r1[1] == r2[1] && r1[0] == 0 && r1[1] > 0 && r1[1] <= 1000000);

    // The vDSO is faster than the call.
    {
      u64 t0[2], t1[2], t2[2];
      sys(113, 1, (i64)t0, 0);
      for (int i = 0; i < 1000000; i++) call_rt(rt_clock_gettime, 1, (i64)ts, 0, 0, 0, 0);
      sys(113, 1, (i64)t1, 0);
      for (int i = 0; i < 1000000; i++) sys(113, 1, (i64)ts, 0);
      sys(113, 1, (i64)t2, 0);
      i64 vdso_ns = ((i64)t1[0] - (i64)t0[0]) * 1000000000 + ((i64)t1[1] - (i64)t0[1]);
      i64 call_ns = ((i64)t2[0] - (i64)t1[0]) * 1000000000 + ((i64)t2[1] - (i64)t1[1]);
      out_num("ns per million reads by the vDSO routine: ", vdso_ns);
      out_num("ns per million reads by the system call: ", call_ns);
      CHECK(vdso_ns < call_ns);
    }
  }

  // Threads.
  u64 main_locals = (u64)m_FirstLocal;
  for (int i = 0; i < 4096; i += 8) *(volatile u64 *)(m_FirstLocal + i) = 0x5500000000000000ul;
  CHECK_EQ(call_rt(rt_spawn, (i64)thread_desc, 1, 0, 0, 0, 0), 1);
  join(1);
  CHECK(thread_locals[1] != main_locals);
  CHECK_EQ(thread_locals[1] % 4096, 0);
  CHECK(thread_x28[1] + (u64)m_FirstLocal == thread_locals[1]);
  CHECK(thread_stack_used[1] == 0);
  CHECK(thread_limit[1] != 0 && thread_limit[1] < thread_sp[1]);
  CHECK(thread_sp[1] - thread_limit[1] > 7 * 1024 * 1024);   // the default size
  for (int i = 0; i < 4096; i += 8) CHECK(*(volatile u64 *)(m_FirstLocal + i) == 0x5500000000000000ul);
  // Many threads, one after the other and together, with the regions cached or not.
  for (int round = 0; round < 3; round++) {
    for (int i = 2; i < 40; i++) {
      done_flag[i] = 0;
      CHECK_EQ(call_rt(rt_spawn, (i64)thread_desc, i, 0, 0, 0, 0), 1);
      if (i % 3 == 0) join(i);
    }
    for (int i = 2; i < 40; i++) join(i);
    int distinct = 1;
    for (int i = 2; i < 40; i++) if (thread_locals[i] % 4096 != 0 || thread_stack_used[i]) distinct = 0;
    CHECK(distinct);
  }
  // A thread with its own stack size.
  done_flag[50] = 0;
  CHECK_EQ(call_rt(rt_spawn, (i64)thread_desc, 50, 1 << 20, 0, 0, 0), 1);
  join(50);
  CHECK(thread_sp[50] - thread_limit[50] >= (1 << 20) && thread_sp[50] - thread_limit[50] < (1 << 20) + 16384);
  // A size beyond every address space is refused, as Linux does whatever it overcommits.
  CHECK_EQ(call_rt(rt_spawn, (i64)thread_desc, 51, 1ul << 53, 0, 0, 0), 0);
  CHECK_EQ(call_rt(rt_spawn, (i64)thread_desc, 51, 1ul << 62, 0, 0, 0), 0);
  CHECK_EQ(call_rt(rt_spawn, (i64)thread_desc, 51, 0xfffffffffffffffful, 0, 0, 0), 0);
  CHECK_EQ(call_rt(rt_spawn, (i64)thread_desc, 51, 1ul << 49, 0, 0, 0), 0);
  // The language's number, which is x86-64's: a size above 2^47 - 8192 "counts as zero" there, since Linux
  // rejects it outright (`bytes_for` of `Budget.antt`). This Linux has room for it, and the routine
  // refuses it all the same, without asking.
  CHECK_EQ(call_rt(rt_spawn, (i64)thread_desc, 51, 1ul << 47, 0, 0, 0), 0);
  CHECK_EQ(call_rt(rt_spawn, (i64)thread_desc, 51, (1ul << 47) - 8191, 0, 0, 0), 0);
  CHECK_EQ(call_rt(rt_spawn, (i64)thread_desc, 51, (1ul << 47) - 4096, 0, 0, 0), 0);
  CHECK_EQ(call_rt(rt_spawn, (i64)thread_desc, 51, 1ul << 48, 0, 0, 0), 0);
  CHECK_EQ(call_rt(rt_spawn, (i64)thread_desc, 51, (1ul << 48) - 4096, 0, 0, 0), 0);
  // What is compared is the size of the region, which is above the number when the stack alone isn't.
  // A stack of 2^47 - 65536 isn't here: its region is below the number, so it is asked for, and this
  // Linux grants it, after which later spawns find no room.
  CHECK_EQ(call_rt(rt_spawn, (i64)thread_desc, 51, (1ul << 47) - 8192, 0, 0, 0), 0);
  CHECK_EQ(call_rt(rt_spawn, (i64)thread_desc, 51, (1ul << 47) - 12288, 0, 0, 0), 0);
  // Linux grants anything else below its limit of the address space, so this lowers the limit, which
  // also tries to free what the slots hold.
  {
    u64 old[2];
    CHECK_EQ(sys(163, 9, (i64)old, 0), 0);
    u64 lim[2] = {1ul << 30, old[1]};
    CHECK_EQ(sys(164, 9, (i64)lim, 0), 0);
    CHECK_EQ(call_rt(rt_spawn, (i64)thread_desc, 51, 2ul << 30, 0, 0, 0), 0);
    CHECK_EQ(call_rt(rt_map_pages, 2l << 30, 0, 0, 0, 0, 0), 0);
    // A thread still starts, after the slots were freed.
    done_flag[52] = 0;
    CHECK_EQ(call_rt(rt_spawn, (i64)thread_desc, 52, 1 << 20, 0, 0, 0), 1);
    join(52);
    CHECK_EQ(sys(164, 9, (i64)old, 0), 0);
  }

  // Signals that arrive while a routine has its scratch on the stack must not change what it gets.
  // The timer fires every 100 microseconds, to a handler with no stack of its own, so each frame
  // lands on the interrupted routine's `sp`. The routines of `report`, `wait` and `spawn` keep their
  // scratch there, and so would read the handler's frame if they kept it below `sp`.
  {
    struct { void *handler; u64 flags; void *restorer; u64 mask; } action = {(void *)on_alarm, 0, 0, 0};
    CHECK_EQ(sys4(134, 14, (i64)&action, 0, 8), 0);
    i64 saved_stderr = sys(23, 2, 0, 0);
    i64 null = sys4(56, -100, (i64)"/dev/null", 1, 0);
    CHECK(saved_stderr >= 0 && null >= 0);
    sys(24, null, 2, 0);  // dup3 with no flags
    // The timer's signal goes to this thread only: a thread that has unmapped its own stack and not
    // yet exited can't take a signal, on any machine.
    i64 timer_id = 0;
    u32 event[16] = {0};
    event[2] = 14;           // sigev_signo: SIGALRM
    event[3] = 4;            // sigev_notify: SIGEV_THREAD_ID
    event[4] = (u32)sys(178, 0, 0, 0);
    CHECK_EQ(sys(107, 1, (i64)event, (i64)&timer_id), 0);
    u64 every_100_us[4] = {0, 100000, 0, 100000};
    signals_seen = 0;
    CHECK_EQ(sys4(110, timer_id, 0, (i64)every_100_us, 0), 0);
    out("signals: report and wait\n");
    u64 wrong_report = 0, wrong_wait = 0, rounds = 0;
    u32 word = 1;
    while (signals_seen < 3000 && rounds < 20000000) {
      rounds++;
      if (call_rt(rt_report, (i64)"signal\n", 7, 0, 0, 0, 0) != 7) wrong_report++;
      if (call_rt(rt_wait, (i64)&word, 2, 1, 1000000, 0, 0) != -11) wrong_wait++;
    }
    out_num("signals so far: ", signals_seen);
    out_num("wrong report: ", wrong_report);
    out_num("wrong wait: ", wrong_wait);
    out("signals: spawn\n");
    // Threads that start with a size of their own map a region each time, which is the long stretch.
    u64 wrong_thread = 0;
    for (u64 i = 0; i < 1500; i++) {
      done_flag[53] = 0;
      if (call_rt(rt_spawn, (i64)thread_desc, 53, (1 << 20) + (i % 16) * 4096, 0, 0, 0) != 1) { wrong_thread++; continue; }
      join(53);
      if (thread_stack_used[53]) wrong_thread++;
    }
    sys(111, timer_id, 0, 0);
    sys(24, saved_stderr, 2, 0);
    out_num("signals: ", signals_seen);
    out_num("rounds: ", rounds);
    CHECK(signals_seen >= 1000);
    CHECK_EQ(wrong_report, 0);
    CHECK_EQ(wrong_wait, 0);
    CHECK_EQ(wrong_thread, 0);
  }

  // A pipe whose reader is gone gives an error, since the start code ignored SIGPIPE.
  int fds[2];
  CHECK_EQ(call_rt(rt_pipe, (i64)fds, 0, 0, 0, 0, 0), 0);
  call_rt(rt_close, fds[0], 0, 0, 0, 0, 0);
  CHECK_EQ(call_rt(rt_write, fds[1], (i64)"x", 1, 0, 0, 0), -32);

  CHECK_EQ(call_rt(rt_report, (i64)"report from the start test\n", 27, 0, 0, 0, 0), 27);

  out_num("checks: ", checks);
  out_num("failures: ", fails);
  return fails ? 1 : 42;
}
