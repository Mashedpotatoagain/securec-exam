#include <stdio.h>

static int read_array(int *values, int *count) {
    if (scanf("%d", count) != 1 || *count < 1 || *count > 100) {
        return 0;
    }
    for (int i = 0; i < *count; i++) {
        if (scanf("%d", &values[i]) != 1) {
            return 0;
        }
    }
    return 1;
}

int main(void) {
    int n, m;
    int a[100], b[100];
    if (!read_array(a, &n) || !read_array(b, &m)) {
        return 1;
    }

    int i = 0;
    int j = 0;
    for (int written = 0; written < n + m; written++) {
        int next;
        if (j >= m || (i < n && a[i] <= b[j])) {
            next = a[i++];
        } else {
            next = b[j++];
        }
        if (written > 0) {
            putchar(' ');
        }
        printf("%d", next);
    }
    putchar('\n');
    return 0;
}
