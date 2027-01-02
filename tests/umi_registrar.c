/* ABI unit test only. The caller supplies distinct opaque identities, with
 * no memory behind them. No policy table or executable callback exists. */
#include <libkern/libkern.h>
#include <libkern/img4/interface.h>
#include <libkern/amfi/amfi.h>
#include "umi26_trust_abi.h"

void test_image(const img4_interface_t *p);
void test_integrity(const amfi_t *p);
void test_entitlements(const CEKernelAPI_t *p);

void test_image(const img4_interface_t *p) { img4_interface_register(p); }
void test_integrity(const amfi_t *p) { amfi_interface_register(p); }
void test_entitlements(const CEKernelAPI_t *p) { amfi_core_entitlements_register(p); }
