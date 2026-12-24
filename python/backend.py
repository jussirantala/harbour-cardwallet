"""PyOtherSide backend for Card Wallet.

QML calls the functions on `backend` (they run in PyOtherSide's thread).
While the add/edit form is open, a background thread polls nfcd for a
card and sends events to QML:
  ("nfc", "off" | "waiting" | "reading" | "error")
  ("cardread", {"number", "expiry", "name", "brand"})
  ("cardfailed", code)

Every reply to QML is a plain dict; errors are returned, not raised.
Nothing here is user-visible English: an error is a short code in the
"error" field (or the "cardfailed" event) and QML maps it to translated
text. Codes:
  card_number_missing card_number_length expiry_format cvv_format   (check, save_card)
  pin_not_digits pin_too_short pin_too_long                         (create, change_pin)
  wallet_exists wallet_damaged wallet_version wallet_locked         (create, unlock, ...)
  wrong_pin too_many_pins wrong_current_pin                         (unlock, change_pin)
  save_failed                                                       (save_card, delete_card, move_card)
  internal                                                          (anything unexpected)
  card_not_bank_card card_no_number card_communication
  card_no_payment_app card_refused                                  (cardfailed events)
Technical text for the log goes in the "detail" field and is never shown.
"""
import datetime
import os
import sys
import threading
import time
import traceback
import uuid

import pyotherside

import vault as V

POLL_S = 0.3

FIELDS = ("label", "number", "expiry", "name", "cvv", "note", "brand")


def data_dir():
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    return os.path.join(base, "harbour-cardwallet", "harbour-cardwallet")


# Sample wallet for screenshots and for trying the app without a card or NFC.
# Put an empty file named DEMO in the data directory (or set CARDWALLET_DEMO=1)
# and the app opens this wallet instead of your own. The card numbers are
# published test numbers; none of them is anyone's card, and the vault is a
# separate file in the "demo" subdirectory, so your real wallet is never
# touched. Demo mode is decided once, when the Backend is made, and the public
# DEMO_PIN is only ever offered for that separate file.
DEMO_PIN = "1234"
DEMO_CARDS = [
    {"label": "Sample Visa", "number": "4000000000000002", "expiry": "12/34",
     "name": "TESTCARD"},
    {"label": "Sample Mastercard", "number": "5500000000000004", "expiry": "06/35",
     "name": "TESTCARD"},
]


def demo_mode():
    return os.environ.get("CARDWALLET_DEMO") == "1" or os.path.exists(
        os.path.join(data_dir(), "DEMO"))


# ---------------------------------------------------------------- card data

def digits(s):
    return "".join(c for c in str(s) if c.isdigit())


def luhn_ok(number):
    n = digits(number)
    if len(n) < 12:
        return False
    total = 0
    for i, ch in enumerate(reversed(n)):
        d = int(ch)
        if i % 2:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def brand_of(number):
    n = digits(number)
    if n.startswith("4"):
        return "Visa"
    if n[:2] in ("51", "52", "53", "54", "55") or "2221" <= n[:4] <= "2720":
        return "Mastercard"
    if n[:2] in ("34", "37"):
        return "American Express"
    if n[:4] == "6011" or n[:2] == "65":
        return "Discover"
    if "3528" <= n[:4] <= "3589":
        return "JCB"
    return ""


def group(number):
    n = digits(number)
    if len(n) == 15:                               # Amex: 4-6-5
        return " ".join((n[:4], n[4:10], n[10:]))
    return " ".join(n[i:i + 4] for i in range(0, len(n), 4))


def normalize_expiry(s):
    """'1/27', '01/2027', '0127' -> '01/27'. Returns "" if empty, None if bad."""
    s = str(s).strip()
    if not s:
        return ""
    d = digits(s)
    if "/" in s:
        m, y = s.split("/", 1)
        m, y = digits(m), digits(y)
    elif len(d) in (4, 6):
        m, y = d[:2], d[2:]
    else:
        return None
    if not m or not y or not 1 <= int(m) <= 12:
        return None
    if len(y) == 4:
        y = y[2:]
    if len(y) != 2:
        return None
    return "%02d/%s" % (int(m), y)


def expired(expiry):
    if not expiry:
        return False
    m, y = expiry.split("/")
    today = datetime.date.today()
    return (2000 + int(y), int(m)) < (today.year, today.month)


def validate(card):
    """Clean up a card dict from QML. Returns (card, error)."""
    c = {k: str(card.get(k, "") or "").strip() for k in FIELDS}
    c["number"] = digits(c["number"])
    if not c["number"]:
        return None, "card_number_missing"
    if not 8 <= len(c["number"]) <= 19:
        return None, "card_number_length"
    exp = normalize_expiry(c["expiry"])
    if exp is None:
        return None, "expiry_format"
    c["expiry"] = exp
    c["cvv"] = digits(c["cvv"])
    if card.get("cvv") and len(c["cvv"]) not in (3, 4):
        return None, "cvv_format"
    c["brand"] = c["brand"] or brand_of(c["number"])
    for k in ("label", "name", "note"):
        c[k] = c[k][:200]
    return c, ""


def for_qml(card):
    c = dict(card)
    c["numberGrouped"] = group(card.get("number", ""))
    c["last4"] = digits(card.get("number", ""))[-4:]
    c["luhnOk"] = luhn_ok(card.get("number", ""))
    c["expired"] = expired(card.get("expiry", ""))
    return c


# ---------------------------------------------------------------- NFC

def emv_name(raw):
    """EMV stores 'SURNAME/FIRST' or a placeholder. Returns a display name or ""."""
    name = raw.strip().strip("/").strip()
    words = set(name.upper().replace("/", " ").split())
    if not name or words & {"CARDHOLDER", "CUSTOMER", "HOLDER"}:
        return ""
    if "/" in raw:
        last, first = raw.split("/", 1)
        name = ("%s %s" % (first.strip(), last.strip())).strip()
    return name.title()


def card_basics(info):
    """Number, expiry, name and brand from emvread.read_card() output."""
    import emvread
    t = info["tags"]
    pan = emvread.bcd(t.get(0x5A)).rstrip("F")
    exp = None
    track2 = emvread.bcd(t.get(0x57))
    if track2 and "D" in track2:
        t2pan, rest = track2.split("D", 1)
        pan = pan or t2pan
        exp = rest[:4]                              # YYMM
    if t.get(0x5F24):
        exp = emvread.bcd(t[0x5F24])[:4]
    aid = emvread.bcd(t.get(0x4F) or t.get(0x84))
    brand = emvread.brand(pan, aid) if pan else ""
    label = emvread.ascii_(t.get(0x9F12)) or emvread.ascii_(t.get(0x50))
    return {
        "number": pan,
        "expiry": "%s/%s" % (exp[2:4], exp[0:2]) if exp and len(exp) == 4 else "",
        "name": emv_name(emvread.ascii_(t.get(0x5F20))),
        "brand": "" if brand == "unknown" else brand,
        "application": label,
    }


class Scanner:
    def __init__(self):
        self.nfc = None
        self.active = False
        self.thread = None
        self.last_tag = None
        self.state = None

    def set_active(self, on):
        self.active = bool(on)
        if not on:
            self.last_tag = None
            self.state = None
        elif self.thread is None:
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()

    def _nfc(self):
        import emvread
        if self.nfc is None:
            self.nfc = emvread.Nfc()
        return self.nfc

    def _set_state(self, s):
        if s != self.state:
            self.state = s
            pyotherside.send("nfc", s)

    def _run(self):
        from gi.repository import GLib
        while True:
            if self.active:
                try:
                    self._poll()
                except GLib.Error:
                    self.nfc = None
                    self._set_state("error")
                    time.sleep(2)
                except Exception as e:
                    traceback.print_exc()
                    pyotherside.send("cardfailed", "internal")
                    self._set_state("waiting")
            time.sleep(POLL_S)

    def _poll(self):
        from gi.repository import GLib
        import emvread
        nfc = self._nfc()
        if nfc.enabled() is False:
            self.last_tag = None
            self._set_state("off")
            return
        adapter = nfc.adapter()
        tags = nfc.call(adapter, emvread.IF_ADAPTER, "GetTags", reply="(ao)")[0]
        if not tags:
            self.last_tag = None
            self._set_state("waiting")
            return
        path = tags[0]
        if path == self.last_tag:
            return
        self.last_tag = path
        ifaces = nfc.call(path, emvread.IF_TAG, "GetInterfaces", reply="(as)")[0]
        if emvread.IF_ISODEP not in ifaces:
            pyotherside.send("cardfailed", "card_not_bank_card")
            return
        self._set_state("reading")
        acquired = False
        try:
            try:
                nfc.call(path, emvread.IF_TAG, "Acquire", GLib.Variant("(b)", (True,)))
                acquired = True
            except GLib.Error:
                pass
            info = emvread.read_card(emvread.Card(nfc, path))
            basics = card_basics(info)
            if not self.active:
                return
            if basics["number"]:
                pyotherside.send("cardread", basics)
            else:
                pyotherside.send("cardfailed", "card_no_number")
        except emvread.CardError as e:
            if e.detail:
                print("card read failed: %s (%s)" % (e.code, e.detail), file=sys.stderr)
            pyotherside.send("cardfailed", e.code)
        finally:
            if acquired:
                try:
                    nfc.call(path, emvread.IF_TAG, "Release")
                except GLib.Error:
                    pass
            self._set_state("waiting")


# ---------------------------------------------------------------- API for QML

class Backend:
    def __init__(self, directory=None, demo=False):
        d = directory or data_dir()
        self.demo = bool(demo)
        if self.demo:
            d = os.path.join(d, "demo")
        self.vault = V.Vault(os.path.join(d, "wallet.json"))
        self.scanner = Scanner()
        self.lock_ = threading.Lock()

    def _ok(self, **kw):
        kw.setdefault("error", "")
        return kw

    def _vault_error(self, e, **kw):
        """Error reply for a VaultError/OSError: a known code, else "internal"."""
        code = str(e)
        if isinstance(e, V.VaultError) and code in V.USER_ERROR_CODES:
            return self._ok(error=code, **kw)
        print("internal error: %r" % (e,), file=sys.stderr)
        return self._ok(error="internal", detail=code, **kw)

    def _save_failed(self, e):
        print("could not save: %r" % (e,), file=sys.stderr)
        return self._ok(error="save_failed", detail=str(e))

    def status(self):
        return {"exists": self.vault.exists(), "unlocked": self.vault.unlocked,
                "wait": self.vault.wait_seconds(),
                "failed": self.vault.failed_tries(), "minPin": V.MIN_PIN, "maxPin": V.MAX_PIN,
                "demo": self.demo,
                # only set for the sample wallet, whose PIN is public
                "demoPin": DEMO_PIN if self.demo else ""}

    def create(self, pin):
        with self.lock_:
            try:
                self.vault.create(pin)
                return self._ok()
            except (V.VaultError, OSError) as e:
                return self._vault_error(e)

    def unlock(self, pin):
        with self.lock_:
            try:
                self.vault.unlock(pin)
                return self._ok()
            except V.LockedOut as e:
                return self._ok(error="too_many_pins", wait=e.seconds)
            except V.WrongPin:
                return self._ok(error="wrong_pin", wait=self.vault.wait_seconds(),
                                failed=self.vault.failed_tries())
            except (V.VaultError, OSError) as e:
                return self._vault_error(e)

    def lock(self):
        with self.lock_:
            self.scanner.set_active(False)
            self.vault.lock()

    def cards(self):
        with self.lock_:
            if not self.vault.unlocked:
                return []
            return [for_qml(c) for c in self.vault.cards]

    def check(self, card):
        """Validate without saving (for the form's live hints)."""
        c, err = validate(card)
        if err:
            return self._ok(error=err)
        return self._ok(card=for_qml(c))

    def save_card(self, card):
        with self.lock_:
            if not self.vault.unlocked:
                return self._ok(error="wallet_locked")
            c, err = validate(card)
            if err:
                return self._ok(error=err)
            cid = str(card.get("id") or "")
            cards = self.vault.cards
            old = next((x for x in cards if x.get("id") == cid), None) if cid else None
            if old is not None:
                c["id"], c["added"] = cid, old.get("added", "")
                new_cards = [c if x is old else x for x in cards]
            else:
                c["id"] = uuid.uuid4().hex
                c["added"] = datetime.date.today().isoformat()
                new_cards = cards + [c]
            prev = self.vault.cards
            self.vault.cards = new_cards
            try:
                self.vault.save()
            except Exception as e:
                self.vault.cards = prev
                return self._save_failed(e)
            return self._ok(id=c["id"])

    def delete_card(self, cid):
        with self.lock_:
            if not self.vault.unlocked:
                return self._ok(error="wallet_locked")
            prev = self.vault.cards
            self.vault.cards = [x for x in prev if x.get("id") != cid]
            try:
                self.vault.save()
            except Exception as e:
                self.vault.cards = prev
                return self._save_failed(e)
            return self._ok()

    def move_card(self, cid, delta):
        with self.lock_:
            cards = list(self.vault.cards or [])
            i = next((k for k, x in enumerate(cards) if x.get("id") == cid), -1)
            j = i + int(delta)
            if i < 0 or not 0 <= j < len(cards):
                return self._ok()
            cards[i], cards[j] = cards[j], cards[i]
            prev, self.vault.cards = self.vault.cards, cards
            try:
                self.vault.save()
            except Exception as e:
                self.vault.cards = prev
                return self._save_failed(e)
            return self._ok()

    def change_pin(self, old, new):
        with self.lock_:
            try:
                self.vault.change_pin(old, new)
                return self._ok()
            except V.LockedOut as e:
                return self._ok(error="too_many_pins", wait=e.seconds)
            except V.WrongPin:
                return self._ok(error="wrong_current_pin")
            except (V.VaultError, OSError) as e:
                return self._vault_error(e)

    def reset(self):
        """Forgot the PIN: delete the wallet and start over."""
        with self.lock_:
            self.scanner.set_active(False)
            self.vault.delete_all()
            return self._ok()

    def demo_setup(self):
        """Open the sample wallet, unlocked, so screenshots and the UI can be
        checked without a card or a PIN."""
        if not self.demo:
            raise V.VaultError("not in demo mode")
        if not self.vault.exists():
            self.create(DEMO_PIN)
        elif not self.vault.unlocked:
            self.unlock(DEMO_PIN)
        if not self.vault.cards:
            for card in DEMO_CARDS:
                self.save_card(card)

    def scan(self, on):
        self.scanner.set_active(bool(on) and self.vault.unlocked)


backend = Backend(demo=demo_mode())
if backend.demo:
    backend.demo_setup()
