MEMORY {
    FLASH (rx) : ORIGIN = 0x08000000, LENGTH = 64K
    RAM (rw)   : ORIGIN = 0x20000000, LENGTH = 31K
    STACK (rw) : ORIGIN = 0x20007c00, LENGTH = 1K
}

SECTIONS {
    .vectors : { KEEP(*(.vectors)) } > FLASH
    .text : { *(.text .text.*) *(.rodata .rodata.*) } > FLASH
    .ARM.exidx : { *(.ARM.exidx .ARM.exidx.*) } > FLASH
    .mailbox (NOLOAD) : { KEEP(*(.mailbox)) } > RAM
    .data : { *(.data .data.*) *(.sdata .sdata.*) } > RAM AT > FLASH
    .bss (NOLOAD) : { *(.bss .bss.*) *(.sbss .sbss.*) } > RAM
    .trial (NOLOAD) : { . += challenge_bytes; } > RAM
    .reserve (NOLOAD) : { . += LENGTH(STACK); } > STACK
    ASSERT(SIZEOF(.mailbox) == 64, "unexpected mailbox size")
    ASSERT(SIZEOF(.data) == 0, "no initialized RAM at reset")
    ASSERT(SIZEOF(.bss) == 0, "no implicit zero-fill at reset")
    ASSERT(ADDR(.reserve) + SIZEOF(.reserve) == 0x20008000, "stack ceiling changed")
}
