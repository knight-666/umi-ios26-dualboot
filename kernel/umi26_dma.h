/* Offline SM8250 stream classification. No register or page table access. */
#ifndef UMI26_DMA_H
#define UMI26_DMA_H
#include <stdint.h>

struct umi26_stream {
    uint32_t controller;
    uint32_t client;
    uint32_t id;
    uint32_t mask;
};

#define UMI26_DMA_APPS 1u
#define UMI26_DMA_GPU 2u
#define UMI26_DMA_UNKNOWN 0u
#define UMI26_DMA_CONFLICT 0xfffffffeu
#define UMI26_DMA_INVALID 0xffffffffu

uint32_t umi26_dma_owner(const struct umi26_stream *, uint32_t, uint32_t, uint32_t);
#endif
