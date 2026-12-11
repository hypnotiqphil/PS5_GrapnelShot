/* (ps5, Grapnel Shot Next) What the console's libc lacks that Longshot 4's Rust (liblongshot_rs.a, built for the PS5 with
   Rust's FreeBSD std: builder/crates/build-compile, Target::Ps5) calls. None is on the game's own path: process spawning,
   backtraces, peer credentials, thread names and memfd are a PC's. Each answers as the call does where it is refused, or
   does it the console's way (a thread's name: pthread_rename_np, the platform's). Checked against the payload SDK's libc,
   libkernel_web, libSceLibcInternal and libSceNet: these are the symbols none of them exports. */
#ifdef __PROSPERO__
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <stddef.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <unistd.h>

int accept4(int s, struct sockaddr *a, socklen_t *l, int flags) {
    const int fd = accept(s, a, l);
    if (fd >= 0 && (flags & SOCK_CLOEXEC)) fcntl(fd, F_SETFD, FD_CLOEXEC);
    if (fd >= 0 && (flags & SOCK_NONBLOCK)) fcntl(fd, F_SETFL, fcntl(fd, F_GETFL) | O_NONBLOCK);
    return fd;
}
struct dl_phdr_info;
int dl_iterate_phdr(int (*cb)(struct dl_phdr_info *, size_t, void *), void *data) {   /* (Rust's backtraces: no frames named) */
    (void)cb, (void)data;
    return 0;
}
int getpeereid(int s, uid_t *u, gid_t *g) {
    (void)s, (void)u, (void)g;
    errno = ENOSYS;
    return -1;
}
int killpg(pid_t pg, int sig) { return kill(-pg, sig); }
int pthread_rename_np(pthread_t t, const char *name);
int pthread_setname_np(pthread_t t, const char *name) { return pthread_rename_np(t, name); }
void *__memcpy_chk(void *dst, const void *src, size_t n, size_t dst_len) {   /* (a fortified copy: past its buffer, stop) */
    if (n > dst_len) __builtin_trap();
    return memcpy(dst, src, n);
}
int memfd_create(const char *name, unsigned flags) {
    (void)name, (void)flags;
    errno = ENOSYS;
    return -1;
}
int pipe2(int fds[2], int flags) {   /* (Rust's process spawning: its pipes, as accept4 above does its flags) */
    if (pipe(fds) != 0) return -1;
    for (int i = 0; i < 2; i++) {
        if (flags & O_CLOEXEC) fcntl(fds[i], F_SETFD, FD_CLOEXEC);
        if (flags & O_NONBLOCK) fcntl(fds[i], F_SETFL, fcntl(fds[i], F_GETFL) | O_NONBLOCK);
    }
    return 0;
}
int setgid(gid_t g) {   /* (Rust's process spawning, in the child: a title has no other group to take) */
    (void)g;
    errno = EPERM;
    return -1;
}
int posix_fadvise(int fd, off_t offset, off_t len, int advice) {   /* (the renderer's program cache, vk_progcache.cpp: advice
                                                                       only, so taken and ignored) */
    (void)fd, (void)offset, (void)len, (void)advice;
    return 0;
}
int posix_spawn_file_actions_addchdir(void *fa, const char *path) {   /* (a title starts no program) */
    (void)fa, (void)path;
    return ENOSYS;
}
int posix_spawn_file_actions_addchdir_np(void *fa, const char *path) {
    (void)fa, (void)path;
    return ENOSYS;
}
#endif
