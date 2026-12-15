#include <sys/epoll.h>
#include <sys/eventfd.h>
#include <poll.h>
#include <stdio.h>
#include <stdint.h>
#include <unistd.h>
int main(void) { setvbuf(stdout, NULL, _IONBF, 0);
    int inner = epoll_create1(0), outer = epoll_create1(0);
    int efd = eventfd(0, EFD_NONBLOCK);
    struct epoll_event e = {.events = EPOLLIN, .data.fd = efd};
    epoll_ctl(inner, EPOLL_CTL_ADD, efd, &e);
    struct epoll_event o = {.events = EPOLLIN, .data.fd = inner};
    epoll_ctl(outer, EPOLL_CTL_ADD, inner, &o);
    struct epoll_event got[2];
    printf("idle: outer epoll_wait(500ms) = %d", epoll_wait(outer, got, 2, 500));
    printf(" events=0x%x\n", got[0].events);
    printf("idle: inner epoll_wait(500ms) = %d\n", epoll_wait(inner, got, 2, 500));
    uint64_t one = 1, v; write(efd, &one, sizeof one);
    printf("ready: outer = %d, inner = %d\n", epoll_wait(outer, got, 2, 500), epoll_wait(inner, got, 2, 500));
    read(efd, &v, sizeof v);
    printf("drained: outer epoll_wait(500ms) = %d", epoll_wait(outer, got, 2, 500));
    printf(" events=0x%x; inner = %d\n", got[0].events, epoll_wait(inner, got, 2, 500));
    return 0;
}
