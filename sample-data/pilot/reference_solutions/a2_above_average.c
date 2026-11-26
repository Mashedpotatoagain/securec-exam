#include <stdio.h>

int main(void) {
    int n;
    int a[100];
    if (scanf("%d", &n) != 1 || n < 1 || n > 100) {
        return 1;
    }

    int sum = 0;
    for (int i = 0; i < n; i++) {
        if (scanf("%d", &a[i]) != 1) {
            return 1;
        }
        sum += a[i];
    }

    /* a[i] > sum / n, compared without division so that no fraction is lost. */
    int count = 0;
    for (int i = 0; i < n; i++) {
        if (a[i] * n > sum) {
            count++;
        }
    }
    printf("%d\n", count);
    return 0;
}
