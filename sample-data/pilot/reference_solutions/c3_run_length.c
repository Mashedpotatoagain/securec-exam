#include <stdio.h>
#include <string.h>

int main(void) {
    char word[256];
    if (scanf("%255s", word) != 1) {
        return 1;
    }

    size_t length = strlen(word);
    size_t start = 0;
    while (start < length) {
        size_t end = start;
        while (end < length && word[end] == word[start]) {
            end++;
        }
        printf("%c%d", word[start], (int)(end - start));
        start = end;
    }
    putchar('\n');
    return 0;
}
