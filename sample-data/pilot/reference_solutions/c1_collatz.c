#include <stdio.h>

int main(void) {
    int n;
    if (scanf("%d", &n) != 1 || n < 1 || n > 10000) {
        return 1;
    }

    /* For n up to 10000 the largest intermediate value is 27114424, which fits in an int. */
    int steps = 0;
    while (n != 1) {
        if (n % 2 == 0) {
            n = n / 2;
        } else {
            n = 3 * n + 1;
        }
        steps++;
    }
    printf("%d\n", steps);
    return 0;
}
