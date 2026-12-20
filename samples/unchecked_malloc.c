#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int main(void) {
    char *msg = malloc(32);

    strcpy(msg, "hello");
    printf("%s\n", msg);

    free(msg);
    return 0;
}