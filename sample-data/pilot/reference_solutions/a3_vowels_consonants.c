#include <ctype.h>
#include <stdio.h>
#include <string.h>

int main(void) {
    char line[256];
    int vowels = 0;
    int consonants = 0;

    if (!fgets(line, sizeof line, stdin)) {
        line[0] = '\0';
    }
    for (size_t i = 0; line[i] != '\0'; i++) {
        unsigned char c = (unsigned char)line[i];
        if (!isalpha(c)) {
            continue;
        }
        if (strchr("aeiou", tolower(c)) != NULL) {
            vowels++;
        } else {
            consonants++;
        }
    }
    printf("%d %d\n", vowels, consonants);
    return 0;
}
