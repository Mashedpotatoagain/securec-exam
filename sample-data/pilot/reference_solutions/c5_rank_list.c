#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct player {
    char name[21];
    int score;
};

/* Higher score first; equal scores in the order strcmp gives the names. */
static int by_rank(const void *left, const void *right) {
    const struct player *a = left;
    const struct player *b = right;
    if (a->score != b->score) {
        return a->score < b->score ? 1 : -1;
    }
    return strcmp(a->name, b->name);
}

int main(void) {
    int n;
    if (scanf("%d", &n) != 1 || n < 1 || n > 100) {
        return 1;
    }

    struct player *players = malloc((size_t)n * sizeof *players);
    if (players == NULL) {
        return 1;
    }
    for (int i = 0; i < n; i++) {
        if (scanf("%20s %d", players[i].name, &players[i].score) != 2) {
            free(players);
            return 1;
        }
    }

    qsort(players, (size_t)n, sizeof *players, by_rank);
    for (int i = 0; i < n; i++) {
        printf("%s %d\n", players[i].name, players[i].score);
    }
    free(players);
    return 0;
}
