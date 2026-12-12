# RTL8852CU bench results — triggered I/Q and USB scope

2026-12-13 · TP-Link USB `35bc:0101` · RTL8852C · Manjaro 7.1.9-1 · USB SuperSpeed 5 Gbit/s

**Triggered dual-path ADC capture works on the tested adapter.** Five recordings passed a known Wi-Fi preamble check on both paths. Four used a 20 MHz LA clock and one used 160 MHz with digital filtering and decimation by eight. All used a 20 MHz radio channel. The 160 MHz result does not establish 160 MHz of usable RF bandwidth.

**USB type-3 scope reports also reached the host. Continuous raw I/Q remains unverified.** The largest observed average scope payload rate was 1.073 MB/s. That trial delivered 538,624 bytes in 502.10 ms with a 97.11 ms maximum inter-report gap. A 20 MS/s stream of eight-byte records requires 160 MB/s. None of the tested scope recordings passed the two-path preamble check using the LA layout. Treat the scope bytes as experimental data.

This updates the [firmware investigation](rtw8852c-iq.md) and [live plan](rtw8852c-live-plan.md). The stock driver still lacks a user-facing I/Q stream. The successful capture used a temporary test build of the Realtek vendor driver with its normal firmware. No custom MCU image, flash write or fuse programming was required. This Markdown report records the experiment. It does not install a driver or include raw RF data.

## Why the original probe missed it

The original Linux driver used firmware 0.27.129.4. The static note examined a different release. The scope and LA evidence comes from the [USB-specific Realtek driver](https://github.com/morrownr/rtl8852cu-20251113/blob/fcb70aac55585a8e63c72da4e6d24c39d7494307/phl/hal_g6/rtl8852c/usb/rtl8852cu_halinit.c#L30-L39) at commit `fcb70aac55585a8e63c72da4e6d24c39d7494307` and live hardware.

| Host offset | Initial observation | Meaning |
|---|---|---|
| `0x9660 / 0x9664` | both zero | [AX LA control and status](https://github.com/morrownr/rtl8852cu-20251113/blob/fcb70aac55585a8e63c72da4e6d24c39d7494307/phl/hal_g6/mac/mac_reg_ax.h#L2147-L2174) were idle. |
| `0x966c` | zero | No LA data-loss indication. |
| `0x9c18` | `0x00025a95` | Scope forwarding field was 1. It does not activate capture. |
| `0xce60 / 0xee60` | `0 / eaeaeaea` | First [scope control bank](https://github.com/morrownr/rtl8852cu-20251113/blob/fcb70aac55585a8e63c72da4e6d24c39d7494307/phl/hal_g6/mac/mac_reg_ax.h#L18303-L18311) disabled. Second bank indeterminate. |
| `0x10014 / 0x12090 / 0x120bc` | `0x2800 / 0 / 0` | LA clock, [enable and source controls](https://github.com/morrownr/rtl8852cu-20251113/blob/fcb70aac55585a8e63c72da4e6d24c39d7494307/phl/hal_g6/phy/bb/halbb_8852c/halbb_cr_info_8852c.h#L4475-L4518) and [scope enable](https://github.com/morrownr/rtl8852cu-20251113/blob/fcb70aac55585a8e63c72da4e6d24c39d7494307/phl/hal_g6/phy/bb/halbb_8852c/halbb_cr_info_8852c.h#L4615-L4618) were off. |

AX baseband offsets use a host base of `0x10000`. The MAC read at `0x8040` did not test that window. The saved shared-memory read covered 512 bytes from offset zero. Realtek [reserves a different USB3 allocation](https://github.com/morrownr/rtl8852cu-20251113/blob/fcb70aac55585a8e63c72da4e6d24c39d7494307/phl/hal_g6/mac/mac_ax/dle.c#L2888-L2906) for LA with a default 256 KiB buffer at offsets `[0x30000, 0x70000)`. A four-second idle-scope baseline counted 18,542 Wi-Fi, 16,283 PPDU and 102 C2H reports with zero type 3. Linux 7.1.9 names type 3 in `rtw89/core.h`, but `rtw89_core_rx_process_report` only handles PPDU and C2H.

CSI is per-tone channel information. The [AX AP2 implementation](https://github.com/morrownr/rtl8852cu-20251113/blob/fcb70aac55585a8e63c72da4e6d24c39d7494307/phl/hal_g6/phy/bb/halbb_ch_info.c#L1387-L1396) uses baseband offsets `0x025c / 0x0260 / 0x2000 / 0x2008`. Do not transplant the BE offsets `0x4d84 / 0x4d88` onto 8852C. They affect [bandwidth and DFS](https://github.com/morrownr/rtl8852cu-20251113/blob/fcb70aac55585a8e63c72da4e6d24c39d7494307/phl/hal_g6/phy/bb/halbb_8852c/halbb_cr_info_8852c.h#L14177-L14188). PHY status IE 19 and 24–25 report power and gain diagnostics. PSD lacks the complex sample phase.

## Capture method

1. Move connectivity to an independent interface and isolate the USB adapter. Use a temporary vendor module built with `USER_EXTRA_CFLAGS=-DDBG_LA_MODE` and `rtw_la_mode_en=1` at initialization. The [software gate](https://github.com/morrownr/rtl8852cu-20251113/blob/fcb70aac55585a8e63c72da4e6d24c39d7494307/os_dep/linux/rtw_cfg.c#L1571-L1573) and [hardware capability](https://github.com/morrownr/rtl8852cu-20251113/blob/fcb70aac55585a8e63c72da4e6d24c39d7494307/phl/hal_g6/hal_cap.c#L407-L410) must both select the LA memory quota. The host driver was patched locally. The module was never installed system-wide.
2. Correct the [trigger poll](https://github.com/morrownr/rtl8852cu-20251113/blob/fcb70aac55585a8e63c72da4e6d24c39d7494307/phl/hal_g6/mac/mac_ax/la_mode.c#L176-L197) to reread the start bit each iteration. Require the LA quota, respect the vendor memory-access restriction, check the buffer bounds, reset the sample count before arming and reject data loss. Restrict the diagnostic console to root.
3. Use [DMA01 and ADC source 3](https://github.com/morrownr/rtl8852cu-20251113/blob/fcb70aac55585a8e63c72da4e6d24c39d7494307/phl/hal_g6/phy/bb/halbb_la_mode.c#L526-L546) for two 12-bit complex paths. The initial OFDM CCA preset used 390 µs. The selective legacy trigger used AND5 selector 5, value 23 decimal, the L-data state from the [vendor preset](https://github.com/morrownr/rtl8852cu-20251113/blob/fcb70aac55585a8e63c72da4e6d24c39d7494307/phl/hal_g6/phy/bb/halbb_la_mode.c#L2846-L2869), with a 120 µs post-trigger setting. This proved more reliable for matching the preamble. DFIR and DCCL were separate comparison sources.
4. Require hardware finish state 2, a valid write pointer, zero reported loss, and a stable status before and after export. Reassemble the [wrapped buffer in chronological order](https://github.com/morrownr/rtl8852cu-20251113/blob/fcb70aac55585a8e63c72da4e6d24c39d7494307/phl/hal_g6/phy/bb/halbb_la_mode.c#L111-L170). Read the host copy in checked pages of up to 128 records. The stock console cannot print the full capture in one response. A 256 KiB recording holds 32,768 records or 1.6384 ms at 20 MS/s. It took about 2.8 s to arm and export a full recording through the debug path. [The vendor capture loop](https://github.com/morrownr/rtl8852cu-20251113/blob/fcb70aac55585a8e63c72da4e6d24c39d7494307/phl/hal_g6/phy/bb/halbb_la_mode.c#L952-L1005) stops before readout.

## Sample layout and validation

For each little-endian 64-bit DMA01 word, take signed 12-bit fields at shifts 0, 12, 24 and 36 as I0, Q0, I1 and Q1. Preserve the top 16 bits as status. This convention matched the training sequence. Absolute phase, physical antenna order and calibrated amplitude were not independently measured.

```python
def unpack(word):
    def field(shift):
        return (((word >> shift) & 0xfff) ^ 0x800) - 0x800
    return complex(field(0), field(12)), complex(field(24), field(36)), word >> 48
```

Use a 20 MS/s [legacy preamble reference](https://www.mathworks.com/help/wlan/gs/non-ht-ppdu-structure.html). For higher LA clocks, low-pass filter with a Hamming-windowed sinc and decimate to 20 MS/s. Test both paths independently for 16-sample short-field periodicity ≥ 0.50, repetition of the two 64-sample long training symbols ≥ 0.80 and normalized correlation of the second symbol against the known sequence ≥ 0.45. Reject a candidate below median capture power or with at least 75% repeated quantized 320-sample blocks. No payload decoding was used. A failed match is inconclusive for a short window.

### Triggered recordings

Times include arming, polling and host export. Pointer units are eight-byte records. Each correlation pair is path 0 / path 1. All listed recordings completed with the LA loss bit clear.

| Run | Preset | Channel | Clock MHz | Records | Pointer | Wrap | Seconds | LTF repeat | LTF known | Both paths |
|---|---|---:|---:|---:|---:|---:|---:|---|---|---|
| 02 | cca | 149 | 20 | 7963 | 7963 | 0 | 0.776 | 0.250/0.190 | 0.202/0.267 | No match |
| 03 | dfir | 149 | 20 | 7556 | 7556 | 0 | 0.754 | 0.193/0.156 | 0.248/0.312 | No match |
| 03 | dccl | 149 | 20 | 10688 | 10688 | 0 | 1.008 | 0.208/0.258 | 0.258/0.206 | No match |
| 03 | adc80 | 149 | 80 | 21095 | 21095 | 0 | 1.869 | 0.175/0.257 | 0.307/0.299 | No match |
| 03 | adc160 | 149 | 160 | 32768 | 18097 | 1 | 2.827 | 0.309/0.194 | 0.202/0.272 | No match |
| 03 | cca | 149 | 20 | 9990 | 9990 | 0 | 0.944 | 0.254/0.156 | 0.386/0.302 | No match |
| 04 | legacy | 149 | 20 | 32768 | 19565 | 1 | 2.860 | 0.963/0.987 | 0.721/0.614 | Pass |
| 04 | legacy80 | 149 | 80 | 32768 | 31864 | 1 | 2.844 | 0.277/0.219 | 0.286/0.276 | No match |
| 04 | legacy160 | 149 | 160 | 32768 | 12449 | 1 | 2.824 | 0.978/0.993 | 0.579/0.541 | Pass |
| 04 | legacydfir | 149 | 20 | 32768 | 6576 | 1 | 2.839 | 0.967/0.855 | 0.540/0.052 | No match |
| 05 | legacy | 149 | 20 | 32768 | 6819 | 1 | 2.832 | 0.988/0.987 | 0.702/0.607 | Pass |
| 06 | legacy | 149 | 20 | 32768 | 10473 | 1 | 2.840 | 0.991/0.983 | 0.648/0.514 | Pass |
| 07 | legacy | 149 | 20 | 32768 | 5292 | 1 | 2.849 | 0.988/0.984 | 0.730/0.686 | Pass |
| 08 | cca | 8 | 20 | 32768 | 7051 | 1 | 2.841 | 0.387/0.102 | 0.137/0.366 | No match |

## USB scope experiment

The [vendor MAC interface](https://github.com/morrownr/rtl8852cu-20251113/blob/fcb70aac55585a8e63c72da4e6d24c39d7494307/phl/hal_g6/mac/mac_def.h#L4809-L4834) defines modes 0 disabled, 1 BB, 2 MAC RX descriptor and 3 MAC segmentation. The bench used the active CMAC control bank with host forwarding and checked the readback. The [vendor's band mapping](https://github.com/morrownr/rtl8852cu-20251113/blob/fcb70aac55585a8e63c72da4e6d24c39d7494307/phl/hal_g6/mac/mac_ax/hw.c#L675-L715) is counterintuitive. Each interval ended with scope disabled and the original MAC control restored.

A temporary receive hook counted [type-3 descriptors](https://github.com/morrownr/rtl8852cu-20251113/blob/fcb70aac55585a8e63c72da4e6d24c39d7494307/phl/hal_g6/rtl8852c/hal_trx_8852c.h#L127-L147) after bounds checking. It kept at most 256 KiB of payload per trial. Runs 07 and 08 also counted bulk-IN completions before parsing. There were zero USB completion errors in those runs. Channel 8 included ordinary local gateway pings over the independent Wi-Fi interface. Channel 149 used ambient traffic. Neither setup establishes the sender identity of an individual preamble.

Segment is the hardware length selector. Flags combine 1 for an LA trigger strobe, 2 for disabling automatic LA adjustment and 4 for clearing advanced BB trigger conditions. MB/s uses decimal bytes divided by the timed control interval. Counters included a 10 ms drain after disabling, so averages can slightly overstate sustained delivery. Gaps are between host reports and do not measure exact missing RF samples. A dash means the counter was unavailable or too few reports arrived.

| Run | Ch | Mode | Clock MHz | Segment | Flags | ms | Type 3 | Payload B | MB/s | Max gap ms | All USB B | Saved B |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 05 | 149 | 0 | 5 | 4 | 0 | 87.72 | 0 | 0 | 0.0000 | — | — | 0 |
| 05 | 149 | 3 | 5 | 4 | 0 | 82.78 | 0 | 0 | 0.0000 | — | — | 0 |
| 05 | 149 | 3 | 5 | 4 | 1 | 86.73 | 0 | 0 | 0.0000 | — | — | 0 |
| 05 | 149 | 2 | 5 | 4 | 0 | 87.54 | 0 | 0 | 0.0000 | — | — | 0 |
| 05 | 149 | 1 | 5 | 4 | 0 | 86.47 | 8 | 40960 | 0.4737 | — | — | 40960 |
| 06 | 149 | 0 | 20 | 1 | 0 | 201.33 | 0 | 0 | 0.0000 | — | — | 0 |
| 06 | 149 | 1 | 1.25 | 0 | 0 | 204.33 | 0 | 0 | 0.0000 | — | — | 0 |
| 06 | 149 | 1 | 2.5 | 1 | 0 | 207.73 | 0 | 0 | 0.0000 | — | — | 0 |
| 06 | 149 | 1 | 5 | 1 | 0 | 201.44 | 0 | 0 | 0.0000 | — | — | 0 |
| 06 | 149 | 1 | 10 | 1 | 0 | 206.25 | 5 | 10240 | 0.0496 | — | — | 10240 |
| 06 | 149 | 1 | 20 | 1 | 0 | 206.31 | 20 | 40960 | 0.1985 | — | — | 40960 |
| 06 | 149 | 1 | 20 | 4 | 0 | 202.24 | 0 | 0 | 0.0000 | — | — | 0 |
| 06 | 149 | 1 | 20 | 4 | 1 | 202.71 | 0 | 0 | 0.0000 | — | — | 0 |
| 06 | 149 | 1 | 40 | 4 | 0 | 202.26 | 6 | 30720 | 0.1519 | — | — | 30720 |
| 06 | 149 | 1 | 80 | 4 | 0 | 204.28 | 3 | 15360 | 0.0752 | — | — | 15360 |
| 07 | 149 | 0 | 20 | 1 | 0 | 505.02 | 0 | 0 | 0.0000 | — | 0 | 0 |
| 07 | 149 | 1 | 20 | 0 | 0 | 507.22 | 44 | 44896 | 0.0885 | 97.31 | 45624 | 44896 |
| 07 | 149 | 1 | 20 | 1 | 2 | 504.10 | 21 | 43008 | 0.0853 | 97.31 | 43705 | 43008 |
| 07 | 149 | 1 | 20 | 1 | 3 | 504.96 | 25 | 51200 | 0.1014 | 97.33 | 51600 | 51200 |
| 07 | 149 | 1 | 20 | 1 | 4 | 503.78 | 15 | 30720 | 0.0610 | 146.47 | 30960 | 30720 |
| 07 | 149 | 1 | 20 | 1 | 6 | 505.85 | 14 | 28672 | 0.0567 | 195.62 | 29197 | 28672 |
| 07 | 149 | 1 | 20 | 1 | 7 | 505.25 | 25 | 51200 | 0.1013 | 97.56 | 51600 | 51200 |
| 07 | 149 | 3 | 20 | 1 | 2 | 501.73 | 0 | 0 | 0.0000 | — | 24 | 0 |
| 07 | 149 | 2 | 20 | 1 | 2 | 507.76 | 37 | 75776 | 0.1492 | 97.31 | 76645 | 75776 |
| 07 | 149 | 1 | 5 | 0 | 0 | 504.14 | 10 | 10240 | 0.0203 | 147.45 | 11620 | 10240 |
| 08 | 8 | 0 | 20 | 1 | 0 | 502.33 | 0 | 0 | 0.0000 | — | 0 | 0 |
| 08 | 8 | 1 | 20 | 1 | 0 | 504.05 | 16 | 32768 | 0.0650 | 146.48 | 33232 | 32768 |
| 08 | 8 | 1 | 20 | 1 | 2 | 502.10 | 263 | 538624 | 1.0727 | 97.11 | 543281 | 262144 |
| 08 | 8 | 1 | 20 | 1 | 7 | 503.39 | 18 | 36864 | 0.0732 | 48.17 | 37344 | 36864 |
| 08 | 8 | 2 | 20 | 1 | 2 | 500.63 | 87 | 177424 | 0.3544 | 97.27 | 178896 | 177424 |
| 08 | 8 | 1 | 1.25 | 0 | 2 | 500.74 | 15 | 14984 | 0.0299 | 244.75 | 18829 | 14984 |
| 08 | 8 | 1 | 10 | 0 | 2 | 502.02 | 56 | 57344 | 0.1142 | 97.96 | 61168 | 57344 |
| 08 | 8 | 1 | 40 | 1 | 2 | 501.55 | 87 | 178040 | 0.3550 | 48.73 | 179624 | 178040 |
| 08 | 8 | 1 | 80 | 1 | 2 | 508.42 | 123 | 251904 | 0.4955 | 48.15 | 256125 | 251904 |

### Limits and recovery

The best trial's 543,281 total bulk-IN bytes were close to its 538,624 scope bytes. The missing throughput was already absent at USB completion. A faster user-space reader alone cannot fix that observation. No sample sequence counter was established. Some modes appear to interleave other words. Do not join successive reports into a continuous recording without independently establishing framing and timing.

The initial broad debugfs investigation coincided with SWSI errors and USB re-enumeration. The later tests avoided RF register sweeps. Run 01 aborted during network preflight. Some rebinds temporarily failed route or gateway checks. NetworkManager observed a duplicate-address response from the other local Wi-Fi interface. Limiting cross-interface ARP replies during rejoin, then restoring the previous setting, allowed run 08 to restore the original default route. The USB adapter returned to the original rtw89 driver, 5 Gbit/s link and successful gateway pings. No persistent network profile change was required.

A continuous-stream claim needs a known time-varying waveform, verified scope packing, and loss accounting across many buffers with and without Wi-Fi traffic. USB 5 Gbit/s is a gross ceiling of 625 MB/s before overhead. At eight bytes per record even 80 MS/s exceeds that ceiling. The measurements above do not establish a maximum sustainable gapless rate.

## Recording fingerprints

SHA-256 of each nonempty local recording, including saved prefixes when the receive count exceeded storage. Raw RF data, SSIDs, network addresses and machine-specific logs are excluded.

```text
327f11c732edf909c03eb2883dc1aa4edabad388a47a5a264268d3fdfb01b022  02.bin
c6190906aa548b7b73bc2eaafeb312980b2a021c80a27eb08b7a795aa98987ae  03.dfir.bin
9fa595d19fd6eb69c8ccb0217bd3cf8f775da6a553b6a713770da0060f1a527e  03.dccl.bin
bd32f38045d20ce017418de549a2a6104d6a59f4c0e2d784b38915b5b0cde581  03.adc80.bin
ac9afc5b46cd1e354bb6eeb51e8f78d879ddbce910b4830dce16de907d28948a  03.adc160.bin
3748bb1fbff25cd25dec6e31f237f182f22ebe6f8d4b126e722edcadb84576cc  03.cca.bin
72aeb465e01fed658ac4d070fe3ea19b7ea90ae3f8dc61689573fef3bc0570f7  04.legacy.bin
60630468241be64223a2d07a3339673369779eca36084b420f37afad4db1fc88  04.legacy80.bin
b64dd7f4415c8092a367b5e554ff9a84bb5b9df836ac8edcc0968abb11fe56df  04.legacy160.bin
a9c2a092da9419c3b07b3d9ec6035aff36e3b6e2f46cb6bf8ca3c79bf0b77faf  04.legacydfir.bin
ffbab0720b033355f6129649e4bdf4a754bee9d11c1534381eace0c88896a45c  05.legacy.bin
a0608b866bf514caa26143d4cffeb7d16638aa75b2f9ac726e6e491fcd02e56b  05.scope-1-4-4-0-80.bin
c8960864a60130f5df971a5689f283bb014c4273a71751f11efa4d07e49a7be4  06.legacy.bin
adffb9ca01f723575ab992a69594795dcb7d3ea2fd4573d380be24a8201cecd8  06.scope-1-3-1-0-200.bin
ec2a7b471a25e5b30664c2728674288bc92ad34635c9f0254b01ba359dbbb0b6  06.scope-1-2-1-0-200.bin
ef9e204ca1299157c1dbc69c86e224168c1b3f226168082ca84db4a123b18cc9  06.scope-1-1-4-0-200.bin
bbfc9f1ea05a7e317ffbc7dbed3672d748804270db6d7c1ae5977b057e5f155c  06.scope-1-0-4-0-200.bin
2919acee31f5e6a61737162a2425aee1fb32bfa9fd4efb1778903ad04153a0ea  07.legacy.bin
50278d3a9f1d01586aaae0dc4b033677036d7d19f8112f363abcdc2f818c21c7  07.scope-1-2-0-0-500.bin
ca815ae01474d2984b218572e3e2deb0b63b4f15edc3c0bd92a452d7d71a2574  07.scope-1-2-1-2-500.bin
967e3247877656d71008d81cc4983810e7d776b4637f63c27db9c5efdb545c55  07.scope-1-2-1-3-500.bin
72bb4ee6e15be8867a266b2450de13f9420046975183d035eea84cade5c031b2  07.scope-1-2-1-4-500.bin
76d1d87848903ddf23cf4377c6eb5f67e86808de1f924662d214f786a9760202  07.scope-1-2-1-6-500.bin
d96f474e3892ddb9738dc596970bca8db24e2453d8e466f38deb3ddf36efb53e  07.scope-1-2-1-7-500.bin
01ec0e8fb66395491c56318667f48cc91cbbf8bb3d1a048fc7b82bafff01f8f4  07.scope-2-2-1-2-500.bin
f17f6c3a1befa181561f61805a8f63b61488bffcf3a60c4ed5b3e07271c51d2f  07.scope-1-4-0-0-500.bin
50d37e2265e2e845cdd7bf3714f49274a4476661c5ce43e64f0258dc73c10e29  08.cca.bin
230c9ea491d0df95fb6a2d2d023a0212b821da2a288c18d1c135c8d4f65c9451  08.scope-1-2-1-0-500.bin
e27dd4cf4dcb119cd060f34ca0d6d80e0d5ceb017c409466aa98cb9da537c81c  08.scope-1-2-1-2-500.bin
d62d870731e1b2fc3da058de1a89dea55ca81ef792aab727462e34127ffe35dc  08.scope-1-2-1-7-500.bin
c7d4e8b6d8e0281ce46541a1b0def8895fca919f4d604efc401537c6d4bc8ec5  08.scope-2-2-1-2-500.bin
b6906433c3e0d8887c995f60aadb6e46daaafd6ab4464dbaad0741415619772a  08.scope-1-6-0-2-500.bin
62e97f3b70d4f2ae63fe69ceb041e000026f486e306969f6a319179cdf96802e  08.scope-1-3-0-2-500.bin
75319684d9d61ec34474adeb2a4a39d2329f986efed08f8204f6232042592fb6  08.scope-1-1-1-2-500.bin
66ce36fc69275b7931ed97fa5f0df30bb459b33283cb2e85dd6d64ffe0b7c42b  08.scope-1-0-1-2-500.bin
```
