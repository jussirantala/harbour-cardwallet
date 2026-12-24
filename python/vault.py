"""Encrypted card storage for Card Wallet.

The wallet is one JSON file. The cards inside it are encrypted with
AES-256-GCM; the key is derived from the user's PIN with scrypt.

File format (version 1):
    {"v": 1,
     "kdf": {"name": "scrypt", "n": 262144, "r": 8, "p": 1, "salt": b64},
     "nonce": b64 (12 bytes),
     "data": b64 (ciphertext + 16-byte GCM tag)}

The plaintext is JSON: {"cards": [ {card fields...}, ... ]}.
The whole header (v, kdf) is authenticated as GCM additional data, so the
parameters cannot be swapped for weaker ones without the PIN check failing.

AES-GCM comes from the system OpenSSL (libcrypto.so.3) through ctypes,
because Sailfish OS does not ship the "cryptography" Python module.
Wrong-PIN throttling is kept in a separate plain file: it only limits
guessing through the app, not by someone who has copied the wallet file.
An attempt is counted before the key is derived, so killing the app in the
middle of a try does not make the try free.
"""
import base64
import ctypes
import ctypes.util
import hashlib
import hmac
import json
import os
import time

VERSION = 1
SCRYPT_N = 2 ** 18          # ~0.7 s and 256 MB on a 2026 Sailfish phone
SCRYPT_R = 8
SCRYPT_P = 1
KEY_LEN = 32
NONCE_LEN = 12
TAG_LEN = 16
MIN_PIN = 4
MAX_PIN = 32
MAX_SCRYPT_MEM = 2 ** 30    # 1 GiB; the default parameters use 256 MiB

FREE_TRIES = 5              # wrong PINs before the app starts making you wait
BASE_WAIT_S = 30            # then 30 s, 60 s, 120 s, ... up to MAX_WAIT_S
MAX_WAIT_S = 3600


# A VaultError whose message is one of these codes is shown to the user (QML
# maps the code to translated text); any other message is a technical detail
# that the backend reports as "internal".
PIN_NOT_DIGITS = "pin_not_digits"
PIN_TOO_SHORT = "pin_too_short"
PIN_TOO_LONG = "pin_too_long"
WALLET_EXISTS = "wallet_exists"
WALLET_DAMAGED = "wallet_damaged"
WALLET_VERSION = "wallet_version"
WALLET_LOCKED = "wallet_locked"
USER_ERROR_CODES = frozenset((PIN_NOT_DIGITS, PIN_TOO_SHORT, PIN_TOO_LONG, WALLET_EXISTS,
                              WALLET_DAMAGED, WALLET_VERSION, WALLET_LOCKED))


class VaultError(Exception):
    pass


class WrongPin(VaultError):
    pass


class LockedOut(VaultError):
    def __init__(self, seconds):
        VaultError.__init__(self, "too many wrong PINs, wait %d s" % seconds)
        self.seconds = seconds


# ---------------------------------------------------------------- AES-GCM

class _Gcm:
    EVP_CTRL_GCM_SET_IVLEN = 0x9
    EVP_CTRL_GCM_GET_TAG = 0x10
    EVP_CTRL_GCM_SET_TAG = 0x11

    def __init__(self):
        name = None
        for cand in ("libcrypto.so.3", ctypes.util.find_library("crypto")):
            if not cand:
                continue
            try:
                self.lib = ctypes.CDLL(cand)
                name = cand
                break
            except OSError:
                pass
        if name is None:
            raise VaultError("OpenSSL libcrypto not found")
        L = self.lib
        L.EVP_CIPHER_CTX_new.restype = ctypes.c_void_p
        L.EVP_CIPHER_CTX_free.argtypes = [ctypes.c_void_p]
        L.EVP_aes_256_gcm.restype = ctypes.c_void_p
        for f in (L.EVP_EncryptInit_ex, L.EVP_DecryptInit_ex):
            f.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                          ctypes.c_char_p, ctypes.c_char_p]
        for f in (L.EVP_EncryptUpdate, L.EVP_DecryptUpdate):
            f.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                          ctypes.POINTER(ctypes.c_int), ctypes.c_char_p, ctypes.c_int]
        for f in (L.EVP_EncryptFinal_ex, L.EVP_DecryptFinal_ex):
            f.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)]
        L.EVP_CIPHER_CTX_ctrl.argtypes = [ctypes.c_void_p, ctypes.c_int,
                                          ctypes.c_int, ctypes.c_void_p]

    def _run(self, encrypt, key, nonce, aad, data, tag=None):
        if len(key) != KEY_LEN or len(nonce) != NONCE_LEN:
            raise VaultError("bad key or nonce length")
        L = self.lib
        ctx = L.EVP_CIPHER_CTX_new()
        if not ctx:
            raise VaultError("EVP_CIPHER_CTX_new failed")
        init = L.EVP_EncryptInit_ex if encrypt else L.EVP_DecryptInit_ex
        update = L.EVP_EncryptUpdate if encrypt else L.EVP_DecryptUpdate
        final = L.EVP_EncryptFinal_ex if encrypt else L.EVP_DecryptFinal_ex
        try:
            n = ctypes.c_int(0)
            if init(ctx, L.EVP_aes_256_gcm(), None, None, None) != 1:
                raise VaultError("cipher init failed")
            if L.EVP_CIPHER_CTX_ctrl(ctx, self.EVP_CTRL_GCM_SET_IVLEN, NONCE_LEN, None) != 1:
                raise VaultError("set IV length failed")
            if init(ctx, None, None, key, nonce) != 1:
                raise VaultError("key init failed")
            if aad and update(ctx, None, ctypes.byref(n), aad, len(aad)) != 1:
                raise VaultError("AAD failed")
            out = ctypes.create_string_buffer(len(data) + 16)
            if update(ctx, out, ctypes.byref(n), data, len(data)) != 1:
                raise VaultError("cipher update failed")
            total = n.value
            if not encrypt:
                tbuf = ctypes.create_string_buffer(tag, TAG_LEN)
                if L.EVP_CIPHER_CTX_ctrl(ctx, self.EVP_CTRL_GCM_SET_TAG, TAG_LEN, tbuf) != 1:
                    raise VaultError("set tag failed")
            fbuf = ctypes.create_string_buffer(16)
            if final(ctx, fbuf, ctypes.byref(n)) != 1:
                if encrypt:
                    raise VaultError("cipher final failed")
                return None                     # tag mismatch: wrong key or tampered
            result = out.raw[:total] + fbuf.raw[:n.value]
            if encrypt:
                tbuf = ctypes.create_string_buffer(TAG_LEN)
                if L.EVP_CIPHER_CTX_ctrl(ctx, self.EVP_CTRL_GCM_GET_TAG, TAG_LEN, tbuf) != 1:
                    raise VaultError("get tag failed")
                return result + tbuf.raw
            return result
        finally:
            L.EVP_CIPHER_CTX_free(ctx)

    def encrypt(self, key, nonce, aad, plaintext):
        return self._run(True, key, nonce, aad, plaintext)

    def decrypt(self, key, nonce, aad, blob):
        if len(blob) < TAG_LEN:
            return None
        return self._run(False, key, nonce, aad, blob[:-TAG_LEN], blob[-TAG_LEN:])


_gcm = None


def gcm():
    global _gcm
    if _gcm is None:
        _gcm = _Gcm()
    return _gcm


# ---------------------------------------------------------------- helpers

def _b64(b):
    return base64.b64encode(b).decode("ascii")


def _unb64(s):
    return base64.b64decode(s.encode("ascii"), validate=True)


def _is_ascii_digits(pin):
    return isinstance(pin, str) and pin.isascii() and pin.isdigit()


def check_pin_format(pin):
    if not _is_ascii_digits(pin):
        raise VaultError(PIN_NOT_DIGITS)
    if len(pin) < MIN_PIN:
        raise VaultError(PIN_TOO_SHORT)
    if len(pin) > MAX_PIN:
        raise VaultError(PIN_TOO_LONG)


def derive_key(pin, kdf):
    try:
        if kdf.get("name") != "scrypt":
            raise VaultError(WALLET_DAMAGED)
        n, r, p = int(kdf["n"]), int(kdf["r"]), int(kdf["p"])
        salt = _unb64(kdf["salt"])
    except (ValueError, KeyError, TypeError, AttributeError):
        raise VaultError(WALLET_DAMAGED)
    # Refuse absurd parameters from a damaged or hostile file: N must be a
    # power of two and scrypt may use at most MAX_SCRYPT_MEM bytes.
    if not (2 ** 14 <= n <= 2 ** 22 and n & (n - 1) == 0 and 1 <= r <= 32
            and 1 <= p <= 4 and 128 * r * n <= MAX_SCRYPT_MEM
            and len(salt) >= 16):
        raise VaultError(WALLET_DAMAGED)
    return hashlib.scrypt(pin.encode("ascii"), salt=salt,
                          n=n, r=r, p=p, dklen=KEY_LEN,
                          maxmem=128 * r * n * p + 64 * 1024 * 1024)


def _header(kdf):
    return {"v": VERSION, "kdf": kdf}


def _aad(header):
    return json.dumps(header, sort_keys=True, separators=(",", ":")).encode("ascii")


def _write_atomic(path, data):
    """Write `data` to `path` (mode 0600, directory 0700) so that a crash
    leaves either the old or the new file, never a mix."""
    d = os.path.dirname(path)
    os.makedirs(d, mode=0o700, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except OSError:
        pass
    tmp = path + ".tmp"
    try:
        os.remove(tmp)                  # a leftover may have other permissions
    except FileNotFoundError:
        pass
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        try:
            os.fchmod(fd, 0o600)        # O_CREAT's mode is filtered by umask
            view = memoryview(data)
            while view:
                view = view[os.write(fd, view):]
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    try:
        dfd = os.open(d, os.O_RDONLY)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    except OSError:
        pass


# ---------------------------------------------------------------- vault

class Vault:
    def __init__(self, path, throttle_path=None, clock=time.time):
        self.path = path
        self.throttle_path = throttle_path or path + ".tries"
        self.clock = clock
        self._key = None
        self._kdf = None
        self.cards = None

    # -- state

    def exists(self):
        return os.path.exists(self.path)

    @property
    def unlocked(self):
        return self._key is not None

    def lock(self):
        self._key = None
        self._kdf = None
        self.cards = None

    # -- throttling

    def _tries(self):
        try:
            with open(self.throttle_path) as f:
                t = json.load(f)
            return int(t.get("failed", 0)), float(t.get("last", 0))
        except (OSError, ValueError, TypeError, AttributeError):
            return 0, 0.0

    def _set_tries(self, failed, last):
        if failed == 0:
            try:
                os.remove(self.throttle_path)
            except FileNotFoundError:
                pass
            return
        _write_atomic(self.throttle_path,
                      json.dumps({"failed": failed, "last": last}).encode("ascii"))

    def wait_seconds(self):
        """Seconds until the next PIN attempt is allowed (0 = now)."""
        failed, last = self._tries()
        if failed < FREE_TRIES:
            return 0
        wait = min(BASE_WAIT_S * 2 ** (failed - FREE_TRIES), MAX_WAIT_S)
        now = self.clock()
        if last > now:                        # clock went backwards
            last = now
        return max(0, int(round(last + wait - now)))

    def failed_tries(self):
        return self._tries()[0]

    # -- create / open / save

    def create(self, pin):
        if self.exists():
            raise VaultError(WALLET_EXISTS)
        check_pin_format(pin)
        kdf = {"name": "scrypt", "n": SCRYPT_N, "r": SCRYPT_R, "p": SCRYPT_P,
               "salt": _b64(os.urandom(16))}
        self._key = derive_key(pin, kdf)
        self._kdf = kdf
        self.cards = []
        self.save()
        self._set_tries(0, 0)

    def _count_try(self):
        """Count a PIN attempt before checking it (reset when it succeeds)."""
        wait = self.wait_seconds()
        if wait > 0:
            raise LockedOut(wait)
        failed, _ = self._tries()
        self._set_tries(failed + 1, self.clock())

    def unlock(self, pin):
        with open(self.path, "rb") as f:
            try:
                doc = json.loads(f.read().decode("utf-8"))
                if doc.get("v") != VERSION:
                    raise VaultError(WALLET_VERSION)
                kdf, nonce, blob = doc["kdf"], _unb64(doc["nonce"]), _unb64(doc["data"])
                if not isinstance(kdf, dict) or len(nonce) != NONCE_LEN:
                    raise ValueError
            except (ValueError, KeyError, TypeError, AttributeError):
                raise VaultError(WALLET_DAMAGED)
        self._count_try()
        if not _is_ascii_digits(pin):
            raise WrongPin("wrong PIN")
        key = derive_key(pin, kdf)
        plain = gcm().decrypt(key, nonce, _aad(_header(kdf)), blob)
        if plain is None:
            raise WrongPin("wrong PIN")
        self._set_tries(0, 0)
        try:
            data = json.loads(plain.decode("utf-8"))
            cards = data["cards"]
            if not isinstance(cards, list):
                raise TypeError
        except (ValueError, KeyError, TypeError):
            raise VaultError(WALLET_DAMAGED)
        self._key, self._kdf, self.cards = key, kdf, cards

    def save(self):
        if not self.unlocked:
            raise VaultError(WALLET_LOCKED)
        nonce = os.urandom(NONCE_LEN)       # fresh nonce on every save
        header = _header(self._kdf)
        plain = json.dumps({"cards": self.cards}, ensure_ascii=False).encode("utf-8")
        blob = gcm().encrypt(self._key, nonce, _aad(header), plain)
        doc = dict(header, nonce=_b64(nonce), data=_b64(blob))
        _write_atomic(self.path, json.dumps(doc, indent=1).encode("ascii"))

    def change_pin(self, old_pin, new_pin):
        if not self.unlocked:
            raise VaultError(WALLET_LOCKED)
        check_pin_format(new_pin)
        # Same throttling as unlock(), so an open wallet is not a free PIN oracle.
        self._count_try()
        if not _is_ascii_digits(old_pin) or not hmac.compare_digest(
                derive_key(old_pin, self._kdf), self._key):
            raise WrongPin("wrong PIN")
        self._set_tries(0, 0)
        kdf = dict(self._kdf, salt=_b64(os.urandom(16)),
                   n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P)
        old_key, old_kdf = self._key, self._kdf
        self._key = derive_key(new_pin, kdf)
        self._kdf = kdf
        try:
            self.save()
        except BaseException:
            # The file still has the old PIN: keep the session on it too, or a
            # later save would silently re-encrypt under the rejected new PIN.
            self._key, self._kdf = old_key, old_kdf
            raise

    def delete_all(self):
        """Remove the wallet file (used for "forgot PIN: start over")."""
        self.lock()
        for p in (self.path, self.throttle_path):
            try:
                os.remove(p)
            except FileNotFoundError:
                pass
