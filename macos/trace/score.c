// SPDX-License-Identifier: Apache-2.0
#include "observe.h"
#include <stdlib.h>

static int bonus(int level) {
    int points = 3 * level;
    RAT_VALUE(points);
    return points;
}

static int score(int level) {
    RAT_VALUE(level);
    int total = 100 + bonus(level);
    RAT_VALUE(total);
    return total;
}

int main(int argc, char **argv) {
    int level = argc == 2 ? atoi(argv[1]) : 1;
    RAT_ELEMENT("award");
    printf("%d\n", score(level));
    return 0;
}
