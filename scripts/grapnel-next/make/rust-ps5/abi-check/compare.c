/* compares both sides; runs on the PC: constants alone are read */
#include <stdio.h>
extern const unsigned long long c_abi[], RUST_ABI[]; extern const char *const abi_names[]; extern const int abi_count;
int main(void) {
    int bad = 0;
    for (int i = 0; i < abi_count; i++) if (c_abi[i] != RUST_ABI[i]) bad++, printf("differs: %-32s the console's headers %lld, Rust %lld\n", abi_names[i], (long long)c_abi[i], (long long)RUST_ABI[i]);
    printf("%d of %d the same\n", abi_count - bad, abi_count);
    return bad != 0;
}
