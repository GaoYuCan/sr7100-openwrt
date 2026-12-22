# 中兴巡天 BE5100 OpenWrt 适配

中兴巡天 BE5100 的原厂系统标识为 `SR7100`。本项目基于 **OpenWrt 25.12.7 / Linux 6.12.122**，在官方源码上添加 ZX279133 平台支持、三网口驱动和 MT7992 无线补丁。

> [!WARNING]
> **原厂系统和旧版 A26 均不能直接刷入本仓库的升级包。** 首次迁移需要串口、有线 TFTP、本机备份和适配原厂引导格式的镜像。新版升级与救援流程已通过 ARM64 虚拟机测试，尚未在真机上完成迁移验证。

## 适配进度

| 版本 | 验证范围 |
| --- | --- |
| OpenWrt 25.12.5 / Linux 6.12.94 | 在一台 BE5100 上验证了冷启动、三网口收发、WAN DHCP 与 NAT、双频 Wi-Fi、LuCI、配置持久化和 OpenClash 核心更新 |
| OpenWrt 25.12.7 / Linux 6.12.122 | 已完成本地构建。在 ARM64 虚拟机中验证了签名升级、内核切换、配置保留、升级中断后的网页重装和 LAN1 DHCP |

长期稳定性、极限吞吐、完整 IPv6 和真实 PPPoE 接入仍待实测。详见[验证记录](docs/VALIDATION.md)。

## 硬件

| 项目 | 规格 |
| --- | --- |
| SoC | 中兴 ZX279133，双核 Cortex-A53 |
| 内存 | 512 MiB DDR3 |
| 闪存 | 样机为 128 MiB Winbond SPI NAND，擦除块 128 KiB，数据页 2 KiB |
| 无线 | MediaTek MT7992，PCIe Gen3 ×2，驱动为 mt76 |
| 有线 | WAN、LAN1、LAN2 共享 DMA，依次对应 SMAC0、SMAC1、SMAC2 和 PHY 地址 `0x0a`、`0x0b`、`0x0c` |

## 系统升级与恢复

新版采用单系统和固定救援环境。两份原厂 U-Boot 和 B 槽引导信息保留，原 B 槽的系统空间并入 Plugin。Plugin 扩容后的原始容量为 73.25 MiB。

| 存储位置 | 内容 | 日常升级 |
| --- | --- | --- |
| A 槽启动区 | 救援内核、设备树、有线驱动、恢复网页和验签公钥 | 保留 |
| A26 只读根文件系统 | OpenClash 及其依赖、备用 Mihomo 核心、网口微码 | 保留 |
| Plugin | 运行内核、驱动和 SquashFS 根文件系统 | 替换 |
| Plugin 持久层 | 网络配置、账号、订阅、规则和当前 Mihomo 核心 | 保留 |

完成首次迁移后，在 LuCI 的「系统 → 备份 / 升级」中上传与本机公钥匹配的 `sr7100-sysupgrade.bin`，勾选「保留配置」。升级前请单独备份 OpenClash 配置，并在电脑上保存一份可用的签名包。

设备没有第二份可自动回退的 OpenWrt。若升级写入中断或上次启动未通过健康检查，下次启动会进入救援环境。用网线直连 LAN1，自动获取 IP 后打开 [http://192.168.71.1/](http://192.168.71.1/) 重新上传签名包。救援环境只启用 LAN1。

- [分区布局、备份与恢复](docs/RECOVERY.md)
- [首次迁移、LuCI 升级与 LAN1 网页救援](docs/SYSUPGRADE.md)

## GitHub Actions 构建

在 [SR7100 OpenWrt](https://github.com/GaoYuCan/sr7100-openwrt/actions/workflows/openwrt.yml) 页面选择 **Run workflow** 可手动构建。向 `main` 推送、向 `main` 发起 PR 或推送 `v*` 标签也会触发构建。构建产物保留 14 天。

| 下载项 | 用途 |
| --- | --- |
| `sr7100-components-<提交号>` | 包含内核、根文件系统、配置、软件包清单和校验值，供本地组装，不能直接刷写 |
| `sr7100-sysupgrade-<提交号>` | 包含签名升级包和 `SHA256SUMS`，仅供已迁移且公钥匹配的设备使用 |

只有配置了 `SR7100_USIGN_KEY` 的 `main` 分支推送或手动构建才会发布签名升级包。公开构建不包含本机 EEPROM、MAC 地址、原厂 PPU 微码或私钥。

## 本地构建

按[构建指南](docs/BUILD.md)安装依赖，在区分大小写、路径不含空格的 Linux 工作目录中以普通用户执行。

```sh
sh tests/run.sh
JOBS=4 sh tools/build-openwrt.sh
(cd out/public && sha256sum -c SHA256SUMS)
```

只检查配置可在干净目录执行 `sh tools/build-openwrt.sh --configure-only`。生成[设备树](docs/BUILD.md#设备树与专用输入)时，先将本机 EEPROM 放入 `private/`，并把下方示例 MAC 替换为本机地址。

```sh
python3 tools/compile-dts.py --mode ram \
  --eeprom private/mt7992-eeprom.bin --mac 02:00:00:00:00:01
```

输出的 `out/sr7100-ram.dtb` 包含本机校准数据，仅供本机 RAM 启动测试，请勿上传。

## 源码目录

| 路径 | 内容 |
| --- | --- |
| [openwrt/target/linux/zx279133/](openwrt/target/linux/zx279133/) | SoC 驱动、设备树、内核配置、平台补丁和镜像规则 |
| [openwrt/package/kernel/](openwrt/package/kernel/) | 三网口与 PHY 驱动包、mt76 校准补丁 |
| [configs/](configs/) | 主系统软件包选择和救援内核配置 |
| [userspace/boot/](userspace/boot/) | 启动脚本、FIT 模板和 UBI 工具 |
| [userspace/ota/](userspace/ota/) | 系统升级、启动确认和网页救援 |
| [userspace/openclash/](userspace/openclash/) | Mihomo 核心持久化、面板升级和 DNS 配置 |
| [tools/](tools/) | 源码准备、编译和打包 |
| [tests/](tests/) | 离线测试和 ARM64 QEMU 测试 |

## 来源与许可证

本项目参考了 cnjn 的 ZX279133 / SR1010 适配。上游项目及许可证见 [NOTICE.md](NOTICE.md)，构建所用的源码版本与校验值见 [sources.lock.json](sources.lock.json)。
