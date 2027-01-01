// SPDX-License-Identifier: Apache-2.0
#ifndef RATTLE_MACOS_LINUX_ERROR_H
#define RATTLE_MACOS_LINUX_ERROR_H

#include <errno.h>
#include <stdint.h>

/* Darwin error numbers diverge from Linux even for EAGAIN. Keep the error
   in the guest ABI. Never terminate the process on an unfamiliar errno. */
static int64_t fail(void) {
    switch (errno) {
    case EPERM: case ENOENT: case ESRCH: case EINTR: case EIO: case ENXIO:
    case E2BIG: case ENOEXEC: case EBADF: case ECHILD: case ENOMEM: case EACCES:
    case EFAULT: case ENOTBLK: case EBUSY: case EEXIST: case EXDEV: case ENODEV:
    case ENOTDIR: case EISDIR: case EINVAL: case ENFILE: case EMFILE: case ENOTTY:
    case ETXTBSY: case EFBIG: case ENOSPC: case ESPIPE: case EROFS: case EMLINK:
    case EPIPE: case EDOM: case ERANGE:
        return -errno;
    case EAGAIN: return -11;
    case EDEADLK: return -35;
    case ENAMETOOLONG: return -36;
    case ENOLCK: return -37;
    case ENOSYS: return -38;
    case ENOTEMPTY: return -39;
    case ELOOP: return -40;
    case ENOMSG: return -42;
    case EIDRM: return -43;
    case ENODATA: case ENOATTR: return -61;
    case EPROTO: return -71;
    case EBADMSG: return -74;
    case EOVERFLOW: return -75;
    case EILSEQ: return -84;
    case ENOTSOCK: return -88;
    case EDESTADDRREQ: return -89;
    case EMSGSIZE: return -90;
    case EPROTOTYPE: return -91;
    case ENOPROTOOPT: return -92;
    case EPROTONOSUPPORT: return -93;
    case ESOCKTNOSUPPORT: return -94;
    case ENOTSUP:
#if ENOTSUP != EOPNOTSUPP
    case EOPNOTSUPP:
#endif
        return -95;
    case EPFNOSUPPORT: return -96;
    case EAFNOSUPPORT: return -97;
    case EADDRINUSE: return -98;
    case EADDRNOTAVAIL: return -99;
    case ENETDOWN: return -100;
    case ENETUNREACH: return -101;
    case ENETRESET: return -102;
    case ECONNABORTED: return -103;
    case ECONNRESET: return -104;
    case ENOBUFS: return -105;
    case EISCONN: return -106;
    case ENOTCONN: return -107;
    case ESHUTDOWN: return -108;
    case ETOOMANYREFS: return -109;
    case ETIMEDOUT: return -110;
    case ECONNREFUSED: return -111;
    case EHOSTDOWN: return -112;
    case EHOSTUNREACH: return -113;
    case EALREADY: return -114;
    case EINPROGRESS: return -115;
    case ESTALE: return -116;
    case EDQUOT: return -122;
    case ECANCELED: return -125;
    default: return -5; /* EIO */
    }
}
#endif
