/* The early BSD probe has no device image or user-supplied arguments. */
#ifndef UMI26_BLOCK_H
#define UMI26_BLOCK_H
#if !defined(UMI26_BLOCK_PROBE) || !defined(UMI26_QEMU_PAIRED) || !defined(UMI26_M18) || defined(UMI26_DISK_PROBE)
#error "The block probe requires a separate paired M18 image"
#endif
unsigned umi26_block_init(unsigned mode);
#ifdef UMI26_VOLUME_PROBE
void umi26_volume_run(unsigned i);
void umi26_volume_check(unsigned i);
#else
void umi26_block_submit(unsigned i);
void umi26_block_check(unsigned i);
#endif
void umi26_block_finish(void);
#endif
