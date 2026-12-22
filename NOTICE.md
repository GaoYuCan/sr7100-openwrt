# 来源与许可证

- Linux、OpenWrt、LuCI、packages 源码的版本、来源及校验值见 `sources.lock.json`。通用补丁取自官方 OpenWrt 源码，板级差异保存在 `openwrt/target/linux/zx279133/patches-6.12/` 和 `openwrt/package/kernel/mt76/patches/`。
- ZX279133 时钟、GPIO、pinctrl、MDIO 和看门狗驱动参考 [cnjn 的 SR1010 内核 8aa6f460](https://github.com/cnjn/linux-mainline-zte-zxslc-sr1010/tree/8aa6f460730e2583ddd7e809363b9a0ecb8335a8)。三网口驱动在该内核和 [cnjn/immortalwrt](https://github.com/cnjn/immortalwrt/tree/73fb84bb33e94d71d701cbf05499e22c2afba0d9) 的基础上适配，保留原有 SPDX 声明。
- Zlion-Y/e2631-mainline-zx279128s 提供了早期引导调试思路；E2631 镜像不能用于 SR7100。
- 无线使用 OpenWrt 锁定的 backports 与 mt76，另附板级 EEPROM 强制校验补丁。无线驱动、MediaTek 固件分别遵循各自上游许可证。
- 根目录 `LICENSE` 为 GPL-2.0 的许可证文本。已有文件的 SPDX、版权与双许可证声明优先；本项目新增的适配代码、构建和测试脚本按 GPL-2.0-only 发布。文档按 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 发布。
- 不发布 NAND dump、原厂完整固件、PPU 微码、无线 EEPROM、设备密钥或订阅。运行所需 PPU 微码和本机校准数据须由设备所有者合法取得。

## 其他参考仓库

- https://github.com/Zlion-Y/e2631-mainline-zx279128s
- https://github.com/openwrt/openwrt
- https://github.com/openwrt/mt76
- https://github.com/vernesong/OpenClash
- https://github.com/MetaCubeX/mihomo
