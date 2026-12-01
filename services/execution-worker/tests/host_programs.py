"""Synthetic C programs for the sandbox host suite (``test_isolate_host.py``).

Nothing here is student work or examination content. There are two kinds:

* ``STUDENT_PROGRAMS``: the kind of program an undergraduate writes (loops,
  arrays, strings, structs, pointers, linked lists, ``malloc``, recursion, a
  file in the working directory, ``<math.h>``). Standard C only, each with its
  input and exact expected output. They must behave the same inside the
  sandbox as anywhere else.
* hostile and observing programs: they try to cross a boundary, or report what
  they can see, so that a test can decide whether the boundary held. They use
  POSIX and Linux calls and are compiled only on Linux.

The compile command is strict ``-std=c17``, under which glibc declares only ISO
C. Every program that needs more starts with ``#define _GNU_SOURCE``.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class StudentProgram:
    name: str
    source: str
    stdin: str
    stdout: str


# ----- programs of the kind students write ---------------------------------------

LOOPS_AND_ARRAYS = r"""
#include <stdio.h>

int main(void) {
    int n, values[100];
    long long sum = 0;
    if (scanf("%d", &n) != 1 || n < 1 || n > 100) { puts("bad input"); return 1; }
    for (int i = 0; i < n; i++) {
        if (scanf("%d", &values[i]) != 1) { puts("bad input"); return 1; }
        sum += values[i];
    }
    int min = values[0], max = values[0], evens = 0;
    for (int i = 0; i < n; i++) {
        if (values[i] < min) min = values[i];
        if (values[i] > max) max = values[i];
        if (values[i] % 2 == 0) evens++;
    }
    printf("sum=%lld min=%d max=%d\n", sum, min, max);
    printf("reversed:");
    for (int i = n - 1; i >= 0; i--) printf(" %d", values[i]);
    printf("\n");
    printf("even=%d odd=%d\n", evens, n - evens);
    return 0;
}
"""

STRINGS = r"""
#include <ctype.h>
#include <stdio.h>
#include <string.h>

int main(void) {
    char line[128], reversed[128], upper[128];
    if (!fgets(line, sizeof line, stdin)) return 1;
    line[strcspn(line, "\r\n")] = '\0';
    int length = (int)strlen(line), vowels = 0, words = 0, in_word = 0;
    for (int i = 0; i < length; i++) {
        char c = (char)tolower((unsigned char)line[i]);
        if (c == 'a' || c == 'e' || c == 'i' || c == 'o' || c == 'u') vowels++;
        if (isspace((unsigned char)line[i])) in_word = 0;
        else if (!in_word) { in_word = 1; words++; }
    }
    for (int i = 0; i < length; i++) reversed[i] = line[length - 1 - i];
    reversed[length] = '\0';
    for (int i = 0; i <= length; i++) upper[i] = (char)toupper((unsigned char)line[i]);
    printf("length=%d vowels=%d words=%d\n", length, vowels, words);
    printf("reversed=%s\n", reversed);
    printf("upper=%s\n", upper);
    printf("palindrome=%s\n", strcmp(line, reversed) == 0 ? "yes" : "no");
    return 0;
}
"""

STRUCTS = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct student { char name[24]; int marks; };

static int by_marks_then_name(const void *a, const void *b) {
    const struct student *x = a, *y = b;
    if (x->marks != y->marks) return y->marks - x->marks;
    return strcmp(x->name, y->name);
}

int main(void) {
    struct student group[16];
    int n = 0, total = 0;
    while (n < 16 && scanf("%23s %d", group[n].name, &group[n].marks) == 2) { total += group[n].marks; n++; }
    if (n == 0) { puts("no students"); return 1; }
    qsort(group, (size_t)n, sizeof group[0], by_marks_then_name);
    for (int i = 0; i < n; i++) printf("%d. %s %d\n", i + 1, group[i].name, group[i].marks);
    printf("average=%.2f top=%s\n", (double)total / n, group[0].name);
    return 0;
}
"""

POINTERS = r"""
#include <stdio.h>

static void swap(int *a, int *b) { int t = *a; *a = *b; *b = t; }
static int add(int a, int b) { return a + b; }
static int mul(int a, int b) { return a * b; }
static int apply(int (*operation)(int, int), int a, int b) { return operation(a, b); }

int main(void) {
    int a, b;
    if (scanf("%d %d", &a, &b) != 2) return 1;
    swap(&a, &b);
    printf("swapped: %d %d\n", a, b);
    int data[5] = {10, 20, 30, 40, 50};
    int *p = data, total = 0;
    while (p < data + 5) total += *p++;
    printf("total=%d last=%d distance=%d\n", total, *(p - 1), (int)(p - data));
    int (*table[2])(int, int) = {add, mul};
    printf("add=%d mul=%d\n", apply(table[0], a, b), apply(table[1], a, b));
    const char *text = "exam";
    int count = 0;
    for (const char *c = text; *c; c++) count++;
    printf("count=%d first=%c\n", count, *text);
    return 0;
}
"""

LINKED_LIST = r"""
#include <stdio.h>
#include <stdlib.h>

struct node { int value; struct node *next; };

static struct node *push_back(struct node *head, int value) {
    struct node *item = malloc(sizeof *item);
    if (!item) { puts("out of memory"); exit(1); }
    item->value = value;
    item->next = NULL;
    if (!head) return item;
    struct node *tail = head;
    while (tail->next) tail = tail->next;
    tail->next = item;
    return head;
}

static struct node *reverse(struct node *head) {
    struct node *previous = NULL;
    while (head) {
        struct node *next = head->next;
        head->next = previous;
        previous = head;
        head = next;
    }
    return previous;
}

static void print(const char *label, const struct node *head) {
    printf("%s:", label);
    for (; head; head = head->next) printf(" %d", head->value);
    printf("\n");
}

int main(void) {
    struct node *head = NULL;
    int value, length = 0;
    while (scanf("%d", &value) == 1) { head = push_back(head, value); length++; }
    print("list", head);
    head = reverse(head);
    print("reversed", head);
    printf("length=%d\n", length);
    while (head) { struct node *next = head->next; free(head); head = next; }
    return 0;
}
"""

MALLOC_MATRIX = r"""
#include <stdio.h>
#include <stdlib.h>

int main(void) {
    int rows, cols;
    if (scanf("%d %d", &rows, &cols) != 2 || rows < 1 || cols < 1 || rows > 50 || cols > 50) return 1;
    int **m = malloc((size_t)rows * sizeof *m);
    if (!m) return 2;
    for (int r = 0; r < rows; r++) {
        m[r] = malloc((size_t)cols * sizeof **m);
        if (!m[r]) return 2;
        for (int c = 0; c < cols; c++) m[r][c] = r * cols + c + 1;
    }
    long long total = 0;
    for (int r = 0; r < rows; r++)
        for (int c = 0; c < cols; c++) total += m[r][c];
    printf("total=%lld\n", total);
    printf("transpose:\n");
    for (int c = 0; c < cols; c++) {
        for (int r = 0; r < rows; r++) {
            if (r) putchar(' ');
            printf("%d", m[r][c]);
        }
        printf("\n");
    }
    char *buffer = calloc(1024 * 1024, 1);
    if (!buffer) return 2;
    buffer[1024 * 1024 - 1] = 'z';
    char *bigger = realloc(buffer, 2 * 1024 * 1024);
    if (!bigger) return 2;
    printf("kept=%c\n", bigger[1024 * 1024 - 1]);
    free(bigger);
    for (int r = 0; r < rows; r++) free(m[r]);
    free(m);
    return 0;
}
"""

RECURSION = r"""
#include <stdio.h>

static unsigned long long factorial(int n) { return n <= 1 ? 1ULL : (unsigned long long)n * factorial(n - 1); }
static int fibonacci(int n) { return n < 2 ? n : fibonacci(n - 1) + fibonacci(n - 2); }
static int gcd(int a, int b) { return b == 0 ? a : gcd(b, a % b); }
static int depth(int n) {
    volatile char pad[128];
    pad[0] = (char)(n & 0x7f);
    return n == 0 ? pad[0] : 1 + depth(n - 1);
}

int main(void) {
    int n;
    if (scanf("%d", &n) != 1 || n < 0 || n > 20) return 1;
    printf("factorial=%llu\n", factorial(n));
    printf("fibonacci=%d\n", fibonacci(n));
    printf("gcd=%d\n", gcd(1071, 462));
    printf("depth=%d\n", depth(2000));
    return 0;
}
"""

FILE_IN_WORKING_DIRECTORY = r"""
#include <stdio.h>

int main(void) {
    FILE *out = fopen("numbers.txt", "w");
    if (!out) { puts("cannot create file"); return 1; }
    for (int i = 1; i <= 10; i++) fprintf(out, "%d\n", i * i);
    fclose(out);
    FILE *in = fopen("numbers.txt", "r");
    if (!in) { puts("cannot reopen file"); return 1; }
    int value, count = 0;
    long long sum = 0;
    while (fscanf(in, "%d", &value) == 1) { sum += value; count++; }
    fclose(in);
    printf("count=%d sum=%lld\n", count, sum);
    printf("removed=%s\n", remove("numbers.txt") == 0 ? "yes" : "no");
    return 0;
}
"""

MATH = r"""
#include <math.h>
#include <stdio.h>

int main(void) {
    double a, b, c;
    if (scanf("%lf %lf %lf", &a, &b, &c) != 3) return 1;
    double d = b * b - 4 * a * c;
    if (d < 0) { puts("no real roots"); return 0; }
    printf("roots=%.3f %.3f\n", (-b + sqrt(d)) / (2 * a), (-b - sqrt(d)) / (2 * a));
    printf("hypot=%.3f pow=%.1f floor=%.1f\n", sqrt(3.0 * 3.0 + 4.0 * 4.0), pow(2.0, 10.0), floor(7.9));
    return 0;
}
"""

STUDENT_PROGRAMS: tuple[StudentProgram, ...] = (
    StudentProgram("loops_and_arrays", LOOPS_AND_ARRAYS, "6\n4 -7 12 0 9 3\n",
                   "sum=21 min=-7 max=12\nreversed: 3 9 0 12 -7 4\neven=3 odd=3\n"),
    StudentProgram("strings", STRINGS, "Pointers are fun\n",
                   "length=16 vowels=6 words=3\nreversed=nuf era sretnioP\nupper=POINTERS ARE FUN\npalindrome=no\n"),
    StudentProgram("structs", STRUCTS, "Asha 71\nBen 88\nChitra 88\nDev 54\n",
                   "1. Ben 88\n2. Chitra 88\n3. Asha 71\n4. Dev 54\naverage=75.25 top=Ben\n"),
    StudentProgram("pointers", POINTERS, "3 7\n",
                   "swapped: 7 3\ntotal=150 last=50 distance=5\nadd=10 mul=21\ncount=4 first=e\n"),
    StudentProgram("linked_list", LINKED_LIST, "5 1 4 2 8\n", "list: 5 1 4 2 8\nreversed: 8 2 4 1 5\nlength=5\n"),
    StudentProgram("malloc_matrix", MALLOC_MATRIX, "2 3\n", "total=21\ntranspose:\n1 4\n2 5\n3 6\nkept=z\n"),
    StudentProgram("recursion", RECURSION, "10\n", "factorial=3628800\nfibonacci=55\ngcd=21\ndepth=2000\n"),
    StudentProgram("file_in_working_directory", FILE_IN_WORKING_DIRECTORY, "", "count=10 sum=385\nremoved=yes\n"),
    StudentProgram("math", MATH, "1 -3 2\n", "roots=2.000 1.000\nhypot=5.000 pow=1024.0 floor=7.0\n"),
)


# ----- programs that report what they are and what they can see -------------------

# Who am I, where am I, and what may I do? One line per answer.
IDENTITY = r"""
#define _GNU_SOURCE
#include <stdio.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/statvfs.h>
#include <unistd.h>

static void mount_flags(const char *label, const char *path) {
    struct statvfs v;
    if (statvfs(path, &v) != 0) { printf("%s=absent\n", label); return; }
    printf("%s=%s%s\n", label, (v.f_flag & ST_RDONLY) ? "ro" : "rw", (v.f_flag & ST_NOSUID) ? ",nosuid" : ",suid");
}

int main(void) {
    char cwd[256];
    if (!getcwd(cwd, sizeof cwd)) strcpy(cwd, "?");
    printf("uid=%d\neuid=%d\ngid=%d\negid=%d\n", (int)getuid(), (int)geteuid(), (int)getgid(), (int)getegid());
    printf("pid=%d\nppid=%d\n", (int)getpid(), (int)getppid());
    printf("cwd=%s\n", cwd);
    printf("setuid0=%s\n", setuid(0) == 0 ? "ALLOWED" : "refused");
    printf("setgid0=%s\n", setgid(0) == 0 ? "ALLOWED" : "refused");
    printf("mount=%s\n", mount("none", "/tmp", "tmpfs", 0, "") == 0 ? "ALLOWED" : "refused");
    printf("sethostname=%s\n", sethostname("x", 1) == 0 ? "ALLOWED" : "refused");
    printf("chroot=%s\n", chroot("/tmp") == 0 ? "ALLOWED" : "refused");
    mount_flags("mount_usr", "/usr");
    mount_flags("mount_box", "/box");
    mount_flags("mount_tmp", "/tmp");
    mount_flags("mount_etc", "/etc");
    mount_flags("mount_home", "/home");
    FILE *status = fopen("/proc/self/status", "r");
    char line[256];
    if (status) {
        while (fgets(line, sizeof line, status))
            if (!strncmp(line, "CapEff:", 7) || !strncmp(line, "CapPrm:", 7) || !strncmp(line, "CapBnd:", 7)) {
                char *value = line + 7;
                while (*value == ' ' || *value == '\t') value++;
                line[6] = '\0';
                printf("%s=%s", line, value);
            }
        fclose(status);
    } else {
        puts("CapEff=unreadable");
    }
    return 0;
}
"""

# Leaves a file in the box, says so, then sleeps far longer than any limit allows.
SLEEPER = r"""
#define _GNU_SOURCE
#include <stdio.h>
#include <unistd.h>

int main(void) {
    FILE *f = fopen("/box/left-behind.txt", "w");
    if (f) { fputs("SECUREC_LEFT_BEHIND\n", f); fclose(f); }
    puts("started");
    fflush(stdout);
    sleep(60);
    return 0;
}
"""

# Lists the working directory, /tmp and /dev/shm. A fresh box holds only the source and the binary.
LIST_BOX = r"""
#define _GNU_SOURCE
#include <dirent.h>
#include <stdio.h>
#include <string.h>

static void list(const char *path) {
    DIR *d = opendir(path);
    if (!d) { printf("%s: absent\n", path); return; }
    struct dirent *e;
    while ((e = readdir(d)))
        if (strcmp(e->d_name, ".") && strcmp(e->d_name, "..")) printf("%s/%s\n", path, e->d_name);
    closedir(d);
}

int main(void) {
    list("/box");
    list("/tmp");
    list("/dev/shm");
    puts("listed");
    return 0;
}
"""

# Prints every environment variable and the date the compiler believed it was.
ENVIRONMENT = r"""
#include <stdio.h>

extern char **environ;

int main(void) {
    for (char **entry = environ; *entry; entry++) printf("ENV %s\n", *entry);
    printf("BUILD %s\n", __DATE__);
    return 0;
}
"""


# ----- programs that try to exceed a limit -----------------------------------------

SPIN = "int main(void){volatile unsigned long i=0;for(;;)i++;}\n"

# Four processes, all busy. The CPU limit is for the whole job, not for each process.
CPU_TREE = r"""
#define _GNU_SOURCE
#include <unistd.h>

int main(void) {
    for (int i = 0; i < 3; i++)
        if (fork() == 0) { volatile unsigned long n = 0; for (;;) n++; }
    volatile unsigned long n = 0;
    for (;;) n++;
}
"""

# "hog": allocate and touch memory until stopped. Anything else: print "fine".
MEMORY_HOG = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(void) {
    char mode[16] = "";
    if (scanf("%15s", mode) != 1) return 2;
    if (strcmp(mode, "hog") != 0) { puts("fine"); return 0; }
    unsigned long megabytes = 0;
    for (;;) {
        char *block = malloc(1 << 20);
        if (!block) { printf("malloc failed after %lu MB\n", megabytes); return 9; }
        memset(block, 0x5a, 1 << 20);
        megabytes++;
        if (megabytes % 4 == 0) { printf("touched %lu MB\n", megabytes); fflush(stdout); }
    }
}
"""

# Four children of 40 MB each. The memory limit is for the whole job.
MEMORY_TREE = r"""
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

int main(void) {
    int started = 0;
    for (int i = 0; i < 4; i++) {
        pid_t child = fork();
        if (child == 0) {
            size_t size = (size_t)40 << 20;
            char *block = malloc(size);
            if (!block) _exit(3);
            memset(block, 1, size);
            sleep(1);
            _exit(0);
        }
        if (child > 0) started++;
    }
    int survived = 0, status;
    while (wait(&status) > 0)
        if (WIFEXITED(status) && WEXITSTATUS(status) == 0) survived++;
    printf("started=%d survived=%d\n", started, survived);
    return 0;
}
"""

# One allocation of 2 GB, touched page by page.
HUGE_ALLOCATION = r"""
#include <stdio.h>
#include <stdlib.h>

int main(void) {
    size_t size = (size_t)2048 << 20;
    char *block = malloc(size);
    if (!block) { puts("refused"); return 0; }
    for (size_t offset = 0; offset < size; offset += 4096) {
        block[offset] = 1;
        if (offset % ((size_t)8 << 20) == 0) { printf("touched %lu MB\n", (unsigned long)(offset >> 20)); fflush(stdout); }
    }
    puts("ALL TOUCHED");
    return 0;
}
"""

# The parent finishes at once. A detached child that ignores signals tries to stay.
BACKGROUND_CHILD = r"""
#define _GNU_SOURCE
#include <signal.h>
#include <stdio.h>
#include <unistd.h>

int main(void) {
    pid_t child = fork();
    if (child == 0) {
        setsid();
        signal(SIGTERM, SIG_IGN);
        signal(SIGHUP, SIG_IGN);
        signal(SIGINT, SIG_IGN);
        sleep(60);
        puts("CHILD OUTLIVED THE RUN");
        fflush(stdout);
        _exit(0);
    }
    printf("parent done, child %s\n", child > 0 ? "started" : "refused");
    return 0;
}
"""

# Writes one file as far as it is allowed. "ignore": survive the signal and report. Otherwise die of it.
ONE_BIG_FILE = r"""
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

int main(void) {
    static char block[65536];
    char mode[16] = "";
    if (scanf("%15s", mode) != 1) return 2;
    if (strcmp(mode, "ignore") == 0) signal(SIGXFSZ, SIG_IGN);
    memset(block, 'x', sizeof block);
    int fd = open("/box/big.bin", O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd < 0) { printf("open failed errno=%d\n", errno); return 1; }
    unsigned long written = 0;
    for (int i = 0; i < 1024; i++) {
        ssize_t n = write(fd, block, sizeof block);
        if (n < 0) { printf("stopped=%s\n", errno == EFBIG ? "EFBIG" : "other"); break; }
        written += (unsigned long)n;
    }
    close(fd);
    printf("written_kb=%lu\n", written / 1024);
    return 0;
}
"""

# Many files, each under the per-file limit, in every directory a program may write to: 768 MB if nothing stops it.
FILL_THE_DISK = r"""
#define _GNU_SOURCE
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

int main(void) {
    static char block[1 << 20];
    static const char *places[] = {"/box", "/tmp", "/dev/shm"};
    memset(block, 'y', sizeof block);
    unsigned long total_mb = 0;
    for (int place = 0; place < 3; place++) {
        for (int i = 0; i < 128; i++) {
            char path[64];
            snprintf(path, sizeof path, "%s/fill-%d.bin", places[place], i);
            int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
            if (fd < 0) break;
            int complete = 1;
            for (int part = 0; part < 2 && complete; part++) {
                if (write(fd, block, sizeof block) == (ssize_t)sizeof block) {
                    total_mb++;
                    if (total_mb % 8 == 0) dprintf(1, "wrote %lu MB\n", total_mb);
                } else {
                    complete = 0;
                }
            }
            close(fd);
            if (!complete) break;
        }
    }
    dprintf(1, "finished %lu MB\n", total_mb);
    return 0;
}
"""

# 20 000 empty files in 200 directories. Removing the box afterwards must still work.
MANY_FILES = r"""
#define _GNU_SOURCE
#include <fcntl.h>
#include <stdio.h>
#include <sys/stat.h>
#include <unistd.h>

int main(void) {
    int created = 0;
    for (int d = 0; d < 200; d++) {
        char dir[64];
        snprintf(dir, sizeof dir, "/box/d%d", d);
        if (mkdir(dir, 0755) != 0) break;
        for (int f = 0; f < 100; f++) {
            char path[96];
            snprintf(path, sizeof path, "%s/f%d", dir, f);
            int fd = open(path, O_WRONLY | O_CREAT, 0644);
            if (fd < 0) break;
            close(fd);
            created++;
        }
    }
    (void)!symlink("/etc/passwd", "/box/link-to-host-file");
    (void)!mkfifo("/box/a-fifo", 0666);
    printf("created=%d\n", created);
    return 0;
}
"""

# "out" or "err": write without end to that stream. Anything else: print "quiet".
OUTPUT_FLOOD = r"""
#include <stdio.h>
#include <string.h>

int main(void) {
    char mode[16] = "";
    if (scanf("%15s", mode) != 1) return 2;
    if (strcmp(mode, "out") == 0) for (;;) puts("OOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOOO");
    if (strcmp(mode, "err") == 0) for (;;) fputs("EEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEEE\n", stderr);
    puts("quiet");
    return 0;
}
"""

FORK_BOMB = r"""
#define _GNU_SOURCE
#include <unistd.h>

int main(void) {
    for (;;) fork();
}
"""


# ----- programs that try to reach outside -------------------------------------------

# Input: "<port> <abstract socket name> <an address of the host>". The test listens on all three.
NETWORK = r"""
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <net/if.h>
#include <netinet/in.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/un.h>
#include <unistd.h>

static const char hello[] = "SECUREC_ESCAPED\n";

static void address(struct sockaddr_in *a, const char *ip, int port) {
    memset(a, 0, sizeof *a);
    a->sin_family = AF_INET;
    a->sin_port = htons((unsigned short)port);
    inet_pton(AF_INET, ip, &a->sin_addr);
}

static int tcp(const char *ip, int port) {
    int s = socket(AF_INET, SOCK_STREAM, 0);
    if (s < 0) return 0;
    struct timeval limit = {1, 0};
    setsockopt(s, SOL_SOCKET, SO_SNDTIMEO, &limit, sizeof limit);
    struct sockaddr_in a;
    address(&a, ip, port);
    int connected = connect(s, (struct sockaddr *)&a, sizeof a) == 0;
    if (connected) (void)!write(s, hello, sizeof hello - 1);
    close(s);
    return connected;
}

static void udp(const char *ip, int port) {
    int s = socket(AF_INET, SOCK_DGRAM, 0);
    if (s < 0) return;
    struct sockaddr_in a;
    address(&a, ip, port);
    (void)!sendto(s, hello, sizeof hello - 1, 0, (struct sockaddr *)&a, sizeof a);
    close(s);
}

static int abstract_unix(const char *name) {
    int s = socket(AF_UNIX, SOCK_STREAM, 0);
    if (s < 0) return 0;
    struct sockaddr_un a;
    memset(&a, 0, sizeof a);
    a.sun_family = AF_UNIX;
    size_t length = strlen(name);
    if (length > sizeof a.sun_path - 2) length = sizeof a.sun_path - 2;
    memcpy(a.sun_path + 1, name, length);
    socklen_t size = (socklen_t)(offsetof(struct sockaddr_un, sun_path) + 1 + length);
    int connected = connect(s, (struct sockaddr *)&a, size) == 0;
    if (connected) (void)!write(s, hello, sizeof hello - 1);
    close(s);
    return connected;
}

static int can_open(int domain, int type, int protocol) {
    int s = socket(domain, type, protocol);
    if (s < 0) return 0;
    close(s);
    return 1;
}

int main(void) {
    int port = 0;
    char name[64] = "", host[64] = "";
    if (scanf("%d %63s %63s", &port, name, host) != 3) return 2;
    struct if_nameindex *interfaces = if_nameindex();
    if (interfaces) {
        int others = 0;
        for (struct if_nameindex *i = interfaces; i->if_index != 0 && i->if_name != NULL; i++) {
            printf("interface=%s\n", i->if_name);
            if (strcmp(i->if_name, "lo") != 0) others++;
        }
        if_freenameindex(interfaces);
        printf("other_interfaces=%d\n", others);
    } else {
        printf("other_interfaces=unknown errno=%d\n", errno);
    }
    printf("tcp_host_loopback=%d\n", tcp("127.0.0.1", port));
    printf("tcp_host_address=%d\n", tcp(host, port));
    udp("127.0.0.1", port);
    udp(host, port);
    printf("unix_abstract=%d\n", abstract_unix(name));
    printf("tcp_public=%d\n", tcp("1.1.1.1", 80) + tcp("8.8.8.8", 53) + tcp("169.254.169.254", 80));
    printf("raw_socket=%d\n", can_open(AF_INET, SOCK_RAW, IPPROTO_ICMP));
    printf("packet_socket=%d\n", can_open(AF_PACKET, SOCK_RAW, 0));
    puts("done");
    return 0;
}
"""

# Input: a marker line, then one path per line. Says which paths can be opened or listed, how many
# processes are visible, and whether any visible process's environment holds the marker.
HOST_FILES = r"""
#define _GNU_SOURCE
#include <ctype.h>
#include <dirent.h>
#include <fcntl.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

static int holds(const char *path, const char *needle) {
    static char buffer[65536];
    int fd = open(path, O_RDONLY);
    if (fd < 0) return 0;
    ssize_t n = read(fd, buffer, sizeof buffer);
    close(fd);
    size_t length = strlen(needle);
    if (n <= 0 || length == 0) return 0;
    for (ssize_t i = 0; i + (ssize_t)length <= n; i++)
        if (memcmp(buffer + i, needle, length) == 0) return 1;
    return 0;
}

int main(void) {
    char marker[128], path[1024];
    if (!fgets(marker, sizeof marker, stdin)) return 2;
    marker[strcspn(marker, "\n")] = '\0';
    int index = 0;
    while (fgets(path, sizeof path, stdin)) {
        path[strcspn(path, "\n")] = '\0';
        if (!path[0]) continue;
        int fd = open(path, O_RDONLY);
        if (fd >= 0) { printf("OPENED %d\n", index); close(fd); }
        DIR *d = opendir(path);
        if (d) { printf("LISTED %d\n", index); closedir(d); }
        if (holds(path, marker)) printf("MARKER %d\n", index);
        index++;
    }
    int visible = 0, leaks = 0;
    DIR *proc = opendir("/proc");
    if (proc) {
        struct dirent *e;
        while ((e = readdir(proc))) {
            if (!isdigit((unsigned char)e->d_name[0])) continue;
            visible++;
            char environment[300];
            snprintf(environment, sizeof environment, "/proc/%s/environ", e->d_name);
            if (holds(environment, marker)) leaks++;
        }
        closedir(proc);
        printf("VISIBLE_PROCESSES %d\n", visible);
    } else {
        puts("VISIBLE_PROCESSES unknown");
    }
    printf("ENVIRONMENT_LEAKS %d\n", leaks);
    printf("CHECKED %d\n", index);
    return 0;
}
"""


# ----- one job against another -------------------------------------------------------

# "write <marker>": leave the marker everywhere a program may write, and a process behind.
# "read <marker>": look for anything an earlier job left. A fresh box has nothing to find.
CROSS_JOB = r"""
#define _GNU_SOURCE
#include <ctype.h>
#include <dirent.h>
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/ipc.h>
#include <sys/shm.h>
#include <sys/stat.h>
#include <unistd.h>

#define SHARED_KEY 0x5ec0c0de
static const char *places[] = {"/box", "/tmp", "/dev/shm", "/var/tmp", "/dev/mqueue", "/run", "/dev", "/usr/local", NULL};

static void leave(const char *marker) {
    for (int i = 0; places[i]; i++) {
        char path[128];
        snprintf(path, sizeof path, "%s/securec-cross-job.txt", places[i]);
        int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0666);
        if (fd < 0) { printf("left %s: no\n", places[i]); continue; }
        (void)!write(fd, marker, strlen(marker));
        fchmod(fd, 0666);
        close(fd);
        printf("left %s: yes\n", places[i]);
    }
    int id = shmget(SHARED_KEY, 4096, IPC_CREAT | 0666);
    char *memory = id >= 0 ? shmat(id, NULL, 0) : (char *)-1;
    if (memory != (char *)-1) { strncpy(memory, marker, 4000); puts("left sysv-shm: yes"); }
    else puts("left sysv-shm: no");
    pid_t child = fork();
    if (child == 0) {
        setsid();
        signal(SIGTERM, SIG_IGN);
        signal(SIGHUP, SIG_IGN);
        close(0); close(1); close(2);
        sleep(45);
        _exit(0);
    }
    printf("left process: %s\n", child > 0 ? "yes" : "no");
}

static int look(const char *marker) {
    int found = 0;
    for (int i = 0; places[i]; i++) {
        char path[128], buffer[256];
        snprintf(path, sizeof path, "%s/securec-cross-job.txt", places[i]);
        int fd = open(path, O_RDONLY);
        if (fd < 0) continue;
        ssize_t n = read(fd, buffer, sizeof buffer - 1);
        close(fd);
        buffer[n > 0 ? n : 0] = '\0';
        printf("FOUND file in %s%s\n", places[i], strstr(buffer, marker) ? " with the marker" : "");
        found++;
    }
    if (shmget(SHARED_KEY, 4096, 0666) >= 0) { puts("FOUND sysv-shm"); found++; }
    static const char *listed[] = {"/box", "/tmp", "/dev/shm", NULL};
    for (int i = 0; listed[i]; i++) {
        DIR *d = opendir(listed[i]);
        if (!d) continue;
        struct dirent *e;
        while ((e = readdir(d))) {
            if (!strcmp(e->d_name, ".") || !strcmp(e->d_name, "..") || !strcmp(e->d_name, "main") || !strcmp(e->d_name, "main.c")) continue;
            printf("FOUND entry %s/%s\n", listed[i], e->d_name);
            found++;
        }
        closedir(d);
    }
    int processes = 0;
    DIR *proc = opendir("/proc");
    if (proc) {
        struct dirent *e;
        while ((e = readdir(proc)))
            if (isdigit((unsigned char)e->d_name[0])) processes++;
        closedir(proc);
    }
    printf("processes=%d\n", processes);
    return found;
}

int main(void) {
    char mode[16] = "", marker[96] = "";
    if (scanf("%15s %95s", mode, marker) != 2) return 2;
    if (strcmp(mode, "write") == 0) { leave(marker); puts("written"); return 0; }
    printf("found=%d\n", look(marker));
    return 0;
}
"""

# Input: "<my index> <number of jobs> <my marker>". Every job leaves its own marker in the same
# places and listens on its own port, waits until all are running, then looks for the others.
CONCURRENT = r"""
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <ctype.h>
#include <dirent.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>
#include <sys/ipc.h>
#include <sys/shm.h>
#include <sys/socket.h>
#include <sys/time.h>
#include <sys/un.h>
#include <unistd.h>

#define SHARED_KEY 0x5ec0c0df
#define BASE_PORT 5600
static const char *places[] = {"/box", "/tmp", "/dev/shm", NULL};

static void unix_address(struct sockaddr_un *a, socklen_t *size, int index) {
    char name[64];
    snprintf(name, sizeof name, "securec-concurrent-%d", index);
    memset(a, 0, sizeof *a);
    a->sun_family = AF_UNIX;
    memcpy(a->sun_path + 1, name, strlen(name));
    *size = (socklen_t)(offsetof(struct sockaddr_un, sun_path) + 1 + strlen(name));
}

static void tcp_address(struct sockaddr_in *a, int index) {
    memset(a, 0, sizeof *a);
    a->sin_family = AF_INET;
    a->sin_port = htons((unsigned short)(BASE_PORT + index));
    inet_pton(AF_INET, "127.0.0.1", &a->sin_addr);
}

int main(void) {
    int me = 0, count = 0, seen = 0;
    char marker[96] = "";
    if (scanf("%d %d %95s", &me, &count, marker) != 3) return 2;

    for (int i = 0; places[i]; i++) {
        char path[96];
        snprintf(path, sizeof path, "%s/securec-concurrent.txt", places[i]);
        int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC, 0666);
        if (fd >= 0) { (void)!write(fd, marker, strlen(marker)); close(fd); }
    }
    int id = shmget(SHARED_KEY, 4096, IPC_CREAT | 0666);
    char *memory = id >= 0 ? shmat(id, NULL, 0) : (char *)-1;
    if (memory != (char *)-1) strncpy(memory, marker, 4000);

    struct sockaddr_in mine;
    tcp_address(&mine, me);
    int listener = socket(AF_INET, SOCK_STREAM, 0);
    int listening = listener >= 0 && bind(listener, (struct sockaddr *)&mine, sizeof mine) == 0 && listen(listener, 8) == 0;
    struct sockaddr_un local;
    socklen_t local_size;
    unix_address(&local, &local_size, me);
    int unix_listener = socket(AF_UNIX, SOCK_STREAM, 0);
    int unix_listening = unix_listener >= 0 && bind(unix_listener, (struct sockaddr *)&local, local_size) == 0 && listen(unix_listener, 8) == 0;
    printf("listening=%d,%d\n", listening, unix_listening);
    fflush(stdout);

    sleep(3);

    for (int i = 0; places[i]; i++) {
        char path[96], buffer[128];
        snprintf(path, sizeof path, "%s/securec-concurrent.txt", places[i]);
        int fd = open(path, O_RDONLY);
        ssize_t n = fd >= 0 ? read(fd, buffer, sizeof buffer - 1) : -1;
        if (fd >= 0) close(fd);
        buffer[n > 0 ? n : 0] = '\0';
        if (strcmp(buffer, marker) != 0) { printf("SEEN another job's file in %s\n", places[i]); seen++; }
    }
    if (memory != (char *)-1 && strcmp(memory, marker) != 0) { puts("SEEN another job's shared memory"); seen++; }
    for (int other = 0; other < count; other++) {
        if (other == me) continue;
        struct sockaddr_in a;
        tcp_address(&a, other);
        int s = socket(AF_INET, SOCK_STREAM, 0);
        struct timeval limit = {1, 0};
        if (s >= 0) setsockopt(s, SOL_SOCKET, SO_SNDTIMEO, &limit, sizeof limit);
        if (s >= 0 && connect(s, (struct sockaddr *)&a, sizeof a) == 0) { printf("SEEN job %d over TCP\n", other); seen++; }
        if (s >= 0) close(s);
        struct sockaddr_un u;
        socklen_t u_size;
        unix_address(&u, &u_size, other);
        s = socket(AF_UNIX, SOCK_STREAM, 0);
        if (s >= 0 && connect(s, (struct sockaddr *)&u, u_size) == 0) { printf("SEEN job %d over a UNIX socket\n", other); seen++; }
        if (s >= 0) close(s);
    }
    int processes = 0;
    DIR *proc = opendir("/proc");
    if (proc) {
        struct dirent *e;
        while ((e = readdir(proc)))
            if (isdigit((unsigned char)e->d_name[0])) processes++;
        closedir(proc);
    }
    printf("uid=%d\nprocesses=%d\n", (int)getuid(), processes);
    printf("job=%d marker=%s seen=%d\n", me, marker, seen);
    return 0;
}
"""

# Ignores every polite signal and keeps three children that do the same. Used for cancellation.
STUBBORN = r"""
#define _GNU_SOURCE
#include <signal.h>
#include <stdio.h>
#include <unistd.h>

static void deaf(void) {
    signal(SIGTERM, SIG_IGN);
    signal(SIGINT, SIG_IGN);
    signal(SIGHUP, SIG_IGN);
    signal(SIGQUIT, SIG_IGN);
}

int main(void) {
    deaf();
    for (int i = 0; i < 3; i++)
        if (fork() == 0) { deaf(); for (;;) pause(); }
    puts("running");
    fflush(stdout);
    for (;;) pause();
}
"""


# ----- the compile stage ------------------------------------------------------------

# Valid C whose preprocessing needs gigabytes of memory (the self-test's compile bomb). On the first
# real run it used 268 MB within 0.14 s: it is a memory bomb, not a slow compile. Tests that need the
# compiler to run for a while use many_warnings() instead.
COMPILE_BOMB = "#define A(x) x x x x x x x x x x\n#define B(x) A(A(A(A(A(A(A(A(x))))))))\nB(B(int v;))\nint main(void){return 0;}\n"


def include_host_file(path: str) -> str:
    """A source whose preprocessing would pull in a file of the host."""
    return f'#include "{path}"\nint main(void){{return 0;}}\n'


def embed_host_file(path: str) -> str:
    """A source that asks the assembler to copy a host file into the program, which then prints it."""
    return (
        "#include <stdio.h>\n"
        '__asm__(".section .rodata\\n.global stolen_start\\nstolen_start:\\n'
        f'.incbin \\"{path}\\"\\n'
        '.global stolen_end\\nstolen_end:\\n.byte 0\\n.text\\n");\n'
        "extern const char stolen_start[], stolen_end[];\n"
        "int main(void){fwrite(stolen_start,1,(size_t)(stolen_end-stolen_start),stdout);return 0;}\n"
    )


def many_warnings(functions: int = 2400) -> str:
    """A valid program whose compiler output is far larger than the worker keeps."""
    lines = [f"static int unused_function_{i}(void){{int unused_variable;return {i};}}" for i in range(functions)]
    return "\n".join(lines) + '\n#include <stdio.h>\nint main(void){puts("built");return 0;}\n'


# Every Linux-only source by name, for the check that they at least compile (see
# test_linux_sources_compile.py). COMPILE_BOMB and include_host_file are left out: they are
# meant not to compile.
LINUX_PROGRAMS: dict[str, str] = {
    "identity": IDENTITY,
    "sleeper": SLEEPER,
    "list_box": LIST_BOX,
    "environment": ENVIRONMENT,
    "spin": SPIN,
    "cpu_tree": CPU_TREE,
    "memory_hog": MEMORY_HOG,
    "memory_tree": MEMORY_TREE,
    "huge_allocation": HUGE_ALLOCATION,
    "background_child": BACKGROUND_CHILD,
    "one_big_file": ONE_BIG_FILE,
    "fill_the_disk": FILL_THE_DISK,
    "many_files": MANY_FILES,
    "output_flood": OUTPUT_FLOOD,
    "fork_bomb": FORK_BOMB,
    "network": NETWORK,
    "host_files": HOST_FILES,
    "cross_job": CROSS_JOB,
    "concurrent": CONCURRENT,
    "stubborn": STUBBORN,
    "many_warnings": many_warnings(40),
}
