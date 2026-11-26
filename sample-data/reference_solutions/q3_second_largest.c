#include <stdio.h>

int main(void) {
    int n;
    int a[1000];
    if (scanf("%d", &n) != 1 || n < 1 || n > 1000) {
        return 1;
    }
    for (int i = 0; i < n; i++) {
        if (scanf("%d", &a[i]) != 1) {
            return 1;
        }
    }

    int largest = a[0];
    for (int i = 1; i < n; i++) {
        if (a[i] > largest) {
            largest = a[i];
        }
    }

    int found = 0;
    int second = 0;
    for (int i = 0; i < n; i++) {
        if (a[i] != largest && (!found || a[i] > second)) {
            second = a[i];
            found = 1;
        }
    }

    if (found) {
        printf("%d\n", second);
    } else {
        printf("NONE\n");
    }
    return 0;
}
