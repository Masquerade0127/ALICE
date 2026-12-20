#include <stdio.h>
#include <stdlib.h>

int main(void) {
    int *buf = malloc(sizeof(int) * 4);
    if (buf == NULL) {
        return 1;
    }

    buf[0] = 42;
    free(buf);

    printf("First element: %d\n", buf[0]);
    return 0;
}