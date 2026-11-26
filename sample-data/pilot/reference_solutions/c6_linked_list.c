#include <stdio.h>
#include <stdlib.h>

struct node {
    int value;
    struct node *next;
};

static void free_list(struct node *head) {
    while (head != NULL) {
        struct node *next = head->next;
        free(head);
        head = next;
    }
}

int main(void) {
    int n, x;
    struct node *head = NULL;
    struct node *tail = NULL;

    if (scanf("%d %d", &n, &x) != 2 || n < 1 || n > 100) {
        return 1;
    }
    for (int i = 0; i < n; i++) {
        int value;
        struct node *created = malloc(sizeof *created);
        if (created == NULL || scanf("%d", &value) != 1) {
            free(created);
            free_list(head);
            return 1;
        }
        created->value = value;
        created->next = NULL;
        if (tail == NULL) {
            head = created;
        } else {
            tail->next = created;
        }
        tail = created;
    }

    /* Delete every node holding x. "link" is the pointer that leads to the node being examined. */
    struct node **link = &head;
    while (*link != NULL) {
        if ((*link)->value == x) {
            struct node *removed = *link;
            *link = removed->next;
            free(removed);
        } else {
            link = &(*link)->next;
        }
    }

    /* Reverse by moving each node to the front of a new list. */
    struct node *reversed = NULL;
    while (head != NULL) {
        struct node *next = head->next;
        head->next = reversed;
        reversed = head;
        head = next;
    }

    if (reversed == NULL) {
        printf("EMPTY\n");
    } else {
        for (struct node *current = reversed; current != NULL; current = current->next) {
            if (current != reversed) {
                putchar(' ');
            }
            printf("%d", current->value);
        }
        putchar('\n');
    }
    free_list(reversed);
    return 0;
}
