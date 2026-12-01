/*
 * auth_nfua: xsecurelock auth module of the NFUA lock screen.
 *
 * What it is: a headless relay. xsecurelock (the proven core: grabs, full-screen covers, unlock)
 * writes the typed characters to our stdin. We keep the password in locked memory, hand it to
 * xsecurelock's own authproto_pam (unchanged: it runs PAM) with the authproto protocol, and
 * exit with EXACTLY authproto_pam's verdict: 0 only after PAM said yes.
 *
 * What it is not: it draws nothing and decides nothing. The picture is the saver module
 * (saver_nfua), which gets only "dots N", "busy", "wrong", ... over a unix socket and can only
 * ask for "submit", "cancel", "ok" and "layoutnext". The password never leaves this process
 * except into authproto_pam's stdin pipe.
 *
 * Fail-closed:
 *  - any crash / error here = non-zero exit = the screen stays locked (xsecurelock restarts us
 *    on the next key);
 *  - no UI (socket missing, refused, wrong owner) = we exec xsecurelock's stock auth_x11 so the
 *    password can always be typed;
 *  - a UI that is still starting (its pid file "<socket>.pid" names a live lock-UI process, written
 *    by saver_nfua before Python starts) gets a bounded grace (NFUA_LOCK_UI_GRACE ms, default
 *    10000) before that fallback. This is the wake-up case: systemd-sleep freezes the session's
 *    processes while the UI is still starting, and the key that wakes the PC starts us before the
 *    thawed UI listens. Waiting changes nothing about the verdict: xsecurelock keeps the screen
 *    locked the whole time and only our exit 0 after PAM's yes unlocks;
 *  - the UI goes away while we run = exit 1 (still locked; the next key gets auth_x11).
 *
 * Environment (set only by the nfua-lockscreen runner, which clears everything else):
 *   NFUA_LOCK_UI_SOCK   the UI socket
 *   NFUA_LOCK_IDLE      seconds without a key before going back to the lock view (default 60)
 *   NFUA_LOCK_UI_GRACE  ms to wait for a UI that is still starting (default 10000, at most 60000)
 *   XSECURELOCK_AUTHPROTO  authproto executable (default /usr/libexec/xsecurelock/authproto_pam)
 *   NFUA_LOCK_FALLBACK  stock auth module (default /usr/libexec/xsecurelock/auth_x11)
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define PWMAX 256
#define DEF_AUTHPROTO "/usr/libexec/xsecurelock/authproto_pam"
#define DEF_FALLBACK "/usr/libexec/xsecurelock/auth_x11"

static int ui = -1;                 /* UI socket */
static char *pw;                    /* password buffer (mlocked page) */
static size_t pwlen;
static int idle_ms = 60000;
static int grace_ms = 10000;        /* a UI that is still starting gets this long */
static int fresh = 1;               /* the key that woke us only lifts the curtain if it is not text */

static void wipe(void) {
  if (pw) explicit_bzero(pw, PWMAX + 1);
  pwlen = 0;
}

static void die(int code) {
  wipe();
  _exit(code);
}

static long now_ms(void) {
  struct timespec t;
  clock_gettime(CLOCK_MONOTONIC, &t);
  return t.tv_sec * 1000L + t.tv_nsec / 1000000L;
}

static void say(const char *fmt, ...) {
  char buf[600];
  va_list ap;
  va_start(ap, fmt);
  int n = vsnprintf(buf, sizeof buf - 1, fmt, ap);
  va_end(ap);
  if (n < 0) return;
  if (n > (int)sizeof buf - 2) n = sizeof buf - 2;
  buf[n++] = '\n';
  if (ui >= 0 && send(ui, buf, n, MSG_NOSIGNAL) != n) die(1);   /* UI gone: stay locked */
}

static void fallback(void) {
  const char *fb = getenv("NFUA_LOCK_FALLBACK");
  if (!fb || !*fb) fb = DEF_FALLBACK;
  fprintf(stderr, "auth_nfua: no lock-screen UI, using %s\n", fb);
  if (ui >= 0) close(ui);
  wipe();
  /* drop what is already typed (the key that woke us): the stock prompt starts empty */
  int fl = fcntl(0, F_GETFL);
  if (fl >= 0 && fcntl(0, F_SETFL, fl | O_NONBLOCK) == 0) {
    char junk[256];
    while (read(0, junk, sizeof junk) > 0) {}
    explicit_bzero(junk, sizeof junk);
    fcntl(0, F_SETFL, fl);
  }
  char *argv[] = {"auth_x11", NULL};
  execv(fb, argv);
  fprintf(stderr, "auth_nfua: cannot start %s: %s\n", fb, strerror(errno));
  _exit(1);
}

/* 1 when "<socket>.pid" names a live process of ours that is the lock UI (saver_nfua, which execs
   lockui.py with the same pid) and is not a zombie: the UI exists but does not listen yet (still
   starting, or frozen by the sleep and not yet running again). Anything else (no file, a dead or
   foreign pid, a stale file of an earlier UI) = 0: the fallback comes as before. */
static int ui_starting(const char *sock) {
  char path[sizeof(((struct sockaddr_un *)0)->sun_path) + 8], buf[4096];
  if (snprintf(path, sizeof path, "%s.pid", sock) >= (int)sizeof path) return 0;
  int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
  if (fd < 0) return 0;
  struct stat st;
  ssize_t n = -1;
  if (fstat(fd, &st) == 0 && S_ISREG(st.st_mode) && st.st_uid == getuid()) n = read(fd, buf, 31);
  close(fd);
  if (n <= 0) return 0;
  buf[n] = 0;
  char *end;
  long pid = strtol(buf, &end, 10);
  if (pid <= 1 || pid > 0x3fffffff || (*end && *end != '\n')) return 0;
  snprintf(path, sizeof path, "/proc/%ld/stat", pid);
  fd = open(path, O_RDONLY | O_CLOEXEC);
  if (fd < 0) return 0;
  n = read(fd, buf, sizeof buf - 1);
  close(fd);
  if (n <= 0) return 0;
  buf[n] = 0;
  char *rp = strrchr(buf, ')');               /* "pid (comm) S ...": the state after the last ')' */
  if (!rp || rp[1] != ' ' || rp[2] == 'Z' || rp[2] == 'X') return 0;
  snprintf(path, sizeof path, "/proc/%ld/status", pid);
  fd = open(path, O_RDONLY | O_CLOEXEC);
  if (fd < 0) return 0;
  n = read(fd, buf, sizeof buf - 1);
  close(fd);
  if (n <= 0) return 0;
  buf[n] = 0;
  char *uid = strstr(buf, "\nUid:");
  if (!uid || strtol(uid + 5, NULL, 10) != (long)getuid()) return 0;
  snprintf(path, sizeof path, "/proc/%ld/cmdline", pid);
  fd = open(path, O_RDONLY | O_CLOEXEC);
  if (fd < 0) return 0;
  n = read(fd, buf, sizeof buf - 1);
  close(fd);
  if (n <= 0) return 0;
  for (ssize_t i = 0; i < n; i++)
    if (!buf[i]) buf[i] = ' ';
  buf[n] = 0;
  return strstr(buf, "lockui.py") != NULL || strstr(buf, "saver_nfua") != NULL;
}

static void connect_ui(void) {
  const char *path = getenv("NFUA_LOCK_UI_SOCK");
  struct sockaddr_un a = {.sun_family = AF_UNIX};
  if (!path || strlen(path) >= sizeof a.sun_path) fallback();
  strcpy(a.sun_path, path);
  long start = now_ms(), until = start + 300;
  for (;;) {
    ui = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (ui < 0) fallback();
    if (connect(ui, (struct sockaddr *)&a, sizeof a) == 0) break;
    close(ui);
    ui = -1;
    long t = now_ms();
    /* past the short wait: only a UI that is still starting is waited for, and only boundedly */
    if (t > until && (t - start > grace_ms || !ui_starting(path))) fallback();
    usleep(20000);
  }
  struct ucred cr;
  socklen_t l = sizeof cr;
  if (getsockopt(ui, SOL_SOCKET, SO_PEERCRED, &cr, &l) != 0 || cr.uid != getuid()) fallback();
  say("hello %d", (int)getpid());
}

/* ---------------------------------------------------------------- authproto packets */
static int write_all(int fd, const char *b, size_t n) {
  while (n) {
    ssize_t w = write(fd, b, n);
    if (w < 0 && errno == EINTR) continue;
    if (w <= 0) return -1;
    b += w;
    n -= w;
  }
  return 0;
}

static int send_packet(int fd, char type, const char *msg, size_t len) {
  char head[32];
  int n = snprintf(head, sizeof head, "%c %zu\n", type, len);
  if (write_all(fd, head, n) || write_all(fd, msg, len) || write_all(fd, "\n", 1)) return -1;
  return 0;
}

static int read_byte(int fd) {
  unsigned char c;
  for (;;) {
    ssize_t r = read(fd, &c, 1);
    if (r == 1) return c;
    if (r < 0 && errno == EINTR) continue;
    return -1;
  }
}

/* returns packet type, 0 at EOF; message (truncated, text only) in msg */
static int read_packet(int fd, char *msg, size_t cap) {
  int t = read_byte(fd);
  if (t < 0) return 0;
  if (read_byte(fd) != ' ') return 0;
  size_t len = 0;
  int c;
  while ((c = read_byte(fd)) >= '0' && c <= '9') {
    len = len * 10 + (c - '0');
    if (len > 0xffff) return 0;
  }
  if (c != '\n') return 0;
  size_t k = 0;
  for (size_t i = 0; i < len; i++) {
    c = read_byte(fd);
    if (c < 0) return 0;
    if (k + 1 < cap) msg[k++] = (c == '\n' || c < 0x20) ? ' ' : c;
  }
  msg[k] = 0;
  if (read_byte(fd) != '\n') return 0;
  return t;
}

/* ---------------------------------------------------------------- typing */
static size_t chars(void) {           /* UTF-8 characters typed (for the dots) */
  size_t n = 0;
  for (size_t i = 0; i < pwlen; i++)
    if (((unsigned char)pw[i] & 0xc0) != 0x80) n++;
  return n;
}

static void backspace(void) {
  while (pwlen > 0) {
    unsigned char c = pw[--pwlen];
    pw[pwlen] = 0;
    if ((c & 0xc0) != 0x80) break;
  }
}

/* "dots N" goes to the UI only when the character count changes: one message per typed
   character (not per UTF-8 byte), always in the order the keys came. */
static size_t shown;                  /* the count the UI shows now */

static void show_dots(void) {
  size_t n = chars();
  if (n != shown) {
    shown = n;
    say("dots %zu", n);
  }
}

enum { SUBMIT = 1, CANCEL = 2, OK_PRESSED = 3 };

/* Read one UI line (non-blocking-ish: the socket said readable). Returns the action or 0. */
static int ui_line(void) {
  static char buf[256];
  static size_t have;
  ssize_t r = recv(ui, buf + have, sizeof buf - 1 - have, 0);
  if (r <= 0) die(1);                  /* UI gone: stay locked */
  have += r;
  int act = 0;
  char *nl;
  while ((nl = memchr(buf, '\n', have))) {
    *nl = 0;
    if (!strcmp(buf, "submit")) act = SUBMIT;
    else if (!strcmp(buf, "cancel")) act = CANCEL;
    else if (!strcmp(buf, "ok")) act = OK_PRESSED;
    size_t used = nl + 1 - buf;
    memmove(buf, nl + 1, have - used);
    have -= used;
  }
  if (have == sizeof buf - 1) have = 0;   /* nonsense line: drop */
  return act;
}

/* mode 0: typing the password; mode 1: "wrong password" shown, waiting for OK */
static int wait_input(int mode) {
  long last = now_ms();
  for (;;) {
    struct pollfd fds[2] = {{0, POLLIN, 0}, {ui, POLLIN, 0}};
    int left = idle_ms - (int)(now_ms() - last);
    if (left <= 0) return CANCEL;      /* idle: back to the lock view */
    int r = poll(fds, 2, left);
    if (r < 0 && errno == EINTR) continue;
    if (r < 0) die(1);
    if (fds[1].revents) {
      int a = ui_line();
      if (a == CANCEL) return CANCEL;
      if (mode == 0 && a == SUBMIT && pwlen) return SUBMIT;
      if (mode == 1 && (a == OK_PRESSED || a == SUBMIT)) return OK_PRESSED;
    }
    if (!fds[0].revents) continue;
    unsigned char c;
    ssize_t n = read(0, &c, 1);
    if (n < 0 && errno == EINTR) continue;
    if (n <= 0) return CANCEL;           /* xsecurelock closed our stdin */
    last = now_ms();
    int was_fresh = fresh;
    fresh = 0;
    if (mode == 1) {
      if (c == '\r' || c == '\n' || c == ' ' || c == '\033') return OK_PRESSED;
      continue;
    }
    switch (c) {
      case '\r': case '\n':
        if (was_fresh) break;
        if (pwlen) return SUBMIT;
        break;
      case '\033':
        if (was_fresh) break;
        return CANCEL;
      case '\b': case 0x7f:
        backspace();
        show_dots();
        break;
      case 0x01: case 0x15:            /* Ctrl-A, Ctrl-U, Ctrl-Backspace: clear */
        wipe();
        show_dots();
        break;
      case 0x13:                       /* Ctrl-S / Ctrl-Tab: next keyboard layout */
        say("layoutnext");
        break;
      case ' ':
        if (was_fresh) break;          /* Space on the lock view only lifts it */
        /* fall through */
      default:
        if (c < 0x20) break;
        if (pwlen >= PWMAX) break;     /* too long: ignore further keys */
        pw[pwlen++] = c;
        show_dots();
    }
  }
}

/* ---------------------------------------------------------------- one PAM attempt */
static int attempt(void) {
  const char *proto = getenv("XSECURELOCK_AUTHPROTO");
  if (!proto || !*proto) proto = DEF_AUTHPROTO;
  int to_child[2], from_child[2];
  if (pipe2(to_child, O_CLOEXEC) || pipe2(from_child, O_CLOEXEC)) die(1);
  pid_t pid = fork();
  if (pid < 0) die(1);
  if (pid == 0) {
    dup2(to_child[0], 0);
    dup2(from_child[1], 1);
    char *argv[] = {"authproto_pam", NULL};
    execv(proto, argv);
    _exit(1);
  }
  close(to_child[0]);
  close(from_child[1]);
  int out = to_child[1], in = from_child[0];
  char msg[512];
  int result = 1, cancelled = 0, submitted = 0;
  for (;;) {
    int t = read_packet(in, msg, sizeof msg);
    if (t == 0) break;
    if (t == 'i') say("info %s", msg);
    else if (t == 'e') say("error %s", msg);
    else if (t == 'P' || t == 'U') {
      if (t == 'U') {                  /* PAM asks for a visible answer (user name): not ours */
        send_packet(out, 'x', "", 0);
        continue;
      }
      if (submitted) {                 /* PAM asks again in the same attempt: that was wrong */
        say("wrong");
        if (wait_input(1) == CANCEL) {
          cancelled = 1;
          send_packet(out, 'x', "", 0);
          continue;
        }
        say("again");
      }
      say("prompt");
      shown = chars();                 /* 0 here: the UI shows an empty box after prompt / again */
      int a = wait_input(0);
      if (a == SUBMIT) {
        say("busy");
        submitted = 1;
        int bad = send_packet(out, 'p', pw, pwlen);
        wipe();
        if (bad) break;
      } else {
        cancelled = 1;
        wipe();
        send_packet(out, 'x', "", 0);
      }
    } else break;                       /* unknown packet: give up (stay locked) */
  }
  close(out);
  close(in);
  int st = -1;
  pid_t wr;
  do {
    wr = waitpid(pid, &st, 0);
  } while (wr < 0 && errno == EINTR);
  if (wr == pid && WIFEXITED(st) && WEXITSTATUS(st) == 0 && !cancelled) result = 0;
  if (cancelled) return -1;
  return result;
}

int main(void) {
  prctl(PR_SET_DUMPABLE, 0);          /* no core dumps, no ptrace by same-uid processes */
  signal(SIGPIPE, SIG_IGN);
  pw = mmap(NULL, 4096, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
  if (pw == MAP_FAILED) _exit(1);
  mlock(pw, 4096);
  madvise(pw, 4096, MADV_DONTDUMP);
  const char *idle = getenv("NFUA_LOCK_IDLE");
  if (idle && atoi(idle) > 0) idle_ms = atoi(idle) * 1000;
  const char *grace = getenv("NFUA_LOCK_UI_GRACE");
  if (grace && *grace) {
    long g = strtol(grace, NULL, 10);
    grace_ms = g < 0 ? 0 : g > 60000 ? 60000 : (int)g;
  }
  connect_ui();
  for (;;) {
    int r = attempt();
    if (r == 0) {
      say("unlocked");
      die(0);                           /* the ONE way to exit 0: authproto_pam said yes */
    }
    if (r < 0) {
      say("cancel");
      die(1);
    }
    say("wrong");
    if (wait_input(1) == CANCEL) {
      say("cancel");
      die(1);
    }
    say("again");
  }
}
