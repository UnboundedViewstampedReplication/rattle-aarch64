// Collects what Linux writes and what the routines make of it, for the same call, as numbers.
#define _GNU_SOURCE
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/eventfd.h>
#include <sys/ipc.h>
#include <sys/sem.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <unistd.h>
#include <dirent.h>

extern char rt_fstat[], rt_semctl_stat[], rt_epoll_wait[], rt_getdents[], rt_poll[];
long call_rt(void *fn, long a0, long a1, long a2, long a3, long a4, long a5);

static void show(const char *name, const unsigned char *b, int n) {
  printf("%s", name);
  for (int i = 0; i < n; i++) printf(" %d", b[i]);
  printf("\n");
}

int main(void) {
  // stat
  int fd = open("/etc/hostname", O_RDONLY);
  unsigned char kernel[128], program[144];
  memset(kernel, 0xAA, sizeof kernel);
  memset(program, 0xBB, sizeof program);
  long r = syscall(SYS_fstat, fd, kernel);
  long q = call_rt(rt_fstat, fd, (long)program, 0, 0, 0, 0);
  if (r != 0 || q != 0) printf("fstat failed %ld %ld\n", r, q);
  show("stat_kernel", kernel, 128);
  show("stat_program", program, 144);

  // semid
  int id = semget(IPC_PRIVATE, 3, IPC_CREAT | 0600);
  unsigned char skernel[88], sprogram[104];
  memset(skernel, 0xAA, sizeof skernel);
  memset(sprogram, 0xBB, sizeof sprogram);
  struct sembuf op = {0, 1, 0};
  semop(id, &op, 1);
  r = syscall(SYS_semctl, id, 0, IPC_STAT, skernel);
  q = call_rt(rt_semctl_stat, id, 0, IPC_STAT, (long)sprogram, 0, 0);
  if (r < 0 || q < 0) printf("semctl failed %ld %ld\n", r, q);
  show("semid_kernel", skernel, 88);
  show("semid_program", sprogram, 104);
  semctl(id, 0, IPC_RMID);

  // epoll: three events
  int ep = epoll_create1(0);
  int efd[3];
  for (int i = 0; i < 3; i++) {
    efd[i] = eventfd(1, 0);
    struct epoll_event ev = {.events = EPOLLIN | (i ? EPOLLOUT : 0), .data.u64 = 0x1122334455667788ul + i * 0x0101010101010101ul};
    epoll_ctl(ep, EPOLL_CTL_ADD, efd[i], &ev);
  }
  unsigned char ekernel[16 * 8], eprogram[12 * 8];
  memset(ekernel, 0xAA, sizeof ekernel);
  memset(eprogram, 0xBB, sizeof eprogram);
  r = syscall(SYS_epoll_pwait, ep, ekernel, 8, 0, 0, 0);
  q = call_rt(rt_epoll_wait, ep, (long)eprogram, 8, 0, 0, 0);
  printf("epoll_count %ld %ld\n", r, q);
  show("epoll_kernel", ekernel, 16 * 8);
  show("epoll_program", eprogram, 12 * 8);

  // getdents
  system("rm -rf /tmp/a64spec && mkdir /tmp/a64spec && touch /tmp/a64spec/a /tmp/a64spec/bb /tmp/a64spec/ccc_longer_name");
  int dfd = open("/tmp/a64spec", O_RDONLY | O_DIRECTORY);
  unsigned char dkernel[512], dprogram[512];
  memset(dkernel, 0, sizeof dkernel);
  memset(dprogram, 0, sizeof dprogram);
  r = syscall(SYS_getdents64, dfd, dkernel, 512);
  lseek(dfd, 0, SEEK_SET);
  q = call_rt(rt_getdents, dfd, (long)dprogram, 512, 0, 0, 0);
  printf("dents_count %ld %ld\n", r, q);
  show("dents_kernel", dkernel, r > 0 ? r : 0);
  show("dents_program", dprogram, q > 0 ? q : 0);
  return 0;
}
