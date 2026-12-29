/* Run inside QEMU virt with EDK2, independently of the phone menu. */
#include "efi.h"
#include "umi26_memory.h"

efi_status EFIAPI efi_main(efi_handle image, efi_system_table *st)
{
    (void)image;
    uintptr_t pc = (uintptr_t)efi_main;
    if (pc >= 0x140000000ULL && pc < 0x140010000ULL)
        st->con_out->output_string(st->con_out, L"M7-IMAGE=inside\r\n");
    if (pc >= 0xa1000000ULL && pc < 0xa1010000ULL)
        st->con_out->output_string(st->con_out, L"M7-IMAGE=outside\r\n");
    char16 text[] = L"UMI26-M7=8\r\n";
    text[9] = '0' + umi26_memory_test(st->bs);
    st->con_out->output_string(st->con_out, text);
    st->rt->reset_system(2, 0, 0, NULL);
    return 0;
}
