/* QEMU virt PL011 adapter. Feed the U6 event pump newline-delimited
 * test transactions. This is neither an EFI USB driver nor phone MMIO. */
#include <stdint.h>
#ifndef UMI26_QEMU_PROGRESS
#error "QEMU reporting test only"
#endif
#define EFI_ERROR(x) ((x) != 0)
enum { USB_EP_OUT = 1, USB_EP_IN = 129, UsbDeviceEventNoEvent = 0,
       UsbDeviceEventDeviceStateChange, UsbDeviceEventTransferNotification,
       UsbDeviceStateConnected = 0, UsbDeviceTransferStatusCompleteOK = 1 };
typedef union {
    uint32_t device_state;
    struct { uint32_t status; uint8_t endpoint_index; uint64_t bytes_completed; } transfer;
} usb_device_event_data;
static uint8_t usb_rx_buf[512], usb_tx_buf[512];
static unsigned usb_connected = 1;
static volatile uint32_t *const uart = (volatile uint32_t *)0x09000000;
static unsigned endpoint, position, limit;

static int submit(uint8_t ep, uint64_t length, void *data)
{
    if (endpoint || !length ||
        !((ep == USB_EP_OUT && data == usb_rx_buf && length == 511) ||
          (ep == USB_EP_IN && data == usb_tx_buf && length <= 64)))
        return 1;
    position = 0;
    limit = (unsigned)length;
    endpoint = ep;
    return 0;
}

/* Advance by at most one byte. An idle host cannot block the PSCI poll. */
static int poll_one(uint32_t *msg, uint64_t *size, usb_device_event_data *event)
{
    if (!endpoint) return 0;
    uint32_t flags = uart[0x18 / 4];
    if (endpoint == USB_EP_OUT) {
        if (flags & (1u << 4)) return 0;
        uint8_t ch = (uint8_t)uart[0];
        if (ch != '\n') {
            if (position < limit) usb_rx_buf[position++] = ch;
            return 0;
        }
    } else {
        if (flags & (1u << 5)) return 0;
        if (position < limit) {
            uart[0] = usb_tx_buf[position++];
            return 0;
        }
        uart[0] = '\n';
    }
    *msg = UsbDeviceEventTransferNotification;
    *size = sizeof(*event);
    event->transfer.endpoint_index = endpoint;
    event->transfer.status = UsbDeviceTransferStatusCompleteOK;
    event->transfer.bytes_completed = position;
    endpoint = 0;
    return 0;
}

static const struct {
    int (*send)(uint8_t, uint64_t, void *);
    int (*handle_event)(uint32_t *, uint64_t *, usb_device_event_data *);
} controller = { submit, poll_one }, *const USB = &controller;
#include "../loader/umi26_report.h"

void umi26_qemu_tick(unsigned status, unsigned stage, unsigned arrived, unsigned online)
{
    umi26_current = (struct umi26_progress_snapshot){status, stage, arrived, online};
    umi26_report_tick();
}
