/* xchg %rax,%r8 (49 90): gem5 v26 ran this as a NOP. See patches/x86-xchg-r8.patch. */
#include <stdio.h>

int main(void)
{
    unsigned long a = 0x11, b = 0x22;
    __asm__("mov %0, %%rax; mov %1, %%r8; .byte 0x49, 0x90; mov %%rax, %0; mov %%r8, %1"
            : "+r"(a), "+r"(b) : : "rax", "r8");
    puts(a == 0x22 && b == 0x11 ? "XCHG CORRECT" : "XCHG WRONG");
    return 0;
}
