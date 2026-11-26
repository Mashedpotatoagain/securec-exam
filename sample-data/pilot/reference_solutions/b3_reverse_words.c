#include <stdio.h>
#include <string.h>

int main(void) {
    char line[256];
    char *words[128];
    int count = 0;

    if (!fgets(line, sizeof line, stdin)) {
        line[0] = '\0';
    }
    line[strcspn(line, "\r\n")] = '\0';

    /* At most 200 characters, so at most 100 words. */
    for (char *word = strtok(line, " "); word != NULL; word = strtok(NULL, " ")) {
        words[count++] = word;
    }
    for (int i = count - 1; i >= 0; i--) {
        if (i < count - 1) {
            putchar(' ');
        }
        fputs(words[i], stdout);
    }
    putchar('\n');
    return 0;
}
