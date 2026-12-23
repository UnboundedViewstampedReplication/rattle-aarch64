#include <stdint.h>

int32_t c_add_one(int32_t value) {
    return value + 1;
}

typedef int32_t (*transform_fn)(int32_t);

int32_t c_apply(transform_fn transform, int32_t value) {
    return transform(value);
}
