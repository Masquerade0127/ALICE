#include <stdio.h>
#include <stdlib.h>
#include <string.h>

void process_input(const char *user_input){
    char *buff = (char *)malloc(16);
    if (!buff) return;
    strcpy(buff, user_input);
    printf("Data: %s\n", buff);
}

int main(){
process_input("This string is definitely longer than sixteen bytes!");
return 0;
}
