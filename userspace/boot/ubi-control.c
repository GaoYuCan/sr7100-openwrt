/* SPDX-License-Identifier: GPL-2.0-only
 * Plugin only. Normal boot never creates volumes or erases a filesystem.
 * Provisioning requires a separately erased partition and an explicit mode.
 */
#define _FILE_OFFSET_BITS 64
#include <errno.h>
#include <fcntl.h>
#include <mtd/ubi-user.h>
#include <mtd/mtd-user.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

#define PLUGIN_BYTES 0x4940000UL
#define BLOCK_BYTES 0x20000
#define PAGE_BYTES 2048
#define UBI_EC_MAGIC 0x55424923
#define UBI_EC_CRC_OFFSET 60

static void die(const char *s)
{
	perror(s);
	exit(1);
}

static unsigned long number(const char *path)
{
	unsigned long n;
	FILE *f = fopen(path, "r");

	if (!f)
		die(path);
	if (fscanf(f, "%lu", &n) != 1) {
		errno = EINVAL;
		die(path);
	}
	fclose(f);
	return n;
}

static unsigned long attribute(int mtd, const char *name)
{
	char path[128];

	snprintf(path, sizeof(path), "/sys/class/mtd/mtd%d/%s", mtd, name);
	return number(path);
}

static uint32_t be32(const unsigned char *p)
{
	return (uint32_t)p[0] << 24 | (uint32_t)p[1] << 16 | (uint32_t)p[2] << 8 | p[3];
}

static uint32_t ubi_crc(const unsigned char *p, size_t n)
{
	uint32_t c = ~0U;

	while (n--) {
		c ^= *p++;
		for (int k = 0; k < 8; k++)
			c = (c >> 1) ^ (0xedb88320U & (0U - (c & 1)));
	}
	return c;
}

static int find_plugin(void)
{
	int found = -1;

	for (int i = 0; i < 32; i++) {
		char path[128], name[80];
		snprintf(path, sizeof path, "/sys/class/mtd/mtd%d/name", i);
		FILE *f = fopen(path, "r");

		if (!f)
			continue;
		int match = fgets(name, sizeof name, f) && !strcmp(name, "Plugin\n");
		fclose(f);
		if (match) {
			if (found >= 0) {
				errno = EINVAL;
				die("duplicate Plugin");
			}
			found = i;
		}
	}
	if (found < 0 || attribute(found, "size") != PLUGIN_BYTES ||
	    attribute(found, "erasesize") != BLOCK_BYTES ||
	    attribute(found, "writesize") != PAGE_BYTES) {
		errno = EINVAL;
		die("unexpected Plugin geometry");
	}
	return found;
}

/* The VID header occupies page 1. Volume data begins on page 2. */
static bool valid_ec_header(const unsigned char *page)
{
	return be32(page) == UBI_EC_MAGIC && page[4] == 1 && be32(page + 16) == PAGE_BYTES &&
	       be32(page + 20) == 2 * PAGE_BYTES &&
	       be32(page + UBI_EC_CRC_OFFSET) == ubi_crc(page, UBI_EC_CRC_OFFSET);
}

/* Bad blocks are skipped using the MTD API; short reads are fatal. */
static void inspect(int mtd, bool *blank, bool *valid_ec)
{
	char path[64];
	unsigned char buf[PAGE_BYTES];
	*blank = true;
	*valid_ec = false;
	snprintf(path, sizeof path, "/dev/mtd%d", mtd);
	int fd = open(path, O_RDONLY);

	if (fd < 0)
		die(path);
	for (loff_t block = 0; block < (loff_t)PLUGIN_BYTES; block += BLOCK_BYTES) {
		int bad = ioctl(fd, MEMGETBADBLOCK, &block);

		if (bad < 0)
			die("bad-block query");
		if (bad)
			continue;
		for (unsigned page = 0; page < BLOCK_BYTES / PAGE_BYTES; page++) {
			if (pread(fd, buf, sizeof buf, block + page * PAGE_BYTES) !=
			    (ssize_t)sizeof buf) {
				errno = EIO;
				die("Plugin read");
			}
			for (unsigned j = 0; j < sizeof buf; j++)
				if (buf[j] != 255)
					*blank = false;
			if (page == 0 && valid_ec_header(buf))
				*valid_ec = true;
		}
	}
	close(fd);
}

static void attach_plugin(int mtd)
{
	struct ubi_attach_req req = {
		.ubi_num = 0,
		.mtd_num = mtd,
		.max_beb_per1024 = 20,
		.disable_fm = 1,
	};
	int fd = open("/dev/ubi_ctrl", O_RDWR);

	if (fd < 0)
		die("ubi_ctrl");
	if (ioctl(fd, UBI_IOCATT, &req) < 0)
		die("UBI attach");
	close(fd);
}

static void create_overlay(void)
{
	struct ubi_mkvol_req volume = {
		.vol_id = 0,
		.alignment = 1,
		.vol_type = UBI_DYNAMIC_VOLUME,
		.name = "rootfs_data",
		.name_len = sizeof("rootfs_data") - 1,
	};
	unsigned long blocks, block_size;
	int fd;

	if (number("/sys/class/ubi/ubi0/volumes_count")) {
		errno = EBUSY;
		die("existing volumes");
	}

	blocks = number("/sys/class/ubi/ubi0/avail_eraseblocks");
	block_size = number("/sys/class/ubi/ubi0/eraseblock_size");
	if (blocks < 17 || blocks > PLUGIN_BYTES / BLOCK_BYTES ||
	    block_size != BLOCK_BYTES - 2 * PAGE_BYTES) {
		errno = EINVAL;
		die("UBI geometry");
	}

	volume.bytes = (int64_t)blocks * block_size;
	fd = open("/dev/ubi0", O_RDWR);
	if (fd < 0 || ioctl(fd, UBI_IOCMKVOL, &volume) < 0)
		die("create rootfs_data");
	close(fd);
}

int main(int argc, char **argv)
{
	bool initialize = argc == 2 && !strcmp(argv[1], "initialize-erased");
	if (argc != 2 || (!initialize && strcmp(argv[1], "attach"))) {
		fputs("usage: sr7100-plugin-ubi attach | initialize-erased\n", stderr);
		return 2;
	}
	int mtd = find_plugin();
	bool blank, valid;

	/* Reserve UBI 0 exclusively for this overlay, never detach other devices. */
	if (access("/sys/class/ubi/ubi0", F_OK) == 0) {
		errno = EBUSY;
		die("UBI 0 already attached");
	}
	inspect(mtd, &blank, &valid);
	if (initialize ? !blank : (blank || !valid)) {
		errno = EINVAL;
		die("Plugin is not in the expected provisioning/UBI state");
	}
	attach_plugin(mtd);
	if (initialize)
		create_overlay();
	puts(initialize ? "PLUGIN_INITIALIZED" : "PLUGIN_ATTACHED");
	return 0;
}
