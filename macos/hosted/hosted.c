// SPDX-License-Identifier: Apache-2.0
// Compile as a single translation unit to share the exact thread key and gate.
#include "shim.c"

struct hosted_start {
    struct frame frame;
    void *(*call)(void *);
    void *argument;
    // The guest switches between its managed stack and the native pthread
    // stack. A gate during either phase needs a separate scratch stack.
    _Alignas(16) unsigned char scratch[512 * 1024];
};

static void *run_hosted(void *opaque) {
    struct hosted_start *s = opaque;
    adopt(&s->frame);
    s->frame.c_stack = (uintptr_t)(s->scratch + sizeof s->scratch);
    // The key's destructor frees the complete allocation, frame at offset 0.
    return s->call(s->argument);
}

// Only the hosted runtime's import is routed here. Rust uses pthread_create
// directly. See rattle/compiler/backend/aarch64/hosted/src/routines.rt.
int rat_host_spawn(pthread_t *thread, const pthread_attr_t *attr,
                   void *(*call)(void *), void *argument) {
    if (attr || !call) return EINVAL;
    struct hosted_start *s = calloc(1, sizeof *s);
    if (!s) return EAGAIN;
    s->call = call;
    s->argument = argument;
    int err = pthread_create(thread, NULL, run_hosted, s);
    if (err) free(s);
    return err;
}
