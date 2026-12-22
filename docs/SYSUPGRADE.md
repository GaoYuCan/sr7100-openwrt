# 系统升级与 LAN1 网页恢复

适用于已安装 A26、已扩容 Plugin、保留 A 槽只读系统的中兴巡天 BE5100。v2 在 Plugin 中保存一份运行系统，用固定的 Linux 救援环境处理故障。没有备用 OpenWrt，也不会自动退回旧版本。

**现有 A26 尚未安装救援环境，不能直接使用这些功能。** 本次只做本地开发和虚拟机验证。首次安装仍需串口、有线 TFTP、本机备份及引导封装。禁止把普通 FIT 或升级包直接写入原始 NAND。

## 故障时如何恢复

以下步骤用于已完成固定安装的机器。

1. 准备一份与本机发布密钥匹配的 `sr7100-sysupgrade.bin`。建议在电脑上保存最近一次可用的签名包。救援网络不提供互联网接入。
2. 若启动过程中机器卡死，断电重上电一次。发现系统文件缺失、签名错误、上次写入中断或上次启动未确认时，设备会留在救援系统。只有 LAN1 开启，不使用 WAN、LAN2 或 Wi-Fi。
3. 用网线将电脑直接接入 LAN1，先断开其他网络。电脑设为自动获取 IP，必要时重新连接网线或手动设为 `192.168.71.2/24`，无需设置网关和 DNS。
4. 打开 [http://192.168.71.1/](http://192.168.71.1/)。看到「恢复 OpenWrt 系统」后，选择解压出来的 `.bin` 文件，点击「上传并恢复」。如果只是上次启动时停电，可先点击「不写固件，重试启动现有系统」。重试前同样会验证签名和完整性。
5. 保持供电，等待设备自动重启，再用原来的管理地址访问 LuCI。若之前改过 LAN 地址，救援地址和日常地址可能不同。

![LAN1 网页恢复界面](recovery-web.png)

运行系统可用时，也可以从管理员终端执行 `/usr/sbin/sr7100-upgrade rescue`，随后正常重启进入救援页。该命令只做下次启动标记。它不适用于原 A26。

救援页使用明文 HTTP，无登录口令，仅限可信电脑直连。不要把 LAN1 接到共享交换机。上传需要匹配固定公钥的签名，允许重装以前签过的兼容版本。服务限制接收接口、浏览器来源、文件类型和大小，不允许上传任意分区文件。

## 日常升级

1. 在 LuCI 的「系统 → 备份 / 升级」下载配置备份，另存 OpenClash 配置、订阅和规则。LuCI 的普通备份不包含整个 Plugin。
2. 在 GitHub Actions 打开受信任的 main 构建，下载 `sr7100-sysupgrade-<提交号>`，解压并核对 `SHA256SUMS`。如果只有 `sr7100-components-*`，该次运行没有发布升级包。
3. 在「刷写新的固件」中只选择 `sr7100-sysupgrade.bin`，保留「保留配置」勾选，禁止强制升级。校验失败就停止。升级过程会断网和重启。
4. 重连原管理地址，检查系统版本、LAN、Wi-Fi、DNS 和 OpenClash。以下命令可以查看确认状态。

```sh
uname -r
cat /etc/openwrt_release
ls -la /overlay/sr7100-ota
logread | grep sr7100
```

正常完成后目录内有 `system/` 和 `release.pub`，没有 `incomplete`、`booting` 和 `rescue` 标记。v2 拒绝试验阶段的双目录布局和 v1 升级包。

## 启动与存储

| 位置 | 内容 | 日常升级时的处理 |
| --- | --- | --- |
| 两份 U-Boot 和 B 救援信息 | 原厂启动路径 | 保持不变 |
| A 启动区，6 MiB | 固定内核、设备树、LAN 驱动和微码、DHCP、网页、验签工具和公钥 | 保持不变 |
| 原 A26 只读系统，挂载为 `/rom` | OpenClash、依赖、原始 Mihomo 和网口微码 | 保持不变 |
| Plugin 下的 `sr7100-ota/system` | 唯一一份运行内核、SquashFS、签名清单 | 通过校验后替换 |
| Plugin 下的 `upper` 和 `sr7100-core` | 配置、账号、订阅、持久修改和当前压缩核心 | 保留 |

固定内核先附着原有 UBI 卷，检查布局、状态和签名。正常时先写入并同步 `booting`，用固定文件生成临时 initramfs，通过 kexec 进入运行内核。这条路径不会启动网口 DMA。运行内核将 SquashFS 复制到 tmpfs 的 `/runimage/root`，经逐字节比对后通过 loop 只读挂到 `/system`，使用 `lowerdir=/system:/rom` 和原有 `/overlay/upper` 组成根文件系统。若密码文件只存在于原系统，则首次挂载时复制到持久层。

每次启动由 procd 检查运行版本、uhttpd、dnsmasq、LAN、三个网口、无线 PHY 及已启用的 OpenClash 核心。连续两次正常才清除 `booting`。确认程序持续检测到异常约五分钟会请求重启。如果内核卡死或确认程序根本没运行，需要手动重新上电。系统已经确认之后才出现的故障，普通重启仍会尝试正常启动。

LuCI 的检查与恢复页共用 `userspace/ota/install.sh`。文件在内存中通过 fwtool、固定文件名、usign 清单及两份载荷的 SHA-256 校验。OpenWrt 的平台钩子确认当前 loop 设备位于内存中，在切换临时根之前写入并同步 `incomplete`，再删除旧系统文件。新系统写完后同步、重新验签并比对摘要，最后清除标记。安装中途断电时，下一次启动优先进入救援。网页安装也能回收中断时留下的临时文件。

单包最大 20 MiB，空间检查按包大小另留 4 MiB。当前包约 12 MiB，首次迁移约需 16 MiB 可用空间。运行时额外常驻约 7.5 MiB 内存存放只读根文件。请另行评估更新 Mihomo 时新旧压缩核心同时存在需要的 Plugin 空间。系统升级不更新固定救援内核、设备树、公钥和 OpenClash 整包，持久层中的同名文件仍优先于新版文件。

## 构建和签名

在 Linux 上按[构建说明](BUILD.md)完成正常 OpenWrt 构建。仅在首次部署时生成密钥。后续版本沿用同一把密钥，私钥单独离线备份，不得提交或放入发布包。

```sh
export PATH="$PWD/build/openwrt/staging_dir/host/bin:$PATH"
umask 077
mkdir -p private/signing
test ! -e private/signing/release.key && test ! -e private/signing/release.pub &&
  usign -G -s private/signing/release.key -p private/signing/release.pub -c "SR7100 release signing"
python3 tools/sysupgrade.py --key private/signing/release.key
(cd out/upgrade && sha256sum sr7100-sysupgrade.bin > SHA256SUMS)
python3 tests/qemu/test-ota.py out/upgrade/sr7100-sysupgrade.bin private/signing/release.pub
```

包格式为 `sr7100-single-v2`，支持本项目 OpenWrt 25.12.x 和 Linux 6.12.x。GitHub Actions Secret `SR7100_USIGN_KEY` 应保存配套 usign 私钥原文。限制主分支工作流和构建脚本的修改权限。只有 main 的 push 或手动构建使用该密钥。PR、标签和缺少密钥的构建只上传公开组件，虚拟机测试用的临时密钥和测试包不上传。

## 构建固定救援环境

本次使用 ARM64 Debian、静态 BusyBox（需支持 insmod、udhcpd、cpio -o、switch_root）、ARM64 GCC、musl-gcc、u-boot-tools 与设备树工具。准备本机 installed 模式设备树和 PPU 微码。DTB 含本机 EEPROM 和 MAC。以下文件都不随 GitHub 构建发布。

```sh
sh tools/build-boot-kernel.sh
python3 tools/build-recovery.py --public-key private/signing/release.pub \
  --dtb private/installed/board.dtb --microcode private/mcode_mtk7992.bin \
  --seed-image out/upgrade/sr7100-sysupgrade.bin
dumpimage -T flat_dt -p 1 -o private/rescue.cpio.gz private/recovery/recovery.itb
set -- build/boot-kernel/Image.gz private/rescue.cpio.gz out/upgrade/sr7100-sysupgrade.bin
python3 tests/qemu/test-recovery.py "$@"
python3 tests/qemu/test-recovery.py "$@" --dhcp
python3 tests/qemu/test-handoff.py "$@"
```

`migration.itb` 只供首次 TFTP 内存启动。串口输入 `SEED` 才开始附着 UBI 和部署首份系统。`recovery.itb` 是固定救援环境的普通 FIT，可先用 TFTP 进行 RAM 测试。两者都不是原厂 NAND 封装。固定安装仍需要同机引导封装、版本头、备份和写回演练，见[恢复说明](RECOVERY.md)。

正式迁移前应在串口环境验证两次备份哈希、真实 LAN1 收发、DHCP、网页重装、内核交接、三网口、双频无线、OpenClash、冷启动及下一次 LuCI 升级。固定启动区自身损坏、硬件故障、Plugin 无法挂载、原 A26 只读层损坏或持久配置本身导致反复失败，都不能依靠网页重装一份系统解决。救援程序不会自动格式化 Plugin 或重置配置。
