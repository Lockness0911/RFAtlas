# Hardware compatibility

RF Atlas v0.45.4 uses the packaged Phase037 RTL8852CU driver. USB attach on Windows uses usbipd-win. The compiled module exposes nine USB aliases.

Only one adapter is hardware verified. Other listed adapters are experimental.

## Verified hardware

| VID:PID | Adapter | Chipset | Bands | Status |
|---------|---------|---------|-------|--------|
| `35bc:0102` | TP-Link Archer TXE70UH | RTL8852CU | 2.4 / 5 / 6 GHz | Hardware verified |

Verification used this adapter on Windows 11 x64 with WSL2 kernel `6.18.58.1-microsoft-standard-WSL2`.

## Experimental compatibility

These IDs are present in the Phase037 module and in the launcher attach list. They have not been hardware-verified for RF Atlas v0.45.4.

| VID:PID | Adapter | Chipset | Bands | Status |
|---------|---------|---------|-------|--------|
| `35bc:0101` | TP-Link Archer TX50UH V1 | RTL8852CU | 2.4 / 5 GHz | Experimental |
| `35b2:0502` | TP-Link Archer TXE70UH | RTL8852CU | 2.4 / 5 / 6 GHz | Experimental |
| `3574:6251` | Sihai Lianzong RTL8852C | RTL8852CU | 2.4 / 5 / 6 GHz | Experimental |
| `2c4e:0127` | Mercusys MA86XH | RTL8852CU | 2.4 / 5 / 6 GHz | Experimental |
| `0db0:991d` | MSI AXE5400 | RTL8852CU | 2.4 / 5 / 6 GHz | Experimental |
| `0bda:c85d` | Realtek RTL8852C USB | RTL8852CU | 2.4 / 5 / 6 GHz | Experimental |
| `0bda:c832` | Realtek RTL8832CU USB | RTL8832CU | 2.4 / 5 GHz | Experimental |
| `0bda:c85a` | Realtek RTL8852C USB | RTL8852CU | 2.4 / 5 / 6 GHz | Experimental |

`35bc:0101` and `0bda:c832` are dual-band. RF Atlas does not present 6 GHz as supported for those adapters. Other experimental adapters may list 6 GHz from chipset or product capability.

If more than one compatible adapter is present, start the launcher with `--adapter vid:pid`.

## Driver and kernel

| Item | Value |
|------|--------|
| Driver profile | Phase037 |
| Module | `8852cu.ko` |
| Module SHA-256 | `2dd60525d4d31256d1e07d497c497e5d240585c6a54f673b21349d2e9a2dcf78` |
| Required kernel | `6.18.58.1-microsoft-standard-WSL2` |

The driver loads only when the WSL2 kernel release matches the module vermagic. A mismatch is designed to skip module loading so RF Atlas can continue in connection-only mode. Kernel-mismatch behaviour has not been fully validated.

## Unsupported adapters

USB IDs for RTL8852A/B/BP/BT, RTL8851B, RTL8842A and RTL8852D are not enabled in the Phase037 build and are not supported.

Adapters that need a different driver, a different kernel module, or native Linux are outside the supported scope of this release.
