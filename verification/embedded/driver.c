/* Emulated reset fixture for the generated E1 translation unit. No board I/O. */
#include "pepola.h"
#include <stddef.h>

struct Exchange {
    uint32_t length;
    uint8_t bytes[34];
    uint32_t fuel;
    volatile uint32_t answer, status, steps, site, done;
};

_Static_assert(offsetof(struct Exchange, bytes) == 4, "byte buffer offset");
_Static_assert(offsetof(struct Exchange, fuel) == 40, "fuel offset");
_Static_assert(offsetof(struct Exchange, done) == 60, "completion offset");
_Static_assert(sizeof(struct Exchange) == 64, "mailbox extent");

__attribute__((section(".mailbox"))) struct Exchange exchange;

__attribute__((used, noreturn)) void reset0(void) {
    pp_value inputs[2] = {{0, exchange.bytes, 34}, {0, 0, exchange.length}};
    pp_result result;
    const uint32_t status = pepola_run(inputs, 2, exchange.fuel, &result);
    exchange.answer = result.value.n;
    exchange.status = result.status;
    exchange.steps = result.steps;
    exchange.site = result.site;
    exchange.done = status == result.status ? 0x5a : 0;
    for (;;) __asm__ volatile ("" : : : "memory");
}

#if defined(__arm__) || defined(__thumb__)
__attribute__((used, noreturn)) void park(void) {
    for (;;) __asm__ volatile ("");
}

__asm__(".section .vectors,\"a\",%progbits\n"
        ".balign 128\n.long 0x20008000\n.long reset0\n"
        ".rept 14\n.long park\n.endr\n.text\n");
#elif defined(__riscv)
__asm__(".section .vectors,\"ax\",@progbits\n"
        ".globl start\nstart:\nlui sp,0x20008\ntail reset0\n.text\n");
#else
#error Select a supported emulator target
#endif
