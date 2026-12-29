#include <stdio.h>
#include "arguments.h"

int main(void) {
    printf("%llu %.0f\n", (unsigned long long)words(1, 0, 0, 0, 0, 0, 0, 2, 3, 4),
           reals(1, 0, 0, 0, 0, 0, 0, 2, 3, 4));
    return 0;
}
