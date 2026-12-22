// SPDX-License-Identifier: GPL-2.0-only
#include <assert.h>
#include <stdbool.h>
#include <stdio.h>

#include "port-policy.h"

enum { WAN, LAN1, LAN2, PORT_COUNT };

enum { MASK_COUNT = 1U << PORT_COUNT, ALL_PORTS = MASK_COUNT - 1 };

static unsigned int checks;

static int expected_port(unsigned int source)
{
	switch (source) {
	case 1:
		return WAN;
	case 2:
		return LAN1;
	case 3:
		return LAN2;
	default:
		return -1;
	}
}

static void test_ingress(unsigned int configured, unsigned int running)
{
	/* Six source bits, followed by four flags that must not affect routing. */
	for (unsigned int source = 0; source < 64; source++) {
		int port = expected_port(source);

		if (port >= 0 && !(configured & running & (1U << port)))
			port = -1;

		for (unsigned int flags = 0; flags < 16; flags++) {
			unsigned int word = (flags << 22) | (source << 16) | 1500;

			assert(sr7100_ingress_smac(word, configured, running) == port);
			checks++;
		}
	}
}

static void test_transition(unsigned int active, unsigned int port, bool opening)
{
	const unsigned int unchanged = 0xa5a5a5a5;
	unsigned int next = unchanged;
	unsigned int bit = 1U << port;
	bool already_open = (active & bit) != 0;
	int result = sr7100_port_transition(active, port, opening, &next);

	if (active > ALL_PORTS || port >= PORT_COUNT || already_open == opening) {
		assert(result == SR7100_PORT_INVALID);
		assert(next == unchanged);
	} else if (opening) {
		assert(next == (active | bit));
		assert(result == (active ? SR7100_PORT_ADDITIONAL_OPEN : SR7100_ENGINE_FIRST_OPEN));
	} else {
		assert(next == (active & ~bit));
		assert(result == (next ? SR7100_PORT_SHARED_CLOSE : SR7100_ENGINE_LAST_CLOSE));
	}
	checks++;
}

static void test_close_wan_with_lan_running(void)
{
	unsigned int active = 0;

	assert(sr7100_port_transition(active, WAN, true, &active) == SR7100_ENGINE_FIRST_OPEN);
	assert(sr7100_port_transition(active, LAN1, true, &active) == SR7100_PORT_ADDITIONAL_OPEN);
	assert(sr7100_port_transition(active, WAN, false, &active) == SR7100_PORT_SHARED_CLOSE);
	assert(active == (1U << LAN1));
	assert(sr7100_ingress_smac(2U << 16, ALL_PORTS, active) == LAN1);
	assert(sr7100_ingress_smac(1U << 16, ALL_PORTS, active) == -1);
	assert(sr7100_port_transition(active, LAN1, false, &active) == SR7100_ENGINE_LAST_CLOSE);
	assert(active == 0);
}

static void test_egress(void)
{
	assert(sr7100_egress_port(WAN) == 1);
	assert(sr7100_egress_port(LAN1) == 2);
	assert(sr7100_egress_port(LAN2) == 3);
	assert(sr7100_egress_port(PORT_COUNT) == -1);
	assert(sr7100_egress_port(~0U) == -1);
}

int main(void)
{
	for (unsigned int configured = 0; configured < MASK_COUNT; configured++) {
		for (unsigned int running = 0; running < MASK_COUNT; running++)
			test_ingress(configured, running);
	}

	/* Include invalid masks and port numbers. */
	for (unsigned int active = 0; active < 2 * MASK_COUNT; active++) {
		for (unsigned int port = 0; port < 8; port++) {
			test_transition(active, port, true);
			test_transition(active, port, false);
		}
	}

	test_close_wan_with_lan_running();
	test_egress();
	printf("%u Ethernet policy checks passed\n", checks);
	return 0;
}
