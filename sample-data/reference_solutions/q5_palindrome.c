#include <ctype.h>
#include <stdio.h>
#include <string.h>

int main(void) {
    char line[256];
    char kept[256];
    int length = 0;

    if (!fgets(line, sizeof line, stdin)) {
        line[0] = '\0';
    }
    for (size_t i = 0; line[i] != '\0'; i++) {
        unsigned char c = (unsigned char)line[i];
        if (isalnum(c)) {
            kept[length++] = (char)tolower(c);
        }
    }

    int palindrome = 1;
    for (int i = 0, j = length - 1; i < j; i++, j--) {
        if (kept[i] != kept[j]) {
            palindrome = 0;
            break;
        }
    }
    printf("%s\n", palindrome ? "YES" : "NO");
    return 0;
}
