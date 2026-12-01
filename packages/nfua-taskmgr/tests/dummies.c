// Test helper processes. Never used outside the tests.
//   tm-dummies N [busy] [detach]
//                         N idle children named "tm-dummy" (busy: the first one spins a core).
//                         All die with the parent (PR_SET_PDEATHSIG). detach: the parent leaves
//                         the starter's process tree and prints "pid <its pid>".
//   tm-dummies bomb SEC   a tame fork bomb: processes named "tm-bomb" that detach from their
//                         parent (double fork) and keep starting new copies, never more than
//                         60 at a time, and every one of them exits by itself after SEC seconds.
#define _GNU_SOURCE
#include <dirent.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static int count_bombs(void)
{
    int n = 0;
    DIR *d = opendir("/proc");
    struct dirent *e;
    if (!d)
        return 1000;
    while ((e = readdir(d))) {
        char path[300], comm[32] = "";
        FILE *f;
        if (e->d_name[0] < '1' || e->d_name[0] > '9')
            continue;
        snprintf(path, sizeof path, "/proc/%s/comm", e->d_name);
        f = fopen(path, "r");
        if (!f)
            continue;
        if (fgets(comm, sizeof comm, f) && strcmp(comm, "tm-bomb\n") == 0)
            ++n;
        fclose(f);
    }
    closedir(d);
    return n;
}

static void bomb(time_t deadline)
{
    prctl(PR_SET_NAME, "tm-bomb");
    signal(SIGCHLD, SIG_IGN);
    for (;;) {
        if (time(NULL) >= deadline)
            _exit(0);
        if (count_bombs() < 60) {
            pid_t pid = fork();
            if (pid == 0) {
                if (fork() != 0)        // detach: the copy is re-parented, not our child
                    _exit(0);
                setsid();
                continue;               // the grandchild is a new bomb process
            }
        }
        usleep(30000 + (getpid() % 7) * 3000);
    }
}

int main(int argc, char **argv)
{
    if (argc > 2 && strcmp(argv[1], "bomb") == 0) {
        int sec = atoi(argv[2]);
        if (sec < 1 || sec > 60)
            sec = 20;
        if (fork() == 0)
            bomb(time(NULL) + sec);
        printf("ready bomb\n");
        fflush(stdout);
        return 0;
    }
    int n = argc > 1 ? atoi(argv[1]) : 10;
    int busy = 0, detach = 0;
    for (int i = 2; i < argc; ++i) {
        busy |= strcmp(argv[i], "busy") == 0;
        detach |= strcmp(argv[i], "detach") == 0;
    }
    if (detach) {
        // Leave the starter's process tree (so Task Manager shows us as a program of our own).
        // Prints the new parent's PID; it ends by itself after 10 minutes at the latest.
        pid_t pid = fork();
        if (pid > 0) {
            printf("pid %d\n", (int) pid);
            fflush(stdout);
            return 0;
        }
        setsid();
        alarm(600);
        int nul = open("/dev/null", O_RDWR);        // let go of the starter's pipes
        dup2(nul, 0);
        dup2(nul, 1);
        dup2(nul, 2);
    }
    for (int i = 0; i < n; ++i) {
        pid_t pid = fork();
        if (pid == 0) {
            prctl(PR_SET_PDEATHSIG, SIGKILL);
            prctl(PR_SET_NAME, "tm-dummy");
            if (getppid() == 1)
                _exit(0);
            if (busy && i == 0)
                for (;;) { }
            for (;;)
                pause();
        }
        if (pid < 0) {
            perror("fork");
            break;
        }
    }
    printf("ready %d\n", n);
    fflush(stdout);
    for (;;) {
        int st;
        if (wait(&st) < 0)
            pause();
    }
}
