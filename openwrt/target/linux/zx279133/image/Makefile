# SPDX-License-Identifier: GPL-2.0-only
include $(TOPDIR)/rules.mk
include $(INCLUDE_DIR)/image.mk

# Private calibration and the vendor boot envelope are assembled off CI.
define Device/zte_sr7100
  DEVICE_VENDOR := ZTE
  DEVICE_MODEL := SR7100
  DEVICE_ALT0_VENDOR := ZTE
  DEVICE_ALT0_MODEL := BE5100
  KERNEL_NAME := Image
  KERNEL := kernel-bin | gzip
  KERNEL_SUFFIX := -Image.gz
  KERNEL_INSTALL := 1
  FILESYSTEMS := squashfs
  IMAGES := rootfs.bin
  IMAGE/rootfs.bin := append-rootfs
endef
TARGET_DEVICES += zte_sr7100

$(eval $(call BuildImage))
