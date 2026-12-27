// SPDX-License-Identifier: Apache-2.0
// Freestanding AArch64 harness. Rattle's rt_start / rt_spawn / rt_wait /
// rt_wake own the thread stacks and synchronization syscalls.
#include <stdatomic.h>
#include <stdint.h>
#include <asm/unistd.h>
#include <asm/resource.h>
#include <linux/mman.h>
#include <errno.h>

extern char thread_desc[], rt_spawn[], rt_wait[], rt_wake[];
extern unsigned long rt_input_bounds[];
extern long call_rt(void *, long, long, long, long, long, long);

static long system_call(long nr, long a, long b, long c, long d, long e, long f) {
    register long n asm("x8") = nr;
    register long p asm("x0") = a, q asm("x1") = b, r asm("x2") = c;
    register long s asm("x3") = d, t asm("x4") = e, u asm("x5") = f;
    asm volatile("svc 0" : "+r"(p) : "r"(n),"r"(q),"r"(r),"r"(s),"r"(t),"r"(u) : "memory");
    return p;
}
static void say(const char *s) {
    long n = 0;
    while (s[n]) n++;
    system_call(__NR_write,1,(long)s,n,0,0,0);
}
static void number(const char *label, unsigned long x) {
    char buf[24], *p = buf + sizeof(buf);
    *--p=0;
    do { *--p='0'+x%10; x/=10; } while(x);
    say(label);
    say(p);
}
#define REQUIRE(test) do { if (!(test)) { say("FAIL " #test "\n"); \
    system_call(__NR_exit_group, 2,0,0,0,0,0); __builtin_unreachable(); } } while(0)

static unsigned long now(void) {
    unsigned long ts[2];
    REQUIRE(system_call(__NR_clock_gettime,1,(long)ts,0,0,0,0)==0);
    return ts[0]*1000000000UL+ts[1];
}
static void pause_ms(unsigned ms) {
    long ts[] = {0, ms*1000000L};
    REQUIRE(system_call(__NR_nanosleep,(long)ts,0,0,0,0,0)==0);
}
static long wait_for(atomic_uint *p, unsigned expected, long ns) {
    return call_rt(rt_wait,(long)p,expected,1,ns,0,0);
}
static long wake(atomic_uint *p, unsigned count) {
    long n=call_rt(rt_wake,(long)p,count,0,0,0,0);
    REQUIRE(n>=0);
    return n;
}
static void arrive(atomic_uint *p) {
    atomic_fetch_add(p,1);
    wake(p,1);
}
static void until(atomic_uint *p, unsigned goal) {
    long stop=now()+12000000000L;
    for (;;) {
        unsigned n=atomic_load(p);
        if(n==goal) return;
        REQUIRE(n<goal && now()<(unsigned long)stop);
        long rc=wait_for(p,n,50000000);
        REQUIRE(rc==0 || rc==-EAGAIN || rc==-ETIMEDOUT);
    }
}
enum { N=40, K=1024, M=K*K, BATCH=24 };
static atomic_uint ready, gate, locked, queued, finished, missed;
static atomic_uint seq, cas_count, taken[N*BATCH];
static unsigned protected_count, message;
static char mode;
static unsigned long depths[N], limits[N];

static void race(void) {
    unsigned long local=0;
    arrive(&ready);
    while (!atomic_load_explicit(&gate,memory_order_acquire)) {
        long rc=wait_for(&gate,0,mode=='m'?800000000L:10000000000L);
        if(rc==-ETIMEDOUT) { atomic_fetch_add(&missed,1); break; }
        REQUIRE(rc==0 || rc==-EAGAIN);
    }
    REQUIRE(atomic_load(&gate)==1 && message==0x1729);
    if(mode=='c') return;
    arrive(&queued);
    for(unsigned i=0;i<BATCH;i++) {
        unsigned ticket=atomic_fetch_add(&seq,1);
        REQUIRE(ticket<N*BATCH && atomic_exchange(taken+ticket,1)==0);
        // Impossible expected value forces the failure edge, including
        // replacement of the operand with the currently observed word.
        unsigned old=~0u;
        REQUIRE(!atomic_compare_exchange_strong(&cas_count,&old,~0u));
        REQUIRE(old<N*BATCH);
        while (!atomic_compare_exchange_strong(&cas_count,&old,old+1)) {}
        while (atomic_exchange(&locked,1)) {
            long rc=wait_for(&locked,1,5000000000L);
            REQUIRE(rc==0 || rc==-EAGAIN);
        }
        local+=++protected_count;
        atomic_store_explicit(&locked,0,memory_order_release);
        wake(&locked,1);
    }
    REQUIRE(local>=BATCH);
}
static inline unsigned long sp(void) {
    unsigned long p;
    asm volatile("mov %0,sp":"=r"(p));
    return p;
}
__attribute__((noinline)) static unsigned deep(unsigned id, unsigned long low, unsigned long start) {
    volatile unsigned char pad[512];
    unsigned long here=sp();
    REQUIRE(here>=low+8*K && here<=start);
    pad[0]=id;
    pad[511]=id+1;
    unsigned n=0;
    if (here>low+11*K) n=deep(id,low,start);
    else {
        depths[id]=start-here;
        limits[id]=here-low;
        race();
    }
    REQUIRE(pad[0]==id && pad[511]==id+1);
    return n+1;
}
void c_thread(long id, char *locals, unsigned long offset, unsigned long low) {
    (void)offset;
    REQUIRE(id>=0 && id<N && !(sp()&15) && sp()>low);
    *(volatile uint32_t *)locals=0x5ea000u+id;
    if(mode=='c') race();
    else REQUIRE(deep(id,low,sp())>400);
    REQUIRE(*(volatile uint32_t *)locals==0x5ea000u+id);
    arrive(&finished);
}

static long start(unsigned id, unsigned long size) {
    return call_rt(rt_spawn,(long)thread_desc,id,size,0,0,0);
}
static void limit(unsigned resource, long n) {
    long values[]={n,n};
    REQUIRE(system_call(__NR_prlimit64,0,resource,(long)values,0,0,0)==0);
}
// A successful 32 MiB probe must be writable and releasable.
static int probe(void) {
    long p=system_call(__NR_mmap,0,32*M,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANONYMOUS,-1,0);
    if (p==-ENOMEM) return 0;
    REQUIRE(p>0);
    volatile unsigned char *ptr=(void *)p;
    for(long i=0;i<32*M;i+=4096) ptr[i]=0x71;
    for(long i=0;i<32*M;i+=4096) REQUIRE(ptr[i]==0x71);
    REQUIRE(system_call(__NR_munmap,p,32*M,0,0,0,0)==0);
    return 1;
}
static void round_of_workers(unsigned index) {
    unsigned n=0;
    unsigned long size=mode=='c'?2*M:(index?320*K:512*K);
    ready=gate=finished=queued=missed=seq=cas_count=0;
    locked=1;
    message=protected_count=0;
    for(unsigned i=0;i<N*BATCH;i++) taken[i]=0;
    while(n<N && start(n,size)==1) n++;
    if (mode=='c') {
        REQUIRE(n>0 && n<N);
        REQUIRE(!probe());
        number(" workers=",n);
        say(" refused=1 half_before=unavailable");
    } else REQUIRE(n==N);
    until(&ready,n);
    // Give the workers time to enter FUTEX_WAIT. Its returned wake count
    // distinguishes real kernel waits from user-space fast paths.
    pause_ms(30);
    message=0x1729;
    atomic_store_explicit(&gate,1,memory_order_release);
    long released=0;
    if(mode!='m' || !index) {
        released=wake(&gate,N);
        REQUIRE(released>0);
    }
    if(mode!='c') {
        until(&queued,n);
        locked=0;
        wake(&locked,1);
    }
    until(&finished,n);
    if(mode=='c') {
        for(int i=0;i<100 && !probe();i++) pause_ms(5);
        REQUIRE(probe());
        say(" half_after=reused\n");
    } else {
        REQUIRE(seq==N*BATCH && cas_count==seq && protected_count==seq);
        unsigned long min=size;
        for(unsigned i=0;i<N;i++) {
            REQUIRE(limits[i]>=8*K && limits[i]<=11*K);
            if(depths[i]<min) min=depths[i];
        }
        number(" workers=",n);
        number(" stack=",size);
        number(" min_used=",min);
        number(" woke=",released);
        number(" gate_timeouts=",missed);
        number(" tickets=",seq);
        number(" CAS_success=",cas_count);
        number(" CAS_failure_at_least=",seq);
        number(" lock_count=",protected_count);
        say(" forbidden=0\n");
    }
}
long c_main(void) {
    const char **argv=(const char **)rt_input_bounds[3];
    REQUIRE(argv[1] && !argv[2]);
    mode=argv[1][0];
    unsigned long *aux=(unsigned long *)rt_input_bounds[5];
    while (*aux && *aux!=6) aux+=2;
    REQUIRE(*aux==6 && (aux[1]==4096 || aux[1]==65536));
    number("AT_PAGESZ=",aux[1]);
    say(" mode=");
    say(argv[1]);
    say("\n");
    if(mode=='c' || mode=='d') {
        limit(RLIMIT_AS,64*M);
        REQUIRE(probe());
        if(mode=='d') {
            // Refuse clone after the runtime has acquired a stack mapping.
            // In an initramfs the process starts as root, exempt from NPROC.
            if(!system_call(__NR_getuid,0,0,0,0,0,0))
                REQUIRE(system_call(__NR_setuid,65534,0,0,0,0,0)==0);
            limit(RLIMIT_NPROC,0);
            for(unsigned r=0;r<3;r++) {
                for(unsigned i=0;i<64;i++) REQUIRE(!start(0,2*M));
                REQUIRE(probe());
                say(" clone_refused=64 half_after=reused\n");
            }
        } else for(unsigned r=0;r<3;r++) round_of_workers(r);
    } else if(mode=='t') {
        unsigned long begin=now();
        REQUIRE(wait_for(&gate,0,1200000000)==-ETIMEDOUT);
        REQUIRE(now()-begin>=1200000000);
        say(" timed_wait_ns>=1200000000\n");
    } else {
        REQUIRE(mode=='w' || mode=='m');
        round_of_workers(0);
        REQUIRE(!missed);
        round_of_workers(1);
        if(mode=='m' && missed) return 42;
        REQUIRE(mode=='w' && !missed);
    }
    return 0;
}
