#include <stdio.h>

struct student {
    char roll[16];
    int marks[3];
};

int main(void) {
    int n;
    struct student s[100];
    if (scanf("%d", &n) != 1 || n < 1 || n > 100) {
        return 1;
    }
    for (int i = 0; i < n; i++) {
        if (scanf("%15s %d %d %d", s[i].roll, &s[i].marks[0], &s[i].marks[1], &s[i].marks[2]) != 4) {
            return 1;
        }
    }

    int best = 0;
    int best_total = -1;
    int passed = 0;
    for (int i = 0; i < n; i++) {
        int total = s[i].marks[0] + s[i].marks[1] + s[i].marks[2];
        /* Strictly greater, so the first of several equal totals is kept. */
        if (total > best_total) {
            best_total = total;
            best = i;
        }
        if (s[i].marks[0] >= 40 && s[i].marks[1] >= 40 && s[i].marks[2] >= 40) {
            passed++;
        }
    }
    printf("%s %d\n%d\n", s[best].roll, best_total, passed);
    return 0;
}
