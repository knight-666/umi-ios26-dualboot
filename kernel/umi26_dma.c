#include "umi26_dma.h"

_Static_assert(sizeof(struct umi26_stream) == 16, "stream test ABI");

static int
known_controller(uint32_t id)
{
    return id == UMI26_DMA_APPS || id == UMI26_DMA_GPU;
}

/* Client numbers identify nodes in one input tree only. A match describes
 * the reference configuration. It never authorizes access to any memory. */
uint32_t
umi26_dma_owner(const struct umi26_stream *rows, uint32_t count, uint32_t controller, uint32_t id)
{
    if (!rows || !count || count > 256 || !known_controller(controller) || id > 0xffff)
        return UMI26_DMA_INVALID;
    uint32_t owner = UMI26_DMA_UNKNOWN;
    for (uint32_t i = 0; i < count; ++i) {
        const struct umi26_stream *r = &rows[i];
        if (!known_controller(r->controller) || !r->client || r->client > 256 ||
            r->id > 0xffff || r->mask > 0xffff)
            return UMI26_DMA_INVALID;
        if (r->controller != controller || ((id ^ r->id) & ~r->mask))
            continue;
        if (owner && owner != r->client)
            owner = UMI26_DMA_CONFLICT;
        else
            owner = r->client;
    }
    return owner;
}
