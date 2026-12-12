# RTL8852C (rtw89, Wi-Fi 6) — does its firmware offer an IQ-streaming path like the 8822?

> **Hardware update, 2026-12-13.** [Live RTL8852CU results](rtw8852cu-bench.md) confirm triggered dual-path ADC I/Q and USB scope reports. The scope tests showed gaps. Continuous streaming remains unverified. The earlier static analysis below predates these measurements.

Read-only static analysis of the official linux-firmware image, aimed at the one
question: can an RTL8852C be turned into a raw-IQ receiver the way wifi-sdr does
the 8822B/8822C? **Short answer: not by the same method, and nothing in the
firmware or the mainline driver exposes a ready raw-IQ/ADC-sample tap.** Details,
with evidence, below. No hardware was touched.

Legend: **[V]** verified from the bytes or a cited source; **[I]** inferred.

## The file

- `rtw89/rtw8852c_fw-2.bin` from kernel.org linux-firmware (downloaded 2026-12-12).
  - size 2 720 246 B, sha256 `e988277807b3b5e7e9c695bad12c5c6a08488f3d787091208c680813585845f3`. **[V]**
  - This is the format-2 (`RTW8852C_FW_FORMAT_MAX = 2`) image. The repo also pulled
    `-1` and `-0`; `-2` is the one the current driver prefers.
- Parsed with `tools/rtw89fw.py` (new; offline, run `python3 -I`). It implements the
  rtw89 MFW container + v0 section header + formatted-MSS key-pool accounting from
  `drivers/net/wireless/realtek/rtw89/fw.{c,h}`; every firmware's sections add up to
  its declared size exactly (no `consumed != size` warnings). **[V]**

### Container layout (`rtw89fw.py info`)

MFW container (sig `0xFF`), version 0.27.138.3, **7 sub-firmwares**, all commit
`890306a3`, built 2026-12-08: **[V]**

| # | cv | type | sections |
|---|----|------|----------|
| 0 | 0 | NORMAL | code @0x20100000 (0x59710), data @0x2021b000 (0x3ef0), SECURITY @0x20237c00 (0x3c0) |
| 1 | 1 | NORMAL | same shape, smaller |
| 2 | 2 | NORMAL | same shape |
| 3–5 | 0/1/2 | WOWLAN | code+data+SECURITY |
| 6 | 0 | LOGFMT | log-format string table (1213 strings) |

`cv` = chip cut/version (A/B/C silicon); the driver picks the sub-firmware matching
the chip it finds. The SECURITY section (type 9) carries an MSS "key pool" — see below.

## 1. The CPU is RISC-V, not MIPS — the 8822 code does not port

- **[V] The 8852C MCU is little-endian RISC-V RV32 with the compressed (C)
  extension, running FreeRTOS.** `riscv64-linux-gnu-objdump -b binary -m riscv:rv32`
  on the code section at its load address 0x20100000 produces a coherent prologue
  (`lui`/`addi`/`sw ra,28(sp)`/`jal`, 2- and 4-byte instructions). Ghidra 12.2
  (SourceForge build, RISCV:LE:32:RV32GC loader) imported and auto-analysed the
  section with no decode errors. The firmware strings name FreeRTOS internals
  (`pvPortMalloc…`, `queue_RAM.c`, `stream_buffer_RAM.c`, `heap_tlsf_RAM.c`,
  `port.c`, `RATimer`, per-subsystem `*_RAM.c` modules).
- Contrast: the 8822B/8822C MCU is **MIPS16/MIPS16e2** on a Lexra/RLX core
  (`notes/fw-disasm.md`). wifi-sdr's whole on-chip approach — a hand-written
  MIPS16 streamer (`stream8822b.S`, `stream8822c.S`) that reads the LA ring and
  pushes banks over C2H — is MIPS machine code and a MIPS toolchain. **None of it
  runs on the 8852C.** A port would be a rewrite in RISC-V against an unknown
  memory map. **[V]/[I]**

## 2. Secure boot is real here, but *conditional on an efuse*

- **[V] Every NORMAL/WOWLAN sub-firmware ends in a type-9 SECURITY section
  followed by an MSS signature pool.** The pool header is the ASCII magic
  `MSSKPOOL` (`mss_signature[]` in `fw.c`), `defen=1`, `mssdev_max=4`,
  `msscust_max=32`, `msskey_num_max=16`, `keypair_num=2`, each signature 512 B.
  So the image ships two 512-byte signatures per firmware, selected at download
  time by the chip's device-type / customer / key-number efuse bits
  (`__parse_formatted_mssc`, `__get_mssc_key_idx`).
- **[V] Whether those signatures are *enforced* is a per-chip efuse decision.**
  `rtw89_efuse_read_fw_secure_ax()` (drivers/.../efuse.c) reads **2 bytes at efuse
  offset `0x5EC`** (`EFUSE_EXTERNALPN_ADDR_AX`):
  - if both bytes are `0xFF` → returns with `secure_boot = false`;
  - otherwise it decodes the MSS dev-type/cust/key bits and sets
    `secure_boot = true`.
  This mirrors the 8822 situation ("no signature field; no secure boot on the host
  download path", FINDINGS §3) but makes it a fuse the vendor may or may not blow.
  **On a part where 0x5EC is unprogrammed, the FWDL path does not verify the
  signature** — the necessary (not sufficient) precondition for loading custom RAM
  code. On a secured part, custom code is blocked outright. **[V] for the
  mechanism; [I] that specific retail 8852CU boards ship unfused — unverified, needs
  a chip in hand to read 0x5EC.**

## 3. No logic-analyzer / ADC-sample tap is exposed

The 8822 path depends on a baseband **logic-analyser (LA) debug port** that writes
12-bit ADC samples into a ring in the TX FIFO, armed by host register writes
(`0x7C0`, `0x1CE4…`, devourer `LaCapture.cpp`). For the 8852C:

- **[V] The mainline rtw89 driver has no LA capture mode.** The only `LA_*`
  symbols are `R_AX_LA_ERRFLAG`/`R_BE_LA_ERRFLAG` IMR/ISR — bus "loss-of-
  arbitration" error flags, not a sample capture. There is no `la_mode`, no
  `la_buf`, no dbg-port arm/trigger sequence anywhere in `mac.c`, `mac_be.c`,
  `phy.c`, `debug.c`, or `rtw8852c.c`.
- **[V] The firmware has no LA/sample-ring module.** Its `*_RAM.c` module list is a
  standard Wi-Fi-6 NIC: MAC TX/RX flow, (H)AXIDMA, HCI, EFUSE, GPIO, PPS, BTCoex,
  scan/packet/PKT offload, MCC, P2P, TWT, power-save, beacon, console, C2H/H2C,
  error handling. No `la`, `logic`, `adc`, `iqdump`, `ring`/`fifo` sample-tap,
  `smp_rate`, `dma_type`, or `trig_sel` strings appear.
- The closest IQ-adjacent on-chip data:
  - **CSI** (`Wlan8852C_Wlan_Csi_RAM.c`): 802.11 channel-state info — per-subcarrier
    *frequency-domain* complex estimates for a received NDP/frame, not continuous
    time-domain ADC IQ. **[V] present; [I] not a raw-IQ stream.**
  - **IQK** (`phy.c` RFK, BB 0x1b38-style read-out as on the 8822C): scalar
    IQ-imbalance calibration numbers, not a sample buffer. **[V]**
  - No PSD/spectrum-scan registers are wired for this chip in the vendor-derived
    `phydm` tree (same finding as the 8822C, FINDINGS §3).

Whether the **8852C baseband silicon** still physically has a Jaguar-style debug
port that *could* be coaxed into dumping samples is **unknown from the firmware
alone** — it is the one genuinely open hardware question, and it needs a live chip
plus register probing to answer. Nothing in the shipped firmware or driver sets
such a port up.

## 4. What the firmware *does* give you (for RE, not for IQ)

- **[V] A debug console** over the C2H/H2C path (`Intl8852C_Console_RAM.c`) with
  memory peek/poke/exec primitives:
  - `DB <addr>` dump bytes, `DW <addr>` dump words,
  - `EB <addr> <val>` edit bytes, `EW <addr>, <val>` edit words,
  - `j <addr>` jump to address (example in-image: `j 0xb8900000`).
  Plus a MAC-space indirect-memory read/write backdoor in the driver
  (`R_AX_FILTER_MODEL_ADDR` / `R_AX_INDIR_ACCESS_ENTRY`, `rtw89_mac_mem_*`).
  These let you read chip RAM/registers to hunt for a sample path, but they are not
  a sample path themselves. **[V]**
- Boot modes the loader distinguishes (LOGFMT strings): "FW from host",
  "FW from flash", "Skip DL FW handler", "Invalid boot mode/reason". The host-
  download path is the one wifi-sdr-style work would use. **[V]**

## Bottom line

To get the 8822's result on an 8852C you would need, in order: (a) a chip whose
efuse 0x5EC is unprogrammed so unsigned RAM code loads; (b) a raw-IQ/ADC tap in the
8852C baseband that someone has located and knows how to arm — which is **not**
documented in this firmware or the driver and may not exist in a usable form; and
(c) a new streamer written in RISC-V for the FreeRTOS environment, against a memory
map that still has to be reverse-engineered. The 8822 work does not carry over. The
only complex-valued data this firmware is known to produce is per-packet CSI and
calibration scalars, neither of which is a continuous raw-IQ stream.

### Reproduce
```sh
# firmware (untrusted data → its own dir)
curl -fL -o rtw8852c_fw-2.bin \
  https://git.kernel.org/pub/scm/linux/kernel/git/firmware/linux-firmware.git/plain/rtw89/rtw8852c_fw-2.bin
python3 -I tools/rtw89fw.py info  rtw8852c_fw-2.bin
python3 -I tools/rtw89fw.py carve rtw8852c_fw-2.bin --out carved
# CPU check
riscv64-linux-gnu-objdump -D -b binary -m riscv:rv32 -EL \
  --adjust-vma=0x20100000 carved/fw0_cv0_normal_s0_0x20100000.bin | head
```
