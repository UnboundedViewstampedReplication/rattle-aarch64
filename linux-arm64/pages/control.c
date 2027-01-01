/* Linked with segments aligned to 4 KiB only: a kernel with larger pages can't map it. */
#include <stdio.h>

static char data[5000] = "loaded";

int main(void) {
    puts(data);
    return 0;
}
