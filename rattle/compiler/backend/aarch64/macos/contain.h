// SPDX-License-Identifier: Apache-2.0
/* A library whose panics end its own calls and not the host, included by shim.c with RAT_CONTAIN.

   A Rattle panic writes its message and runs `udf #0`, and a full stack runs `brk #0`. In a call that
   came through rat_contained that becomes the call's failure, and the library is retired: no code of it
   runs in a later call, or as a thread ends. Nothing is unwound, so what the call held stays held. */

#include <stdbool.h>

/* What contain.s keeps of C's registers: x19 to x30, sp and d8 to d15. */
struct contained {
    uint64_t kept[12], sp;
    double floats[8];
    char said[1025];
};
_Static_assert(__builtin_offsetof(struct contained, sp) == 96, "contain.s");
_Static_assert(__builtin_offsetof(struct contained, floats) == 104, "contain.s");

extern int rat_contain(struct contained *, void (*)(void *), void *);
extern void rat_contain_land(void);
extern const char rat_text_start[] __asm("section$start$__RTEXT$__text");
extern const char rat_text_end[] __asm("section$end$__RTEXT$__text");

static _Thread_local struct contained *inside;
static atomic_int retired; /* 1 as a panic lands, 2 once `last_words` is there. */
static char last_words[1025];
static struct sigaction earlier_ill, earlier_trap;

/* Keeps a panic's message. core's comes by the pwritev2 that no program can make, std's by a write. */
static void keep_message(const uint64_t *x) {
    const struct iovec *part = (const struct iovec *)x[1];
    int reports = x[8] == 287 && x[2] == 1;
    if (!inside || x[0] != 2 || !(reports || x[8] == 64)) return;
    const char *text = reports ? part->iov_base : (const char *)x[1];
    size_t length = reports ? part->iov_len : x[2];
    if (length < 8 || memcmp(text, "panicked", 8) != 0) return;
    if (length > sizeof inside->said - 1) length = sizeof inside->said - 1;
    memcpy(inside->said, text, length);
    inside->said[length] = 0;
}

static void on_trap(int signal_number, siginfo_t *info, void *context) {
    _STRUCT_ARM_THREAD_STATE64 *state = &((ucontext_t *)context)->uc_mcontext->__ss;
    uintptr_t pc = __darwin_arm_thread_state64_get_pc(*state);
    int ours = pc >= (uintptr_t)rat_text_start && pc < (uintptr_t)rat_text_end;
    const struct sigaction *earlier = signal_number == SIGILL ? &earlier_ill : &earlier_trap;
    uint32_t stop = signal_number == SIGILL ? 0 : 0xd4200000; /* udf #0 and brk #0 */
    if (ours && inside && *(const uint32_t *)pc == stop) {
        int healthy = 0;
        if (atomic_compare_exchange_strong(&retired, &healthy, 1)) {
            memcpy(last_words, inside->said, sizeof last_words);
            atomic_store(&retired, 2);
        }
        state->__x[0] = (uint64_t)inside;
        __darwin_arm_thread_state64_set_sp(*state, inside->sp);
        __darwin_arm_thread_state64_set_pc_fptr(*state, rat_contain_land);
    } else if (earlier->sa_flags & SA_SIGINFO) {
        earlier->sa_sigaction(signal_number, info, context);
    } else if (earlier->sa_handler != SIG_DFL && earlier->sa_handler != SIG_IGN) {
        earlier->sa_handler(signal_number);
    } else {
        signal(signal_number, SIG_DFL); /* The instruction runs again, and ends the process. */
    }
}

/* Whether the call ran to its end in a library that is still healthy. */
bool rat_contained(void (*call)(void *), void *box) {
    struct contained here;
    here.said[0] = 0;
    if (atomic_load(&retired)) return false;
    inside = &here;
    int panicked = rat_contain(&here, call, box);
    inside = NULL;
    return !panicked && !atomic_load(&retired);
}

const char *rat_last_words(void) {
    static const char silent[] = "stopped without a message, as a full stack does\n";
    int state = atomic_load(&retired);
    return state == 0 ? NULL : state == 2 && last_words[0] ? last_words : silent;
}

/* The runtime's key goes through here, as its destructor is the library's code. */
static void (*end_thread)(void *);
static void end_healthy_thread(void *record) {
    if (!atomic_load(&retired)) end_thread(record);
}

int rat_contain_key(pthread_key_t *made, void (*destructor)(void *)) {
    end_thread = destructor;
    return pthread_key_create(made, end_healthy_thread);
}

static void start_containing(void) {
    struct sigaction ours = {.sa_sigaction = on_trap, .sa_flags = SA_SIGINFO | SA_ONSTACK};
    if (sigaction(SIGILL, &ours, &earlier_ill) != 0 || sigaction(SIGTRAP, &ours, &earlier_trap) != 0) abort();
}
