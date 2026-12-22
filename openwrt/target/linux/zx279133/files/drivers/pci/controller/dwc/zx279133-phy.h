/* SPDX-License-Identifier: GPL-2.0-only */
#ifndef ZX279133_PHY_H
#define ZX279133_PHY_H

#include <linux/io.h>

/* Partial bring-up helper only; not a registered platform driver. */
void zx279133_pcie_phy_program_x2(void __iomem *phy);
int zx279133_pcie_phy_wait_x2(void __iomem *csr);

#endif
