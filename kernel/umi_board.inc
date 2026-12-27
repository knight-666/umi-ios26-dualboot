/* UMI (SM8250) compile-time limits, used only for the UMI experimental
 * configuration. The live boot loader still determines the enabled CPUs. */
#ifdef ARM64_BOARD_CONFIG_UMI
#define MAX_L2_CLINE 6
#define MAX_CPUS 8
#define MAX_CPU_CLUSTERS 3
#define ARM_ARCH_TIMER 1
/* No Apple MONITOR_SET_ENTRY ABI. PSCI idle/resume still needs a driver. */
#define NO_MONITOR 1
#define __ARM_ARCH__ 8
#define __ARM_VMSA__ 8
#define __ARM_VFP__ 4
#define __ARM_COHERENT_CACHE__ 1
#define __ARM_DEBUG__ 7
#define __ARM_PAN_AVAILABLE__ 1
#define __ARM_16K_PG__ 1
#define __ARM64_PMAP_SUBPAGE_L1__ 1
#define HAS_GIC_V3 1
#define GIC_SPURIOUS_IRQ 1023
#define GICR_PE_SIZE 0x20000
#define GICD_CTLR 0x0
#define GICD_CTLR_ENABLEGRP0 0x1
#define GICR_TYPER 0x8
#define GICR_WAKER 0x14
#define GICR_IGROUPR0 0x10080
#define GICR_ISENABLER0 0x10100
#define GICR_TYPER_AFFINITY_VALUE_SHIFT 32
#define GICR_TYPER_LAST 0x10
#define GICR_WAKER_PROCESSORSLEEP 0x2
#define GICR_WAKER_CHILDRENASLEEP 0x4
#define ICC_CTLR_EOIMODE 0x1
#define ICC_SRE_SRE 0x1
#endif
