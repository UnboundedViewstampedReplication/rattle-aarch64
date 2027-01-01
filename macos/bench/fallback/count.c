// SPDX-License-Identifier: Apache-2.0
// A QEMU plugin that counts how often each block of a program runs, in all of its threads. At the end
// it writes the program's entry point, and one line for each block: its address, its instructions and
// its runs, in hexadecimal.
#include <glib.h>
#include <inttypes.h>
#include <qemu-plugin.h>
#include <stdio.h>

QEMU_PLUGIN_EXPORT int qemu_plugin_version = QEMU_PLUGIN_VERSION;

typedef struct {
    uint64_t address, runs;
    size_t instructions;
} Block;

static GMutex lock;
static GHashTable *blocks; // by address and length, since a block can be cut in more than one way
static FILE *output;

static void ran(unsigned int cpu, void *block)
{
    __atomic_fetch_add(&((Block *)block)->runs, 1, __ATOMIC_RELAXED);
}

static void translated(qemu_plugin_id_t id, struct qemu_plugin_tb *tb)
{
    uint64_t address = qemu_plugin_tb_vaddr(tb);
    size_t instructions = qemu_plugin_tb_n_insns(tb);
    char *key = g_strdup_printf("%" PRIx64 " %zx", address, instructions);
    g_mutex_lock(&lock);
    Block *block = g_hash_table_lookup(blocks, key);
    if (block) {
        g_free(key);
    } else {
        block = g_new0(Block, 1);
        block->address = address;
        block->instructions = instructions;
        g_hash_table_insert(blocks, key, block);
    }
    g_mutex_unlock(&lock);
    qemu_plugin_register_vcpu_tb_exec_cb(tb, ran, QEMU_PLUGIN_CB_NO_REGS, block);
}

static void ended(qemu_plugin_id_t id, void *data)
{
    GHashTableIter all;
    gpointer block;
    fprintf(output, "entry %" PRIx64 "\n", qemu_plugin_entry_code());
    g_hash_table_iter_init(&all, blocks);
    while (g_hash_table_iter_next(&all, NULL, &block)) {
        Block *it = block;
        fprintf(output, "%" PRIx64 " %zx %" PRIx64 "\n", it->address, it->instructions, it->runs);
    }
    fclose(output);
}

QEMU_PLUGIN_EXPORT int qemu_plugin_install(qemu_plugin_id_t id, const qemu_info_t *info, int argc, char **argv)
{
    if (argc != 1 || !g_str_has_prefix(argv[0], "output=") || !(output = fopen(argv[0] + 7, "w"))) {
        fprintf(stderr, "count: give output=FILE\n");
        return -1;
    }
    blocks = g_hash_table_new(g_str_hash, g_str_equal);
    qemu_plugin_register_vcpu_tb_trans_cb(id, translated);
    qemu_plugin_register_atexit_cb(id, ended, NULL);
    return 0;
}
