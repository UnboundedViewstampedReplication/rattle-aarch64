// SPDX-License-Identifier: Apache-2.0
// CAS, LOAD, STORE and SERVICE are the exact .inst words attested in Lower.antt.
#include <asm/unistd.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/auxv.h>
#include <unistd.h>

static unsigned long compare(unsigned long *p, unsigned long old, unsigned long replace) {
    register unsigned long *address asm("x0")=p;
    register unsigned long expected asm("x1")=old, next asm("x2")=replace;
    asm volatile(CAS : "+r"(expected) : "r"(address), "r"(next) : "memory");
    return expected;
}
static unsigned long load(unsigned long *p) {
    register unsigned long *address asm("x0")=p;
    register unsigned long val asm("x1");
    asm volatile(LOAD : "=r"(val) : "r"(address) : "memory");
    return val;
}
static void store(unsigned long *p, unsigned long value) {
    register unsigned long *address asm("x0")=p;
    register unsigned long val asm("x1")=value;
    asm volatile(STORE :: "r"(address), "r"(val) : "memory");
}
static long handoff(long n, long fd, unsigned long *buffer) {
    register long nr asm("x8")=n;
    register long descriptor asm("x0")=fd;
    register unsigned long *p asm("x1")=buffer;
    register long size asm("x2")=sizeof *buffer;
    asm volatile(SERVICE : "+r"(descriptor) : "r"(nr),"r"(p),"r"(size) : "memory");
    return descriptor;
}

int main(void) {
    unsigned long x=0, y=0;
    int ends[2];
    if(pipe(ends)) return 1;
    if(compare(&x,0,13)!=0 || load(&x)!=13) return 2;
    if(compare(&x,17,14)!=13 || load(&x)!=13) return 3;
    if(compare(&x,13,14)!=13 || load(&x)!=14) return 4;
    store(&x,0xfedcba9876543210UL);
    if(handoff(__NR_write,ends[1],&x)!=8 || handoff(__NR_read,ends[0],&y)!=8) return 5;
    if(load(&y)!=0xfedcba9876543210UL) return 6;
    if(handoff(__NR_read,-1,&y)!=-EBADF || load(&y)!=load(&x)) return 7;
    if(close(ends[0]) || close(ends[1])) return 8;
    printf("PASS page=%lu LDAR STLR CBZ-CASAL=hit,miss,hit DMB-SVC-DMB=write,read,EBADF\n",
           getauxval(AT_PAGESZ));
    return 0;
}
