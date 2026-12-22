# SPDX-License-Identifier: GPL-2.0-only
include $(TOPDIR)/rules.mk
include $(INCLUDE_DIR)/kernel.mk

PKG_NAME:=sr7100-ethernet
PKG_RELEASE:=1
PKG_LICENSE:=GPL-2.0-only

include $(INCLUDE_DIR)/package.mk

define KernelPackage/sr7100-ethernet
  SUBMENU:=Network Devices
  TITLE:=ZTE SR7100 shared Ethernet and GEPHY
  DEPENDS:=@TARGET_zx279133
  FILES:=$(PKG_BUILD_DIR)/sr7100-gephy.ko $(PKG_BUILD_DIR)/zx279133.ko
  AUTOLOAD:=$(call AutoLoad,35,sr7100-gephy zx279133)
endef

define Build/Compile
	$(KERNEL_MAKE) M="$(PKG_BUILD_DIR)" CONFIG_ZTE_ZX279133_ETH=m modules
endef

$(eval $(call KernelPackage,sr7100-ethernet))
