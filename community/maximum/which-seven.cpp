// SPDX-License-Identifier: Apache-2.0
// Which 7 wins?  C++17 or later, standard library only.
// c++ -std=c++17 -O2 which-seven.cpp -o which-seven && ./which-seven
// Compare with the ARM64 branch experiment at
// https://github.com/parasxos/rattle-arm64/tree/main/community/maximum
#include <algorithm>
#include <cstdio>

// Compile with -O2 -S to see which address each function selects.
const int& via_max(const int& a, const int& b) {
    return std::max(a, b);
}

const int& via_gt(const int& a, const int& b) {
    return a > b ? a : b;
}

int main() {
    int a = 7, b = 7;
    const int& first = via_max(a, b);
    const int& second = via_gt(a, b);

    std::printf("a = %d, b = %d\n", a, b);
    std::printf("std::max(a, b)     %d from %c\n", first, &first == &a ? 'a' : 'b');
    std::printf("a > b ? a : b      %d from %c\n", second, &second == &a ? 'a' : 'b');

    a = 8;
    std::printf("After a = 8        %d and %d\n", first, second);
    return (&first == &a && &second == &b) ? 0 : 1;
}
