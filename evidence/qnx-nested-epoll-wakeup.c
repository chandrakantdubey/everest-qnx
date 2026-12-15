#include <sys/epoll.h>
#include <sys/eventfd.h>
#include <pthread.h>
#include <stdio.h>
#include <stdint.h>
#include <time.h>
#include <unistd.h>
static int efd;
static void* writer(void* arg) { (void)arg; sleep(1); uint64_t one = 1; write(efd, &one, sizeof one); return NULL; }
static double now(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec / 1e9; }
int main(void) {
    setvbuf(stdout, NULL, _IONBF, 0);
    int inner = epoll_create1(0), outer = epoll_create1(0);
    efd = eventfd(0, EFD_NONBLOCK);
    struct epoll_event e = {.events = EPOLLIN, .data.fd = efd};
    epoll_ctl(inner, EPOLL_CTL_ADD, efd, &e);
    struct epoll_event o = {.events = EPOLLIN, .data.fd = inner};
    epoll_ctl(outer, EPOLL_CTL_ADD, inner, &o);
    pthread_t t; pthread_create(&t, NULL, writer, NULL);
    struct epoll_event got[2];
    double t0 = now();
    int n = epoll_wait(outer, got, 2, 3000);
    printf("outer epoll_wait(3000ms) with inner becoming ready after 1s: %d after %.2fs\n", n, now() - t0);
    pthread_join(t, NULL);
    return 0;
}
