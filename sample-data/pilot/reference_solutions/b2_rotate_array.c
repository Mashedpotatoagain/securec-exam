#include <stdio.h>

int main(void) {
    int n, k;
    int a[100];
    if (scanf("%d %d", &n, &k) != 2 || n < 1 || n > 100 || k < 0) {
        return 1;
    }
    for (int i = 0; i < n; i++) {
        if (scanf("%d", &a[i]) != 1) {
            return 1;
        }
    }

    int shift = k % n;
    for (int i = 0; i < n; i++) {
        /* The element that ends at position i started shift places earlier. */
        int from = (i - shift + n) % n;
        if (i > 0) {
            putchar(' ');
        }
        printf("%d", a[from]);
    }
    putchar('\n');
    return 0;
}
