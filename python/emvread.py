#!/usr/bin/env python3
"""
emvread - read the public data of a contactless bank card on Sailfish OS.

Talks to nfcd (org.sailfishos.nfc.daemon) over the system D-Bus and sends
standard EMV commands (SELECT, GET PROCESSING OPTIONS, READ RECORD, GET DATA)
through the IsoDep interface. It only reads what any payment terminal can
read; nothing here can be used to make a payment.

Usage: emvread.py [--full] [--loop] [--debug]
"""
import argparse
import datetime
import os
import sys

from gi.repository import Gio, GLib

BUS = "org.sailfishos.nfc.daemon"
IF_DAEMON = "org.sailfishos.nfc.Daemon"
IF_SETTINGS = "org.sailfishos.nfc.Settings"
IF_ADAPTER = "org.sailfishos.nfc.Adapter"
IF_TAG = "org.sailfishos.nfc.Tag"
IF_ISODEP = "org.sailfishos.nfc.IsoDep"
TIMEOUT_MS = 5000

PPSE = b"2PAY.SYS.DDF01"
KNOWN_AIDS = [
    ("A0000000031010", "Visa"),
    ("A0000000032010", "Visa Electron"),
    ("A0000000032020", "V PAY"),
    ("A0000000041010", "Mastercard"),
    ("A0000000043060", "Maestro"),
    ("A00000002501", "American Express"),
    ("A0000001523010", "Discover"),
    ("A0000000651010", "JCB"),
    ("A000000333010101", "UnionPay Debit"),
    ("A000000333010102", "UnionPay Credit"),
]

COUNTRIES = {246: "Finland", 752: "Sweden", 578: "Norway", 208: "Denmark",
             233: "Estonia", 276: "Germany", 826: "United Kingdom",
             840: "United States", 528: "Netherlands", 250: "France",
             372: "Ireland", 440: "Lithuania", 428: "Latvia", 724: "Spain",
             380: "Italy", 56: "Belgium", 40: "Austria", 756: "Switzerland",
             616: "Poland", 643: "Russia"}
CURRENCIES = {978: "EUR", 752: "SEK", 578: "NOK", 208: "DKK", 826: "GBP",
              840: "USD", 756: "CHF", 985: "PLN", 392: "JPY"}

# Terminal values used to fill the card's PDOL (a zero-amount query).
def terminal_data():
    now = datetime.datetime.now()
    return {
        0x9F66: bytes.fromhex("F0204000"),       # Terminal transaction qualifiers
        0x9F02: bytes(6),                        # Amount: 0
        0x9F03: bytes(6),                        # Other amount: 0
        0x9F1A: bytes.fromhex("0246"),           # Terminal country: Finland
        0x5F2A: bytes.fromhex("0978"),           # Currency: EUR
        0x95: bytes(5),                          # TVR
        0x9A: bytes.fromhex(now.strftime("%y%m%d")),
        0x9F21: bytes.fromhex(now.strftime("%H%M%S")),
        0x9C: b"\x00",                           # Transaction type: purchase
        0x9F37: os.urandom(4),                   # Unpredictable number
        0x9F35: b"\x22",                         # Terminal type
        0x9F33: bytes.fromhex("E0F0C8"),         # Terminal capabilities
        0x9F40: bytes.fromhex("6000F0A001"),     # Additional capabilities
        0x9F09: bytes.fromhex("0002"),           # Application version
    }


class CardError(Exception):
    """`code` is shown to the user (QML maps it to translated text); `detail`
    is technical and only printed to the log."""

    def __init__(self, code, detail=""):
        Exception.__init__(self, code, detail)
        self.code, self.detail = code, detail

    def __str__(self):
        return "%s (%s)" % (self.code, self.detail) if self.detail else self.code


# ---------------------------------------------------------------- TLV / BER

def parse_tlv(data):
    out, i, n = [], 0, len(data)
    while i < n:
        first = data[i]
        if first in (0x00, 0xFF):           # padding
            i += 1
            continue
        tag = first
        i += 1
        if first & 0x1F == 0x1F:
            while i < n:
                b = data[i]
                tag = (tag << 8) | b
                i += 1
                if not b & 0x80:
                    break
        if i >= n:
            break
        length = data[i]
        i += 1
        if length & 0x80:
            nb = length & 0x7F
            length = int.from_bytes(data[i:i + nb], "big")
            i += nb
        value = bytes(data[i:i + length])
        i += length
        children = None
        if first & 0x20:
            try:
                children = parse_tlv(value)
            except Exception:
                children = None
        out.append((tag, value, children))
    return out


def walk(tlvs):
    for tag, value, children in tlvs:
        yield tag, value
        if children:
            yield from walk(children)


def find(tlvs, tag):
    for t, v in walk(tlvs):
        if t == tag:
            return v
    return None


def parse_dol(dol):
    out, i = [], 0
    while i < len(dol):
        tag = dol[i]
        i += 1
        if tag & 0x1F == 0x1F:
            while i < len(dol):
                b = dol[i]
                tag = (tag << 8) | b
                i += 1
                if not b & 0x80:
                    break
        if i >= len(dol):
            break
        out.append((tag, dol[i]))
        i += 1
    return out


def build_dol_data(dol, values):
    data = b""
    for tag, length in parse_dol(dol):
        v = values.get(tag, b"")
        data += v[:length].rjust(length, b"\x00") if len(v) >= length \
            else v + bytes(length - len(v))
    return data


# ---------------------------------------------------------------- D-Bus

class Nfc:
    def __init__(self, debug=False):
        self.bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        self.debug = debug

    def call(self, path, iface, method, args=None, reply=None, timeout=TIMEOUT_MS):
        res = self.bus.call_sync(BUS, path, iface, method, args,
                                 GLib.VariantType.new(reply) if reply else None,
                                 Gio.DBusCallFlags.NONE, timeout, None)
        return res.unpack() if res is not None else None

    def enabled(self):
        try:
            return self.call("/", IF_SETTINGS, "GetEnabled", reply="(b)")[0]
        except GLib.Error:
            return None

    def adapter(self):
        try:
            adapters = self.call("/", IF_DAEMON, "GetAdapters", reply="(ao)")[0]
            if adapters:
                return adapters[0]
        except GLib.Error:
            pass
        return "/nfc0"


class Card:
    def __init__(self, nfc, path):
        self.nfc, self.path = nfc, path

    def transmit(self, cla, ins, p1, p2, data=b"", le=256, retried=False):
        # PyGObject's GLib.Variant() does not accept "@" in format strings
        args = GLib.Variant("(yyyyayu)", (cla, ins, p1, p2, bytes(data), le))
        try:
            resp, sw1, sw2 = self.nfc.call(self.path, IF_ISODEP, "Transmit",
                                           args, "(ayyy)")
        except GLib.Error as e:
            raise CardError("card_communication", e.message)
        resp = bytes(resp)
        if self.nfc.debug:
            print("  > %02X %02X %02X %02X %s  < %s %02X%02X" % (
                cla, ins, p1, p2, data.hex().upper(), resp.hex().upper(),
                sw1, sw2), file=sys.stderr)
        if sw1 == 0x61:                      # more data available
            more, sw1, sw2 = self.transmit(0x00, 0xC0, 0x00, 0x00, b"",
                                           sw2 or 256)
            resp += more
        elif sw1 == 0x6C and not retried:    # wrong Le, retry once with exact one
            return self.transmit(cla, ins, p1, p2, data, sw2 or 256, True)
        return resp, sw1, sw2

    def ok(self, cla, ins, p1, p2, data=b"", le=256):
        resp, sw1, sw2 = self.transmit(cla, ins, p1, p2, data, le)
        return resp if (sw1, sw2) == (0x90, 0x00) else None

    def select(self, aid):
        return self.ok(0x00, 0xA4, 0x04, 0x00, aid)

    def read_record(self, sfi, rec):
        return self.ok(0x00, 0xB2, rec, (sfi << 3) | 4)

    def get_data(self, tag):
        resp = self.ok(0x80, 0xCA, tag >> 8, tag & 0xFF)
        return find(parse_tlv(resp), tag) if resp else None


# ---------------------------------------------------------------- EMV logic

def read_card(card):
    info = {"apps": [], "tags": {}, "log": []}
    tags = info["tags"]

    def collect(tlvs):
        for t, v in walk(tlvs):
            tags.setdefault(t, v)

    # 1. Which payment applications are on the card?
    apps = []
    ppse = card.select(PPSE)
    if ppse:
        for tag, value, children in walk_templates(parse_tlv(ppse), 0x61):
            aid = find(children, 0x4F)
            if aid:
                label = find(children, 0x50)
                prio = find(children, 0x87)
                apps.append((prio[0] & 0x0F if prio else 99, aid,
                             label.decode("ascii", "replace") if label else ""))
        apps.sort(key=lambda a: a[0])
    if not apps:
        for aid_hex, name in KNOWN_AIDS:
            if card.select(bytes.fromhex(aid_hex)) is not None:
                apps.append((0, bytes.fromhex(aid_hex), name))
                break
    if not apps:
        raise CardError("card_no_payment_app")
    info["apps"] = [(aid.hex().upper(), label) for _, aid, label in apps]

    # 2. Select the preferred application.
    aid = apps[0][1]
    fci = card.select(aid)
    if fci is None:
        raise CardError("card_refused", aid.hex().upper())
    fci_tlv = parse_tlv(fci)
    collect(fci_tlv)
    tags.setdefault(0x4F, aid)

    # 3. GET PROCESSING OPTIONS (zero-amount query).
    pdol = find(fci_tlv, 0x9F38)
    pdol_data = build_dol_data(pdol, terminal_data()) if pdol else b""
    gpo = card.ok(0x80, 0xA8, 0x00, 0x00,
                  b"\x83" + bytes([len(pdol_data)]) + pdol_data)
    afl = None
    if gpo:
        gpo_tlv = parse_tlv(gpo)
        if gpo_tlv and gpo_tlv[0][0] == 0x80:      # format 1: AIP + AFL
            v = gpo_tlv[0][1]
            tags.setdefault(0x82, v[:2])
            afl = v[2:]
        else:                                       # format 2: template 77
            collect(gpo_tlv)
            afl = find(gpo_tlv, 0x94)

    # 4. Read the records the card points to.
    if afl:
        for k in range(0, len(afl) - 3, 4):
            sfi = afl[k] >> 3
            for rec in range(afl[k + 1], afl[k + 2] + 1):
                r = card.read_record(sfi, rec)
                if r:
                    collect(parse_tlv(r))
    if 0x5A not in tags and 0x57 not in tags:
        for sfi in range(1, 5):                     # fallback: probe
            for rec in range(1, 6):
                r = card.read_record(sfi, rec)
                if r:
                    collect(parse_tlv(r))

    # 5. A few counters (not all cards answer these).
    for tag in (0x9F36, 0x9F17):
        if tag not in tags:
            v = card.get_data(tag)
            if v:
                tags[tag] = v

    # 6. Transaction log, if the card keeps one.
    for entry_tag, fmt_tag in ((0x9F4D, 0x9F4F), (0xDF4D, 0xDF4F)):
        entry = find(fci_tlv, entry_tag)
        if not entry or len(entry) < 2:
            continue
        fmt = card.get_data(fmt_tag)
        if not fmt:
            continue
        layout = parse_dol(fmt)
        for rec in range(1, entry[1] + 1):
            r = card.read_record(entry[0], rec)
            if not r:
                break
            row, pos = {}, 0
            for t, ln in layout:
                row[t] = r[pos:pos + ln]
                pos += ln
            info["log"].append(row)
        break
    return info


def walk_templates(tlvs, wanted):
    for tag, value, children in tlvs:
        if tag == wanted and children is not None:
            yield tag, value, children
        elif children:
            yield from walk_templates(children, wanted)


# ---------------------------------------------------------------- output

def luhn_ok(pan):
    total = 0
    for i, d in enumerate(reversed(pan)):
        n = int(d)
        if i % 2:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def bcd(v):
    return v.hex().upper() if v else ""


def num(v):
    try:
        return int(v.hex())
    except ValueError:
        return None


def mask(pan):
    if len(pan) <= 10:
        return pan
    middle = "*" * (len(pan) - 10)
    return pan[:6] + middle + pan[-4:]


def group(pan):
    return " ".join(pan[i:i + 4] for i in range(0, len(pan), 4))


def ascii_(v):
    return v.decode("ascii", "replace").strip() if v else ""


def brand(pan, aid):
    for a, name in KNOWN_AIDS:
        if aid.startswith(a):
            return name
    if pan.startswith("4"):
        return "Visa"
    if pan[:2] in ("51", "52", "53", "54", "55") or "2221" <= pan[:4] <= "2720":
        return "Mastercard"
    if pan[:2] in ("34", "37"):
        return "American Express"
    return "unknown"


def summarize(info):
    """Turn raw card data into plain values for display.

    Returns {"pan", "pan_masked", "pan_valid", "fields": [[label, value]],
    "log": [{"date", "amount", "currency", "merchant"}]}. "fields" never
    contains the full card number.
    """
    t = info["tags"]
    pan = bcd(t.get(0x5A)).rstrip("F")
    exp = None
    track2 = bcd(t.get(0x57))
    if track2 and "D" in track2:
        t2pan, rest = track2.split("D", 1)
        pan = pan or t2pan
        exp = rest[:4]                              # YYMM
    if t.get(0x5F24):
        exp = bcd(t[0x5F24])[:4]
    aid = bcd(t.get(0x4F) or t.get(0x84))

    f = []
    f.append(["Brand", brand(pan, aid)])
    label = ascii_(t.get(0x9F12)) or ascii_(t.get(0x50))
    if label:
        f.append(["Application", label])
    if exp:
        f.append(["Expires", "%s/%s" % (exp[2:4], exp[0:2])])
    if t.get(0x5F25):
        e = bcd(t[0x5F25])
        f.append(["Valid from", "%s/%s" % (e[2:4], e[0:2])])
    name = ascii_(t.get(0x5F20))
    if name and name.strip("/ "):
        f.append(["Name", name])
    c = num(t[0x5F28]) if t.get(0x5F28) else None
    if c is not None:
        f.append(["Issuer country", COUNTRIES.get(c, str(c))])
    cur = num(t[0x9F42]) if t.get(0x9F42) else None
    if cur is not None:
        f.append(["Currency", CURRENCIES.get(cur, str(cur))])
    if t.get(0x5F2D):
        f.append(["Languages", ascii_(t[0x5F2D])])
    if t.get(0x9F36):
        f.append(["Transaction counter", str(int.from_bytes(t[0x9F36], "big"))])
    if t.get(0x9F17):
        f.append(["PIN tries left", str(t[0x9F17][0])])
    if t.get(0x5F34):
        f.append(["Sequence number", bcd(t[0x5F34])])
    f.append(["AID", aid])
    for a, l in info["apps"][1:]:
        f.append(["Other application", ("%s %s" % (l, a)).strip()])

    log = []
    for row in info["log"]:
        d = bcd(row.get(0x9A))
        amt = row.get(0x9F02)
        n = num(amt) if amt else None
        cc = num(row[0x5F2A]) if row.get(0x5F2A) else None
        log.append({
            "date": "20%s-%s-%s" % (d[0:2], d[2:4], d[4:6]) if len(d) == 6 else "",
            "amount": "%.2f" % (n / 100) if n is not None else "",
            "currency": CURRENCIES.get(cc, str(cc) if cc is not None else ""),
            "merchant": ascii_(row.get(0x9F4E)),
        })
    return {
        "pan": group(pan) if pan else "",
        "pan_masked": group(mask(pan)) if pan else "",
        "pan_valid": luhn_ok(pan) if pan else False,
        "fields": f,
        "log": log,
    }


def show(info, full):
    s = summarize(info)
    print()
    if s["pan"]:
        num_ = s["pan"] if full else s["pan_masked"]
        print("  %-20s %s%s" % ("Number", num_,
                               "" if s["pan_valid"] else "  (checksum mismatch!)"))
    else:
        print("  %-20s %s" % ("Number", "(card did not reveal it)"))
    for label, value in s["fields"]:
        print("  %-20s %s" % (label, value))
    if s["log"]:
        print()
        print("Transaction log (stored on the card)")
        for r in s["log"]:
            print("  %s  %10s %s  %s" % (r["date"], r["amount"], r["currency"],
                                        r["merchant"]))
    print()


# ---------------------------------------------------------------- main loop

def main():
    ap = argparse.ArgumentParser(description="Read public data from a "
                                 "contactless bank card.")
    ap.add_argument("--full", action="store_true",
                    help="show the full card number (masked by default)")
    ap.add_argument("--loop", action="store_true",
                    help="keep running and read every card that is tapped")
    ap.add_argument("--debug", action="store_true",
                    help="print raw APDUs to stderr (contains card data)")
    args = ap.parse_args()

    nfc = Nfc(args.debug)
    if nfc.enabled() is False:
        print("NFC is off. Turn it on in Settings > NFC and run again.")
        return 1
    adapter = nfc.adapter()
    loop = GLib.MainLoop()
    busy = {"path": None}

    def handle_tags(tags):
        for path in tags:
            if path == busy["path"]:
                continue
            try:
                ifaces = nfc.call(path, IF_TAG, "GetInterfaces", reply="(as)")[0]
            except GLib.Error:
                continue
            if IF_ISODEP not in ifaces:
                print("That tag is not a bank card (no ISO-DEP).")
                continue
            busy["path"] = path
            print("Card found, reading... keep it still.")
            acquired = False
            try:
                try:
                    nfc.call(path, IF_TAG, "Acquire", GLib.Variant("(b)", (True,)))
                    acquired = True
                except GLib.Error:
                    pass
                show(read_card(Card(nfc, path)), args.full)
            except CardError as e:
                print("Could not read the card: %s. Try again, keep it still "
                      "against the back of the phone." % e)
            finally:
                if acquired:
                    try:
                        nfc.call(path, IF_TAG, "Release")
                    except GLib.Error:
                        pass
            if not args.loop:
                loop.quit()
                return
            print("Waiting for next card... (Ctrl+C to quit)")

    def on_signal(conn, sender, path, iface, signal, params):
        tags = params.unpack()[0]
        if not tags:
            busy["path"] = None
        GLib.idle_add(lambda: handle_tags(tags) and False)

    nfc.bus.signal_subscribe(BUS, IF_ADAPTER, "TagsChanged", adapter, None,
                             Gio.DBusSignalFlags.NONE, on_signal)
    print("Hold your card against the back of the phone "
          "(screen on and unlocked)...")
    try:
        current = nfc.call(adapter, IF_ADAPTER, "GetTags", reply="(ao)")[0]
        if current:
            GLib.idle_add(lambda: handle_tags(current) and False)
    except GLib.Error:
        pass
    try:
        loop.run()
    except KeyboardInterrupt:
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
