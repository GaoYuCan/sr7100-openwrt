# SPDX-License-Identifier: GPL-2.0-only
include $(TOPDIR)/rules.mk

ARCH:=aarch64
BOARD:=zx279133
BOARDNAME:=ZTE ZX279133
FEATURES:=fpu gpio nand pci pcie squashfs
SUBTARGETS:=generic
KERNEL_PATCHVER:=6.12
KERNELNAME:=Image

include $(INCLUDE_DIR)/target.mk

DEFAULT_PACKAGES += kmod-sr7100-ethernet kmod-mt7992-firmware wpad-mbedtls

$(eval $(call BuildTarget))
