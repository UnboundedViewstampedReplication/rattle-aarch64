#include <stdio.h>
#include "arguments.h"

int main(void) {
    printf("%llu %.0f %llu %.0f\n", (unsigned long long)words(1, 0, 0, 0, 0, 0, 0, 2, 3, 4),
           reals(1, 0, 0, 0, 0, 0, 0, 2, 3, 4),
           (unsigned long long)stacked(1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12),
           singles(1, 0, 0, 0, 0, 0, 0, 2, 3, 4));
    return 0;
}
