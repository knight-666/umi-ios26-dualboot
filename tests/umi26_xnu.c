/* Compile with an Apple ARM64 target. Use the kernel's native pointers and
 * unsigned long here, even when the EFI compiler has a different data model. */
#include <stdint.h>
#include <stddef.h>
#include "abi.inc"
enum { umi_capacity = BOOT_LINE_LENGTH };
#undef BOOT_LINE_LENGTH

#define boot_args xnu_boot_args
#include "apple.inc"
#undef boot_args

_Static_assert(umi_capacity == BOOT_LINE_LENGTH, "command line capacity");
_Static_assert(sizeof(struct boot_args) == sizeof(xnu_boot_args), "whole handoff");
_Static_assert(sizeof(struct boot_video) == sizeof(Boot_Video), "video mode");

#define SAME(a, b) \
    _Static_assert(offsetof(struct boot_args, a) == offsetof(xnu_boot_args, b), #a " offset"); \
    _Static_assert(sizeof(((struct boot_args *)0)->a) == sizeof(((xnu_boot_args *)0)->b), #a " width")
SAME(revision, Revision);
SAME(version, Version);
SAME(virtBase, virtBase);
SAME(physBase, physBase);
SAME(memSize, memSize);
SAME(topOfKernelData, topOfKernelData);
SAME(video, Video);
SAME(video.v_baseAddr, Video.v_baseAddr);
SAME(video.v_display, Video.v_display);
SAME(video.v_rowBytes, Video.v_rowBytes);
SAME(video.v_width, Video.v_width);
SAME(video.v_height, Video.v_height);
SAME(video.v_depth, Video.v_depth);
SAME(machineType, machineType);
SAME(deviceTreeP, deviceTreeP);
SAME(deviceTreeLength, deviceTreeLength);
SAME(commandLine, CommandLine);
SAME(bootFlags, bootFlags);
SAME(memSizeActual, memSizeActual);
