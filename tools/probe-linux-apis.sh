#!/bin/sh
# Compile-probe on a QNX 8.0 target: does each Linux API that EVerest uses compile here?
# Run on the guest after `apk add qnx-fd-notify-dev`:  scripts/run-qsti.sh scp tools/probe-linux-apis.sh qnx:/tmp/ && scripts/run-qsti.sh ssh "sh /tmp/probe-linux-apis.sh"
mkdir -p /tmp/probe && cd /tmp/probe || exit 1
probe() {  # name, includes, body
  printf '%s\n' "$2" > p.cpp
  printf 'int main(){ %s ; return 0; }\n' "$3" >> p.cpp
  if g++ -std=c++17 -fsyntax-only p.cpp >err.txt 2>&1; then echo "OK      $1"
  else echo "MISSING $1  ($(grep -m1 -E 'error' err.txt | sed 's/.*error: //' | cut -c1-70))"; fi
}
probe "epoll_create1/epoll_ctl/epoll_wait" '#include <sys/epoll.h>' 'int e=epoll_create1(EPOLL_CLOEXEC); epoll_event ev{}; epoll_ctl(e,EPOLL_CTL_ADD,0,&ev); epoll_wait(e,&ev,1,0)'
probe "EPOLLIN|OUT|ERR|HUP|PRI" '#include <sys/epoll.h>' 'unsigned x=EPOLLIN|EPOLLOUT|EPOLLERR|EPOLLHUP|EPOLLPRI; (void)x'
probe "EPOLLRDHUP" '#include <sys/epoll.h>' 'unsigned x=EPOLLRDHUP; (void)x'
probe "EPOLLET" '#include <sys/epoll.h>' 'unsigned x=EPOLLET; (void)x'
probe "EPOLLONESHOT" '#include <sys/epoll.h>' 'unsigned x=EPOLLONESHOT; (void)x'
probe "eventfd/eventfd_read/write + EFD_*" '#include <sys/eventfd.h>' 'int f=eventfd(0,EFD_NONBLOCK|EFD_CLOEXEC|EFD_SEMAPHORE); eventfd_t v; eventfd_read(f,&v); eventfd_write(f,1)'
probe "timerfd_create/settime + TFD_NONBLOCK" '#include <sys/timerfd.h>' 'int f=timerfd_create(CLOCK_MONOTONIC,TFD_NONBLOCK); itimerspec t{}; timerfd_settime(f,0,&t,nullptr)'
probe "signalfd" '#include <sys/signalfd.h>
#include <signal.h>' 'sigset_t m; sigemptyset(&m); signalfd(-1,&m,0)'
probe "<sys/prctl.h> prctl(PR_SET_NAME)" '#include <sys/prctl.h>' 'prctl(PR_SET_NAME,"x")'
probe "PR_SET_PDEATHSIG" '#include <sys/prctl.h>' 'prctl(PR_SET_PDEATHSIG,9)'
probe "pthread_setname_np" '#include <pthread.h>' 'pthread_setname_np(pthread_self(),"x")'
probe "pipe2 + O_DIRECT" '#include <unistd.h>
#include <fcntl.h>' 'int p[2]; pipe2(p,O_CLOEXEC|O_DIRECT)'
probe "pipe2 (no O_DIRECT)" '#include <unistd.h>
#include <fcntl.h>' 'int p[2]; pipe2(p,O_CLOEXEC)'
probe "accept4" '#include <sys/socket.h>' 'accept4(0,nullptr,nullptr,SOCK_CLOEXEC|SOCK_NONBLOCK)'
probe "SOCK_NONBLOCK|SOCK_CLOEXEC" '#include <sys/socket.h>' 'int s=socket(AF_INET,SOCK_STREAM|SOCK_NONBLOCK|SOCK_CLOEXEC,0); (void)s'
probe "MSG_NOSIGNAL" '#include <sys/socket.h>' 'int f=MSG_NOSIGNAL; (void)f'
probe "CLOCK_BOOTTIME" '#include <time.h>' 'clockid_t c=CLOCK_BOOTTIME; (void)c'
probe "CLOCK_MONOTONIC_COARSE" '#include <time.h>' 'clockid_t c=CLOCK_MONOTONIC_COARSE; (void)c'
probe "<sys/syscall.h> SYS_capget" '#include <sys/syscall.h>' 'long x=SYS_capget; (void)x'
probe "<linux/capability.h>" '#include <linux/capability.h>' ''
probe "<linux/can.h>" '#include <linux/can.h>' ''
probe "<linux/netlink.h>" '#include <linux/netlink.h>' ''
probe "<linux/if_packet.h>" '#include <linux/if_packet.h>' ''
probe "<linux/if_tun.h>" '#include <linux/if_tun.h>' ''
probe "AF_PACKET" '#include <sys/socket.h>' 'int a=AF_PACKET; (void)a'
probe "AF_NETLINK" '#include <sys/socket.h>' 'int a=AF_NETLINK; (void)a'
probe "AF_CAN" '#include <sys/socket.h>' 'int a=AF_CAN; (void)a'
probe "SIOCGIFFLAGS" '#include <sys/ioctl.h>
#include <net/if.h>' 'int a=SIOCGIFFLAGS; (void)a'
probe "SIOCGIFHWADDR" '#include <sys/ioctl.h>
#include <net/if.h>' 'int a=SIOCGIFHWADDR; (void)a'
probe "SIOCGIFINDEX" '#include <sys/ioctl.h>
#include <net/if.h>' 'int a=SIOCGIFINDEX; (void)a'
probe "<execinfo.h> backtrace" '#include <execinfo.h>' 'void* b[4]; backtrace(b,4)'
probe "<sys/sysinfo.h>" '#include <sys/sysinfo.h>' ''
probe "posix_spawn" '#include <spawn.h>' 'posix_spawn(nullptr,"",nullptr,nullptr,nullptr,nullptr)'
