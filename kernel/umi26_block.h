/* The early BSD probe has no device image or user-supplied arguments. */
#ifndef UMI26_BLOCK_H
#define UMI26_BLOCK_H
#if !defined(UMI26_BLOCK_PROBE) || !defined(UMI26_QEMU_PAIRED) || !defined(UMI26_M18) || defined(UMI26_DISK_PROBE)
#error "The block probe requires a separate paired M18 image"
#endif
unsigned umi26_block_init(unsigned stop_early);
void umi26_block_submit(unsigned i);
void umi26_block_check(unsigned i);
void umi26_block_finish(void);
#endif
