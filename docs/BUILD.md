# 构建与集成

## 从官方源码构建

当前基线为 OpenWrt 25.12.7、Linux 6.12.122、backports 6.18.67 和 mt76 `39c960c3`。在区分大小写的 Linux 文件系统中，以普通用户使用路径不含空格的干净工作目录。Ubuntu 24.04 的依赖安装命令见 [工作流](../.github/workflows/openwrt.yml)。

```sh
sh tests/run.sh
JOBS=4 sh tools/build-openwrt.sh
(cd out/public && sha256sum -c SHA256SUMS)
```

1. `prepare-openwrt.py` 校验官方源码和两个 feed 的 SHA-256，核对 `feeds.conf.default` 指定的提交，生成 `build/openwrt/`。
2. `openwrt/target/linux/zx279133/files/` 的源码随平台复制到 Linux 源码树。官方构建系统依次应用 generic 的 backport、pending、hack，再应用本机的 4 份补丁，分别接入平台、串口、PCIe 和 SPI NAND。
3. 网口源码来自 `openwrt/package/kernel/sr7100-ethernet/src/`，由 `kmod-sr7100-ethernet` 编译并按 PHY、网口的顺序加载。无线补丁排在官方 mt76 补丁之后。启动时板级网络脚本将 `lan1`、`lan2` 放进 LAN，`wan` 单独配置。
4. 更新软件源后载入 `configs/sr7100.config`，运行 `make defconfig` 并逐项比对。仅检查配置可用 `sh tools/build-openwrt.sh --configure-only`。配置通过后可在 `build/openwrt/` 中运行 `make -j4 download` 和 `make -j4 world`，再回仓库根目录运行 `python3 tools/collect-openwrt.py`。
5. 收集脚本检查 ARM64 镜像、分区大小上限、内核必选项、软件包清单和 SquashFS 内容。CI 发布 `out/public/`，并在 ARM64 虚拟机测试升级。main 配置密钥后另发签名升级包，见[系统升级](SYSUPGRADE.md)。源码树和输出目录已存在时脚本会停止，请在新工作目录重建，或先移走旧目录。

| 公开文件 | 用途 |
| --- | --- |
| `Image.gz` | 压缩内核，尚未加入 DTB 和 initramfs |
| `rootfs.squashfs` | 带匹配模块、LuCI、uhttpd、firewall4、dnsmasq-full、wpad 和 MT7992 固件的基础系统 |
| `packages.manifest`、`kernel.config`、`sr7100.config`、`sources.lock.json` | 对照软件包版本、内核配置、设备选项及上游来源 |
| `README.txt`、`SHA256SUMS` | 组装限制及文件校验 |

公开构建没有集成 OpenClash、Mihomo、本机 EEPROM、私有 DTB、PPU 微码或个人配置。内核压缩文件小于 6 MiB 只满足初步大小检查，最终启动包仍要核算引导头、设备树、initramfs 和 NAND 坏块。禁止将这两个组件直接用于 LuCI 升级或原始分区写入。

## 更新 25.12 系列

```sh
python3 tools/update-sources.py 25.12.7
git diff -- sources.lock.json
```

将示例版本换成要跟进的正式版。脚本从 OpenWrt 标签解析提交，从官方的内核和 feed 定义读取对应版本，再生成锁文件。无线驱动版本由该发行版的 mac80211 和 mt76 软件包确定。先审核提交、下载来源和哈希，再用新的工作目录运行构建并对比 `packages.manifest`。若内核新增选项导致非交互编译失败，在已准备工具链的源码树运行 `make kernel_oldconfig`，检查选项和分区相关配置后，将更新的 `target/linux/zx279133/config-6.12` 同步回仓库的 `openwrt/` 目录。跨内核系列时还需移植平台配置和补丁。工作流不会追踪浮动分支、登录路由器或自动安装更新。

## 单独编译驱动

完整构建后，可以在已生成的源码树中重新编译网口和无线模块。以下命令会重新编译构建目录里的源码。修改仓库中的驱动或补丁后，需先同步到构建目录或从干净目录重新构建。

```sh
for package in sr7100-ethernet mt76; do
    make -C build/openwrt "package/kernel/$package/clean"
    make -C build/openwrt "package/kernel/$package/compile" V=s
done
```

## 设备树与专用输入

`openwrt/target/linux/zx279133/dts/sr7100-ram.dts` 引用同目录下的 `zx279133.dtsi` 和 `zx279133-pcie.dtsi`，描述板级内存、网口、闪存和无线设备。`sr7100-installed.dts` 仅变更 SFC compatible 以及 Plugin 的可写属性。历史 compatible 中的 `f35sqa` 是最初样本命名，不代表实机 NAND 型号。

`tools/compile-dts.py` 要求 7680 字节、MT7992 ID 的本机 EEPROM。长度和 ID 只能排除明显错误，不能证明校准参数属于当前 PCB。读出来源必须由使用者确认。私有 DTB 中包含 EEPROM，不提供公开预编译 DTB。

以太网还需要原厂用户空间使用的 `mcode_mtk7992.bin`，在系统内放到 `/lib/firmware/zte/sr7100/mcode_mtk7992.bin`。驱动通过 `request_firmware()` 装载。仓库不捆绑这个原厂微码。无线 WM/WA/DSP/ROM patch 从锁定 mt76 源码的 `firmware/mt7996/` 获取，并遵守相应固件许可证。

## 用户空间

原实机使用 OpenWrt 25.12.5 armsr/armv8 rootfs，加 LuCI、firewall4、dnsmasq-full、wpad-mbedtls、wifi-scripts、ucode-mod-digest、OpenClash 及其依赖。这里公开的是硬件相关集成代码，**没有把当时的私有 rootfs 和所有软件包缓存作为公开固件发布**。

安装时需要将自己准备的 rootfs 与匹配模块组装，并准备自己的网络、管理员密码、无线密码、地区码和代理配置。三口设备名为 `wan`、`lan1`、`lan2`；后两者加入 `br-lan`，WAN 单独配置 DHCP 或自己使用的接入方式。MT7992 是一个 `phy0` 下的两个 radio index，2.4 GHz/5 GHz 分别为 0/1。本机使用 CN；地区码应与实际所在地一致。

根文件系统与启动包分离：

1. `rootfs.squashfs` 位于只读 A rootfs 分区。
2. 小型 initramfs 包含 BusyBox、musl 依赖、`userspace/boot/ubi-control.c` 编译出的 `/bin/sr7100-plugin-ubi` 和 `init-installed`。
3. `userspace/boot/boot.its` 组装内核、小 initramfs 与板级 DTB。
4. RAM 版本使用 `init-ram`，在 initramfs 中另附 `rootfs.squashfs`，所有 NAND 阵列写操作拒绝。

FIT 模板不是原厂可刷格式。正式 NAND 启动还涉及原厂定位标记、加密载荷、版本头 CRC、槽位和内存窗口校验，见 [RECOVERY.md](RECOVERY.md)。本仓库不会输出可以盲刷的通用升级包。

## Mihomo 持久化

在已装有匹配 OpenClash 的**离线 rootfs**上运行：

```sh
GOOS=linux GOARCH=arm64 CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" \
  -o build/sr7100-core-gateway userspace/openclash/core-gateway.go
python3 tools/install-core-hooks.py build/rootfs \
  --fallback-core private/mihomo-arm64 \
  --dashboard-gateway build/sr7100-core-gateway
```

适配基于 OpenClash 0.47.156 的脚本结构。安装器核对锚点，不匹配时停止，不能静默假设任意新版插件都兼容。

将 `small_flash_memory` 设为 1，核心在 RAM 执行；只读回退核心放在 `/usr/share/sr7100/openclash/core/clash_meta`。`sr7100-core-store` 把当前压缩核心保存在 `/overlay/sr7100-core/`，要求 UBIFS 和 `sr7100-plugin-expanded-v2` 布局标记。提交前运行新核心校验当前配置，提交后删除旧归档；临时更新期间仍需容纳新旧两份归档，空间不足会拒绝更新并保留当前版本。

`openclash-runtime` 在服务启动时恢复 Plugin 核心，不可用则补入只读核心。GeoSite 和 Country.mmdb 可由自己的镜像提供；`Country.mmdb.gz` 种子路径为 `/etc/sr7100/openclash/`。完整 OpenClash 包升级可能替换定制脚本，不在本次兼容性保证内。

可选的 `--dashboard-gateway` 启用 MetaCubeXD 稳定版更新。procd 启动两个进程，Mihomo 控制接口监听 `127.0.0.1:19090`，网关在原控制端口处理 `POST /upgrade`，其余请求和 WebSocket 转发给核心。沿用 OpenClash 的控制密钥和防火墙限制，需配置非空控制密钥及可用的 HTTP 代理端口。网关通过当前代理下载 GitHub 官方 ARM64 稳定版，核对发布文件的 SHA-256，测试运行配置，切换核心并检查版本后才提交 Plugin 指针。升级时需留出至少 72 MiB tmpfs 空间和压缩包大小加 3 MiB 的 Plugin 空间。

DNS 覆写脚本为未指定出口的 Google DoH 备用地址 `8.8.8.8` 和 `8.8.4.4` 添加 `#RULES`，由当前订阅的规则选择出口。请清空这两项的指定代理组，并保留节点域名的独立解析。若订阅将这两个地址指定直连，仍需检查该出口是否可用。

测试命令：

```sh
sh tests/run.sh
```

测试包括 NAND 每页写入边界、端口来源与共享生命周期、核心配置拒绝/空间不足/损坏归档/八个提交边界强制终止。这些是软件故障注入，不能等同于真实 NAND 在任意时刻断电都安全。
