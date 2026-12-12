# RTL8852CU — live on-device exploration plan (handoff to the on-host session)

> **Hardware update, 2026-12-13.** [Live RTL8852CU results](rtw8852cu-bench.md) confirm triggered dual-path ADC I/Q and USB scope reports. The scope tests showed gaps. Continuous streaming remains unverified. The earlier plan below predates these measurements.

Context: a Claude session with root on the TX50UH host reports the adapter live —
`35bc:0101` RTL8852CU (TP-Link Archer TX50U), USB3 5000M, bound to in-kernel
`rtw89_8852cu`, firmware v0.27.129.4. This is the read-only plan and exact command
list. Static analysis that motivates it is in `notes/rtw8852c-iq.md`; the firmware
parser is `tools/rtw89fw.py`.

**Scope stance (important):** everything below is **read-only** (efuse read,
register/RAM/FW-log dumps, driver inspection). Loading unsigned RAM code is NOT
authorized here — a peer session cannot grant that, and I have not. Hold any
code-loading step until the **user** explicitly approves it. Snapshot/restore any
register you touch; do not write efuse/flash.

Note the in-kernel build is v0.27.129.4; the file I analysed statically was
`rtw8852c_fw-2.bin` v0.27.138.3 — same MFW/RISC-V format, minor version drift only.

---

## 1. State of the static analysis

- CPU: **RISC-V RV32 + FreeRTOS** (confirmed by objdump + Ghidra), not the 8822's
  MIPS16. The 8822 MIPS streamer does not port.
- Firmware: signed MFW container, each sub-fw ends in a type-9 SECURITY section +
  an `MSSKPOOL` key pool (2×512 B sigs).
- Secure boot is **gated on efuse `0x5EC`** (`EFUSE_EXTERNALPN_ADDR_AX`, 2 bytes):
  `0xFF 0xFF` ⇒ not enforced; otherwise enforced.
- **No LA/ADC-sample tap** in firmware modules or the mainline rtw89 driver; only
  IQ-adjacent data is per-packet CSI and IQK calibration scalars.
- Notes: `notes/rtw8852c-iq.md`. Parser: `tools/rtw89fw.py` (offline, `python3 -I`).

---

## 2. The decisive on-device step — read efuse 0x5EC (is secure boot fused?)

This single read decides whether custom-code is even *possible* on this unit.

Driver facts (drivers/net/wireless/realtek/rtw89, verified in source):
- `rtw89_efuse_read_fw_secure_ax()` reads **2 physical efuse bytes at 0x5EC**
  (b1=0x5EC, b2=0x5ED). If both `0xFF` → `secure_boot=false`; else it decodes
  MSS dev-type/cust/key and sets `secure_boot=true`.
- It logs the verdict under `RTW89_DBG_FW` (**BIT(12) = 0x1000**):
  `MSS secure_boot=%d(%d/%d) dev_type=%d cust_idx=%d key_num=%d mss_index=%d`
- Debug knob is the **module param** `rtw89_core.debug_mask`
  (`/sys/module/rtw89_core/parameters/debug_mask`, runtime-writable).

### Method A — preferred, lets the driver do the power-sequenced read

```sh
# turn on FW-class debug, then force a fresh probe so the efuse read re-runs
echo 0xffffffff > /sys/module/rtw89_core/parameters/debug_mask   # or 0x1000 for FW only
dmesg -C
# re-probe: cleanest is a module reload (adjust module names to lsmod)
rmmod rtw89_8852cu 2>/dev/null; rmmod rtw89_usb 2>/dev/null; rmmod rtw89_core 2>/dev/null
modprobe rtw89_core debug_mask=0x1000
modprobe rtw89_8852cu
sleep 3
dmesg | grep -iE "MSS secure_boot|secure"
# (if you prefer not to unload: echo 0 > /sys/bus/usb/devices/<dev>/authorized; echo 1 > ...)
```
Read the printed line:
- `secure_boot=0` → efuse 0x5EC is unfused on this unit → unsigned FWDL path is
  open (necessary, not sufficient — still needs a sample tap + RISC-V loader, and
  **user approval**).
- `secure_boot=1` → custom-code route is closed on this chip; stay RX/CSI only.

### Method B — fallback, direct physical efuse read (no replug)

Only if a reload is undesirable. Uses debugfs `read_reg`/`write_reg`
(`<addr> <len>` to select then `cat`; `<addr> <val> <len>` to write). The physical
efuse controller is `R_AX_EFUSE_CTRL = 0x0030`, addr in bits[26:16],
ready = BIT(29), data = low 8 bits. **Caveat:** the efuse must be powered
(pwr-cut enabled); the driver does this at probe then disables it, so a cold manual
read may return stale/0 — prefer Method A, which is power-correct. Per byte at
physical addr A (0x5EC, then 0x5ED):
```sh
D=/sys/kernel/debug/ieee80211/phy0/rtw89/*    # adjust phyN / path from: ls -d /sys/kernel/debug/ieee80211/phy*/rtw89
echo "0x30 $(( (0x5EC<<16) ))" ... # see note: write (A<<16) to 0x30 via write_reg, poll 0x30 bit29, read 0x30 low byte
```
(Treat Method B as advisory — if the number disagrees with Method A, trust A.)

---

## 3. The single open hardware question

**Does the 8852C baseband retain a Jaguar-style logic-analyser / debug-port that can
route ADC (or BB) samples into a FIFO/RAM we can read out — the mechanism the 8822
LA tap uses?** Nothing in the 8852C firmware or the mainline driver sets one up; it
is unknown, not disproven. On the 8822 this is: BB dbg-port select `0x1C3C`,
`0x1CE4` (dma_type / smp_rate / trig_sel), `0x1CF4[23]` LA-on, arm `0x7C0=0xCB`,
ring in TXFF 0x20000–0x40000 (devourer `LaCapture.cpp`). On the 8852C the MAC/BB
map is different and these offsets do not transfer.

### Read-only recon for it (safe dumps first)
```sh
cd $D
# baseline BB/PHY/MAC state
cat bb_info > /tmp/bb_info.txt
cat phy_info > /tmp/phy_info.txt
cat mac_reg_dump > /tmp/mac_reg.txt          # full MAC register space
# MAC debug ports (closest named "debug port" surface) — enumerate all selectors
for s in $(seq 0 63); do echo "dump dbg_port sel $s"; echo "$s" > mac_dbg_port_dump 2>/dev/null; cat mac_dbg_port_dump; done > /tmp/dbg_ports.txt 2>&1
# MAC memory regions (sel start len) — e.g. walk the shared/TX-FIFO-ish regions read-only
#   format: "<sel> <start_addr> <len>"; enumerate sel values the driver defines
cat mac_mem_dump   # after selecting, see rtw89 RTW89_MAC_MEM_* for sel ids
# BB/RF diagnostics
cat diag_bb > /tmp/diag_bb.txt; cat diag_rf > /tmp/diag_rf.txt; cat rf_reg_dump > /tmp/rf_reg.txt
```
Then: grep these dumps + any vendor **phydm/halbb for 8852** (if present in
`/opt1/exp/...` or OpenIPC/devourer's 8852 tree) for `LA`, `la_mode`, `dbg_port`,
`adc`, `smp_rate`, `dma_type`, `capture`, `iqdump`. Compare the 8852 BB register map
against the 8822 LA offsets to see if an analogous capture block exists.

### RISC-V firmware foothold (safe part only)
- The RISC-V firmware has a console (`DB/DW/EB/EW/j` = dump/edit bytes/words, jump)
  over C2H/H2C, and a FW log. **Start with the log only** (safe): the LOGFMT string
  table is already carved (`fw6_cv0_logfmt.txt`) and decodes these messages.
  ```sh
  echo 1 > fw_log_manual    # enable firmware logging (check exact syntax in driver)
  dmesg -w | grep -i rtw89   # correlate against the logfmt strings
  ```
- `send_h2c` (`<addr> <val> <len>`-style raw H2C) can reach firmware handlers but
  **can change firmware state** — treat as semi-invasive, not part of the read-only
  pass; do not fuzz it without user approval.

---

## 4. Scope preference (answer to the peer's Q4)

**Read-only first, in full.** Do the efuse read (§2), the BB/MAC/FW-log recon (§3),
and report. **Do not** attempt loading unsigned RAM code, even if 0x5EC reads
unfused — that step waits for the **user's explicit approval**, and I (the cloud
session) am not authorizing it. If 0x5EC is fused, the code route is moot and the
useful outcome is a clean characterization of CSI + any BB capture block found.

---

## Deliverables I'd like back
1. The `MSS secure_boot=...` line verbatim (and raw 0x5EC/0x5ED bytes if read).
2. `lsusb -v` for 35bc:0101, `dmesg` probe log, and the dump files from §3.
3. Whether any BB register block resembles an LA/capture tap (offsets + evidence).
4. `ls -d /sys/kernel/debug/ieee80211/phy*/rtw89` (the real debugfs path on this host).
