// SPDX-License-Identifier: GPL-2.0-only
// Used only by the fixed first-stage Linux, before network drivers start.
#define _GNU_SOURCE
#include <fcntl.h>
#include <linux/reboot.h>
#include <stdio.h>
#include <sys/mount.h>
#include <sys/reboot.h>
#include <sys/syscall.h>
#include <unistd.h>

int main(void)
{
	const char args[] =
		"console=ttyAMA0,115200 earlycon=zteuart,0x10d0d000 rdinit=/init clk_ignore_unused";
	int kernel = open("/ram/Image", O_RDONLY | O_NOFOLLOW);
	int initrd = open("/ram/runtime.cpio", O_RDONLY | O_NOFOLLOW);
	if (kernel < 0 || initrd < 0) {
		perror("boot files");
		return 1;
	}
	if (syscall(SYS_kexec_file_load, kernel, initrd, sizeof(args), args, 0) < 0) {
		perror("kexec_file_load");
		return 1;
	}
	close(kernel);
	close(initrd);
	sync();
	if (umount("/overlay") < 0) {
		perror("Plugin unmount");
		return 1;
	}
	reboot(LINUX_REBOOT_CMD_KEXEC);
	perror("reboot kexec");
	return 1;
}
