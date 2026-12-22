#include <map>

static_assert(sizeof(int) < 8, "small");

int five(int a, int b, int c, int d, int e) {
    return a;
}

int merge(std::map<int, std::vector<int>> values, int start, bool (*less)(int, int)) {
    return start >> 1;
}

int after(int a = (1 < 2), int b = 0) {
    return a;
}
