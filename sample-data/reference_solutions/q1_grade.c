#include <stdio.h>

int main(void) {
    int m;
    if (scanf("%d", &m) != 1) {
        return 1;
    }
    if (m < 0 || m > 100) {
        printf("INVALID\n");
    } else if (m >= 90) {
        printf("A\n");
    } else if (m >= 75) {
        printf("B\n");
    } else if (m >= 60) {
        printf("C\n");
    } else if (m >= 40) {
        printf("D\n");
    } else {
        printf("F\n");
    }
    return 0;
}
