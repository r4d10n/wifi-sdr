#!/usr/bin/env python3
"""Parse and carve Realtek rtw89 (802.11ax, "WiFi 6") firmware files.

Offline only: never touches hardware. Run with `python3 -I`: inputs are untrusted.

Covers the linux-firmware `rtw89/rtw8852c_fw-2.bin` family (and 8852A/B/BT, 8851B,
8922A files of the same format). Layout from drivers/net/wireless/realtek/rtw89/fw.h:

  MFW container (sig 0xFF):
    u8 sig, u8 fw_nr, u8 rsvd[2], u8 ver[4], u8 rsvd[8]
    fw_nr x { u8 cv, u8 type, u8 mp, u8 rsvd, le32 shift, le32 size, u8 rsvd[4] }
    type: 1 NORMAL, 3 WOWLAN, 5 NORMAL_CE, 64/65 BBMCU0/1, 0xFF LOGFMT (log strings)
  Each firmware (v0 header, AX chips):
    w0..w7 (32 B), then sec_num x 16-B section headers, [dynamic header], bodies.
    w1 = major|minor<<8|sub<<16|idx<<24, w2 = commit id, w3[23:16] hdr len,
    w4 = month|day<<8|hour<<16|min<<24, w5 = year, w6[15:8] sec_num, w7[16] dyn hdr.
    section: w0 dl_addr, w1 size[23:0] type[27:24] chksum[28] redl[29], w2 mssc.
    type 9 = security section (followed by mssc x 512-B signatures).

Subcommands:
  info FILE [--json]          report containers, firmwares and sections
  carve FILE --out DIR        write every section as DIR/<fw>_s<N>_<addr>.bin
"""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from pathlib import Path

FW_TYPES = {0: "normal?", 1: "NORMAL", 3: "WOWLAN", 5: "NORMAL_CE", 9: "NORMAL_B",
            64: "BBMCU0", 65: "BBMCU1", 0xFF: "LOGFMT"}
SEC_TYPES = {9: "SECURITY"}
SIGLEN = 512
CHKSUM_LEN = 8


def parse_fw(b: bytes) -> dict:
    w = struct.unpack_from("<8I", b, 0)
    sec_num = (w[6] >> 8) & 0xFF
    dyn = bool(w[7] >> 16 & 1)
    base = 32 + 16 * sec_num
    hdr_len = (w[3] >> 16) & 0xFF if dyn else base
    if dyn:
        # w3 len is the full header length when the dynamic header is present
        dynlen = struct.unpack_from("<I", b, base)[0]
        hdr_len = base + dynlen
    fw = {
        "version": "%d.%d.%d.%d" % (w[1] & 0xFF, w[1] >> 8 & 0xFF, w[1] >> 16 & 0xFF, w[1] >> 24),
        "commit_id": "%08x" % w[2],
        "hdr_ver": w[3] >> 24,
        "build": "%04d-%02d-%02d %02d:%02d" % (w[5] & 0xFFFF, w[4] & 0xFF, w[4] >> 8 & 0xFF,
                                               w[4] >> 16 & 0xFF, w[4] >> 24),
        "sec_num": sec_num, "dyn_hdr": dyn, "idmem_share_mode": (w[7] >> 18) & 0xF,
        "cmd_version": w[7] >> 24, "hdr_len": hdr_len, "sections": [],
    }
    off = hdr_len
    for i in range(sec_num):
        s0, s1, s2, s3 = struct.unpack_from("<4I", b, 32 + 16 * i)
        size = s1 & 0xFFFFFF
        typ = (s1 >> 24) & 0xF
        chk = bool(s1 >> 28 & 1)
        body_len = size + (CHKSUM_LEN if chk else 0)
        mssc = (s2 & 0xFF) if typ == 9 else 0
        sec = {
            "idx": i, "dl_addr": "0x%08x" % s0, "dl_addr_ocp": "0x%08x" % (s0 & 0x1FFFFFFF),
            "size": size, "type": typ, "type_name": SEC_TYPES.get(typ, "code/data"),
            "checksum": chk, "redl": bool(s1 >> 29 & 1), "mssc": mssc, "w2": "0x%08x" % s2,
            "w3": "0x%08x" % s3,
            "file_off": off,
        }
        data = b[off:off + size]
        sec["sha256"] = hashlib.sha256(data).hexdigest()
        sec["_data"] = data
        if typ == 9 and mssc == 0xFF:
            # formatted MSS key pool (fw.c __parse_formatted_mssc)
            p = off + body_len
            sig = b[p:p + 8]
            rmp_off, key_off, defen = struct.unpack_from("<IIB", b, p + 8)
            rmpfmt, dev_max, kp_num, cust_max, key_max = struct.unpack_from("<BBHHH", b, p + 20)
            ksl = struct.unpack_from("<H", data, 60)[0] >> 2 if len(data) >= 62 else 0
            ksl = ksl or SIGLEN
            sec["mss_pool"] = {"signature": sig.hex(), "defen": defen, "rmpfmt": rmpfmt,
                               "mssdev_max": dev_max, "keypair_num": kp_num,
                               "msscust_max": cust_max, "msskey_num_max": key_max,
                               "key_raw_offset": key_off, "key_sign_len": ksl}
            off = p + key_off + kp_num * ksl
        else:
            off += body_len + mssc * SIGLEN
        fw["sections"].append(sec)
    fw["consumed"] = off
    fw["size"] = len(b)
    return fw


def parse_file(blob: bytes) -> dict:
    if blob[0] != 0xFF:
        return {"mfw": False, "fws": [dict(parse_fw(blob), cv=None, type=None, mp=None)]}
    nr = blob[1]
    ver = "%d.%d.%d.%d" % tuple(blob[4:8])
    fws = []
    for i in range(nr):
        cv, typ, mp, _, shift, size = struct.unpack_from("<BBBBII", blob, 16 + 16 * i)
        ent = {"cv": cv, "type": typ, "type_name": FW_TYPES.get(typ, "?"), "mp": mp,
               "shift": shift, "size": size}
        body = blob[shift:shift + size]
        if typ != 0xFF:
            ent.update(parse_fw(body))
        else:
            ent["sha256"] = hashlib.sha256(body).hexdigest()
            ent["_data"] = body
        fws.append(ent)
    return {"mfw": True, "fw_nr": nr, "mfw_ver": ver, "fws": fws}


def strip(o):
    if isinstance(o, dict):
        return {k: strip(v) for k, v in o.items() if not k.startswith("_")}
    if isinstance(o, list):
        return [strip(v) for v in o]
    return o


def fw_name(i, f):
    return "fw%d_cv%s_%s" % (i, f.get("cv"), (f.get("type_name") or "fw").lower())


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["info", "carve"])
    ap.add_argument("file")
    ap.add_argument("--out")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    blob = Path(a.file).read_bytes()
    rep = parse_file(blob)
    rep["file"] = a.file
    rep["sha256"] = hashlib.sha256(blob).hexdigest()
    if a.cmd == "carve":
        out = Path(a.out or "carved")
        out.mkdir(parents=True, exist_ok=True)
        for i, f in enumerate(rep["fws"]):
            if "_data" in f:
                (out / (fw_name(i, f) + ".txt")).write_bytes(f["_data"])
            for s in f.get("sections", []):
                p = out / ("%s_s%d_%s.bin" % (fw_name(i, f), s["idx"], s["dl_addr"]))
                p.write_bytes(s["_data"])
    if a.json:
        json.dump(strip(rep), sys.stdout, indent=1)
        print()
        return 0
    print("%s  sha256 %s  %d bytes" % (a.file, rep["sha256"], len(blob)))
    if rep["mfw"]:
        print("MFW container: %d firmwares, version %s" % (rep["fw_nr"], rep["mfw_ver"]))
    for i, f in enumerate(rep["fws"]):
        print("\n[%d] cv=%s type=%s mp=%s shift=0x%x size=0x%x" % (
            i, f.get("cv"), f.get("type_name"), f.get("mp"), f.get("shift", 0), f.get("size", 0)))
        if "version" not in f:
            print("    log-format string table, sha256 %s" % f["sha256"])
            continue
        print("    v%s commit %s built %s hdr_ver %d cmd_ver %d secs %d dyn_hdr %s hdr_len %d%s" % (
            f["version"], f["commit_id"], f["build"], f["hdr_ver"], f["cmd_version"], f["sec_num"],
            f["dyn_hdr"], f["hdr_len"], "" if f["consumed"] == f["size"] else
            "  (consumed 0x%x != 0x%x)" % (f["consumed"], f["size"])))
        for s in f["sections"]:
            print("    s%d %s size 0x%06x type %d %-9s chk %d redl %d mssc %d off 0x%x" % (
                s["idx"], s["dl_addr"], s["size"], s["type"], s["type_name"], s["checksum"],
                s["redl"], s["mssc"], s["file_off"]))
            if "mss_pool" in s:
                print("       signature pool: %s" % s["mss_pool"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
