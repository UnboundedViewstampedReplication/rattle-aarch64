/* Inputs for `decide` with the answer that each is to get, worked out by hand from what the three
   answers mean. */
#include <stdio.h>
#include "rattle_exports.h"

#define MOST UINT64_MAX

static const struct {
    uint64_t size, used, capacity, limit;
    uint8_t answer;
} rows[] = {
    {0, 0, 0, 0, ADMIT},          {1, 0, 0, 1, NO_ROOM},          {1, 0, 1, 0, TOO_LARGE},
    {5, 5, 10, 5, ADMIT},         {5, 6, 10, 5, NO_ROOM},         {6, 0, 10, 5, TOO_LARGE},
    {6, 10, 10, 5, TOO_LARGE},    {0, 11, 10, 5, NO_ROOM},        {0, 10, 10, 0, ADMIT},
    {1, 10, 10, 1, NO_ROOM},      {MOST, 0, MOST, MOST, ADMIT},   {MOST, 1, MOST, MOST, NO_ROOM},
    {1, MOST, MOST, MOST, NO_ROOM}, {MOST, MOST, MOST, MOST, NO_ROOM}, {MOST, 0, MOST, MOST - 1, TOO_LARGE},
    {2, MOST - 1, MOST, 2, NO_ROOM},
};

int main(void) {
    size_t wrong = 0, total = sizeof rows / sizeof rows[0];
    for (size_t i = 0; i < total; i++) {
        uint8_t answer = decide(rows[i].size, rows[i].used, rows[i].capacity, rows[i].limit);
        if (answer != rows[i].answer) {
            printf("row %zu: %u, expected %u\n", i, answer, rows[i].answer);
            wrong++;
        }
    }
    printf("%zu of %zu rows as expected\n", total - wrong, total);
    return wrong != 0;
}
