#include <stdio.h>

void swap(int *a, int *b) {
    int kept = *a;
    *a = *b;
    *b = kept;
}

int main(void) {
    int n;
    int values[100];
    if (scanf("%d", &n) != 1 || n < 1 || n > 100) {
        return 1;
    }
    for (int i = 0; i < n; i++) {
        if (scanf("%d", &values[i]) != 1) {
            return 1;
        }
    }

    int *smallest = &values[0];
    int *largest = &values[0];
    for (int i = 1; i < n; i++) {
        /* "<" keeps the first occurrence of the smallest; ">=" moves on to the last of the largest. */
        if (values[i] < *smallest) {
            smallest = &values[i];
        }
        if (values[i] >= *largest) {
            largest = &values[i];
        }
    }
    swap(smallest, largest);

    for (int i = 0; i < n; i++) {
        if (i > 0) {
            putchar(' ');
        }
        printf("%d", values[i]);
    }
    putchar('\n');
    return 0;
}
