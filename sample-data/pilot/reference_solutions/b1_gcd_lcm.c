#include <stdio.h>

int gcd(int a, int b) {
    while (b != 0) {
        int remainder = a % b;
        a = b;
        b = remainder;
    }
    return a;
}

int main(void) {
    int a, b;
    if (scanf("%d %d", &a, &b) != 2 || a < 1 || b < 1) {
        return 1;
    }

    int divisor = gcd(a, b);
    /* Divide before multiplying: a / divisor * b is at most 100000000 here. */
    printf("%d %d\n", divisor, a / divisor * b);
    return 0;
}
