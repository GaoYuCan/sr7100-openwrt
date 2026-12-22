// SPDX-License-Identifier: GPL-2.0-only
/* Exercise the driver's SPI NAND policy without a kernel or a controller. */
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

typedef uint64_t u64;
typedef uint8_t u8;

enum {
	SPI_MEM_NO_DATA,
	SPI_MEM_DATA_IN,
	SPI_MEM_DATA_OUT,
};

/* Only the fields used by the two policy headers are needed on the host. */
struct spi_mem_op {
	struct {
		unsigned int nbytes, buswidth, dtr, opcode;
	} cmd;

	struct {
		unsigned int nbytes, buswidth, dtr;
		u64 val;
	} addr;

	struct {
		unsigned int nbytes, buswidth, dtr;
	} dummy;

	struct {
		unsigned int nbytes, buswidth, dtr, dir;

		union {
			const void *out;
			void *in;
		} buf;
	} data;
};

#include "bounded-policy.h"

/* Independent expectations from the expanded SR7100 partition layout. */
enum {
	PAGE_BYTES = 2048,
	OOB_BYTES = 96,
	CACHE_BYTES = PAGE_BYTES + OOB_BYTES,
	PAGES_PER_BLOCK = 64,
	PAGE_COUNT = 65536,
	FIRST_PLUGIN_PAGE = 0x036c0000 / PAGE_BYTES,
};

enum {
	PROGRAM_LOAD = 0x02,
	PROGRAM_EXECUTE = 0x10,
	PAGE_READ = 0x13,
	SET_FEATURE = 0x1f,
	BLOCK_ERASE = 0xd8,
};

static unsigned int checks;

static void expect_access(const struct spi_mem_op *op, bool allowed)
{
	if (sr7100_sfc_storage_op(op) != allowed) {
		fprintf(stderr, "opcode=%#x address=%#llx length=%u width=%u dtr=%u expected %s\n",
			op->cmd.opcode, (unsigned long long)op->addr.val, op->data.nbytes,
			op->cmd.buswidth, op->cmd.dtr, allowed ? "allow" : "deny");
		exit(EXIT_FAILURE);
	}
	checks++;
}

static struct spi_mem_op page_command(unsigned int opcode)
{
	return (struct spi_mem_op) {
		.cmd = { .nbytes = 1, .buswidth = 1, .opcode = opcode },
		.addr = { .nbytes = 3, .buswidth = 1, .val = FIRST_PLUGIN_PAGE },
		.data = { .dir = SPI_MEM_NO_DATA },
	};
}

static void test_program_and_erase(void)
{
	struct spi_mem_op program = page_command(PROGRAM_EXECUTE);
	struct spi_mem_op erase = page_command(BLOCK_ERASE);

	for (unsigned int row = 0; row < PAGE_COUNT; row++) {
		bool in_plugin = row >= FIRST_PLUGIN_PAGE;
		bool block_start = row % PAGES_PER_BLOCK == 0;

		program.addr.val = row;
		erase.addr.val = row;
		expect_access(&program, in_plugin);
		expect_access(&erase, in_plugin && block_start);
	}
}

static void test_opcodes_with_page_address(void)
{
	struct spi_mem_op op = page_command(PAGE_READ);

	for (unsigned int opcode = 0; opcode <= UINT8_MAX; opcode++) {
		op.cmd.opcode = opcode;
		expect_access(&op, opcode == PAGE_READ || opcode == PROGRAM_EXECUTE ||
					   opcode == BLOCK_ERASE);
	}
}

static void test_feature_registers(void)
{
	u8 value;
	struct spi_mem_op op = {
		.cmd = { .nbytes = 1, .buswidth = 1, .opcode = SET_FEATURE },
		.addr = { .nbytes = 1, .buswidth = 1 },
		.data = { .dir = SPI_MEM_DATA_OUT, .nbytes = 1, .buswidth = 1, .buf.out = &value },
	};

	for (unsigned int reg = 0; reg <= UINT8_MAX; reg++) {
		op.addr.val = reg;
		for (unsigned int byte = 0; byte <= UINT8_MAX; byte++) {
			bool clear_protection = reg == 0xa0 && byte == 0;
			bool normal_config = reg == 0xb0 && byte < 0x20;

			value = byte;
			expect_access(&op, clear_protection || normal_config);
		}
	}
}

static void test_program_cache_bounds(void)
{
	u8 buffer[CACHE_BYTES + 1] = { 0 };
	struct spi_mem_op op = {
		.cmd = { .nbytes = 1, .buswidth = 1, .opcode = PROGRAM_LOAD },
		.addr = { .nbytes = 2, .buswidth = 1 },
		.data = { .dir = SPI_MEM_DATA_OUT, .buswidth = 1, .buf.out = buffer },
	};

	for (unsigned int column = 0; column <= CACHE_BYTES; column++) {
		op.addr.val = column;
		op.data.nbytes = 1;
		expect_access(&op, column < CACHE_BYTES);

		/* End exactly one byte beyond the cache, regardless of offset. */
		op.data.nbytes = CACHE_BYTES - column + 1;
		expect_access(&op, false);
	}
}

static void test_unsupported_bus_modes(void)
{
	struct spi_mem_op op = page_command(PROGRAM_EXECUTE);

	for (unsigned int width = 2; width <= 4; width++) {
		op.cmd.buswidth = width;
		expect_access(&op, false);
	}

	op.cmd.buswidth = 1;
	op.cmd.dtr = 1;
	expect_access(&op, false);
}

int main(void)
{
	test_program_and_erase();
	test_opcodes_with_page_address();
	test_feature_registers();
	test_program_cache_bounds();
	test_unsupported_bus_modes();
	printf("%u bounded NAND policy checks passed\n", checks);
	return 0;
}
