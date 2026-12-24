"""Tests for vault.py: encryption, PIN checks, tampering, throttling, files."""
import base64
import json
import os
import shutil
import stat
from unittest import mock

from tests.support import FakeClock, TempDirTest

import vault as V

PIN = "2580"
OTHER_PIN = "13579"
TEST_CARD = {"label": "Test Visa", "number": "4111111111111111", "expiry": "12/30",
             "name": "TESTCARD", "cvv": "123", "note": "", "brand": "Visa",
             "id": "a1", "added": "2026-01-01"}
FIXTURE = os.path.join(os.path.dirname(__file__), "data", "wallet-v1-pin2580.json")


class VaultTest(TempDirTest):
    def setUp(self):
        TempDirTest.setUp(self)
        self.clock = FakeClock()
        self.wallet = self.path("wallet", "wallet.json")

    def new_vault(self):
        return V.Vault(self.wallet, clock=self.clock)

    def make_wallet(self, cards=(TEST_CARD,)):
        v = self.new_vault()
        v.create(PIN)
        v.cards = [dict(c) for c in cards]
        v.save()
        return v

    def read_doc(self):
        with open(self.wallet) as f:
            return json.load(f)

    def read_bytes(self):
        with open(self.wallet, "rb") as f:
            return f.read()

    def write_doc(self, doc):
        with open(self.wallet, "w") as f:
            json.dump(doc, f)


class RoundTripTest(VaultTest):
    def test_saved_cards_come_back_with_the_right_pin(self):
        self.make_wallet()
        v = self.new_vault()
        v.unlock(PIN)
        self.assertTrue(v.unlocked)
        self.assertEqual(v.cards, [TEST_CARD])

    def test_file_holds_no_plaintext(self):
        self.make_wallet()
        raw = self.read_bytes()
        for secret in (b"4111111111111111", b"TESTCARD", b"Test Visa", PIN.encode()):
            self.assertNotIn(secret, raw)
        doc = json.loads(raw.decode())
        self.assertEqual(doc["v"], V.VERSION)
        self.assertEqual(doc["kdf"]["name"], "scrypt")
        self.assertEqual(len(base64.b64decode(doc["nonce"])), V.NONCE_LEN)
        self.assertEqual(len(base64.b64decode(doc["kdf"]["salt"])), 16)

    def test_non_ascii_text_survives(self):
        card = dict(TEST_CARD, name="Äiti Öljy", note="ümlaut €")
        self.make_wallet([card])
        v = self.new_vault()
        v.unlock(PIN)
        self.assertEqual(v.cards, [card])

    def test_every_save_uses_a_fresh_nonce(self):
        v = self.make_wallet()
        first = self.read_doc()
        v.save()
        second = self.read_doc()
        self.assertNotEqual(first["nonce"], second["nonce"])
        self.assertNotEqual(first["data"], second["data"])

    def test_every_wallet_gets_its_own_salt(self):
        self.make_wallet()
        salt1 = self.read_doc()["kdf"]["salt"]
        os.remove(self.wallet)
        self.make_wallet()
        self.assertNotEqual(salt1, self.read_doc()["kdf"]["salt"])

    def test_lock_forgets_key_and_cards(self):
        v = self.make_wallet()
        v.lock()
        self.assertFalse(v.unlocked)
        self.assertIsNone(v.cards)
        with self.assertRaises(V.VaultError):
            v.save()

    def test_create_refuses_to_overwrite(self):
        self.make_wallet()
        with self.assertRaises(V.VaultError):
            self.new_vault().create(OTHER_PIN)
        v = self.new_vault()
        v.unlock(PIN)
        self.assertEqual(v.cards, [TEST_CARD])

    def test_wallet_written_by_version_0_1_2_still_opens(self):
        os.makedirs(os.path.dirname(self.wallet))
        shutil.copy(FIXTURE, self.wallet)
        v = self.new_vault()
        v.unlock("2580")
        self.assertEqual(v.cards[0]["number"], "4111111111111111")
        v.save()                                   # and can be written again
        v2 = self.new_vault()
        v2.unlock("2580")
        self.assertEqual(v2.cards, v.cards)


class WrongPinTest(VaultTest):
    def test_wrong_pin_is_rejected(self):
        self.make_wallet()
        v = self.new_vault()
        with self.assertRaises(V.WrongPin):
            v.unlock(OTHER_PIN)
        self.assertFalse(v.unlocked)
        self.assertIsNone(v.cards)

    def test_non_digit_and_non_ascii_pins_are_wrong_not_crashes(self):
        self.make_wallet()
        v = self.new_vault()
        for pin in ("abcd", "", None, 1234, "٢٥٨٠"):
            with self.assertRaises(V.WrongPin):
                v.unlock(pin)

    def test_pin_format(self):
        for good in ("1234", "0000", "9" * V.MAX_PIN):
            V.check_pin_format(good)
        for bad in ("123", "9" * (V.MAX_PIN + 1), "12a4", " 1234", "١٢٣٤", None):
            with self.assertRaises(V.VaultError):
                V.check_pin_format(bad)

    def test_create_rejects_bad_pin_and_writes_nothing(self):
        v = self.new_vault()
        with self.assertRaises(V.VaultError):
            v.create("12")
        self.assertFalse(os.path.exists(self.wallet))


class TamperTest(VaultTest):
    def flip(self, field):
        doc = self.read_doc()
        raw = bytearray(base64.b64decode(doc[field]))
        raw[len(raw) // 2] ^= 0x01
        doc[field] = base64.b64encode(bytes(raw)).decode()
        self.write_doc(doc)

    def assert_refused(self):
        v = self.new_vault()
        with self.assertRaises(V.VaultError):
            v.unlock(PIN)
        self.assertFalse(v.unlocked)

    def test_flipped_ciphertext_bit(self):
        self.make_wallet()
        self.flip("data")
        self.assert_refused()

    def test_flipped_tag_bit(self):
        self.make_wallet()
        doc = self.read_doc()
        raw = bytearray(base64.b64decode(doc["data"]))
        raw[-1] ^= 0x80
        doc["data"] = base64.b64encode(bytes(raw)).decode()
        self.write_doc(doc)
        self.assert_refused()

    def test_flipped_nonce_bit(self):
        self.make_wallet()
        self.flip("nonce")
        self.assert_refused()

    def test_truncated_ciphertext(self):
        self.make_wallet()
        doc = self.read_doc()
        doc["data"] = base64.b64encode(base64.b64decode(doc["data"])[:10]).decode()
        self.write_doc(doc)
        self.assert_refused()

    def test_header_is_authenticated(self):
        # Changing the KDF parameters, even to valid ones, must fail the tag check
        # instead of silently using a different key derivation.
        self.make_wallet()
        doc = self.read_doc()
        doc["kdf"]["extra"] = 1
        self.write_doc(doc)
        self.assert_refused()

    def test_other_wallets_salt(self):
        self.make_wallet()
        doc = self.read_doc()
        doc["kdf"]["salt"] = base64.b64encode(os.urandom(16)).decode()
        self.write_doc(doc)
        self.assert_refused()

    def test_damaged_or_hostile_files_give_vault_errors(self):
        self.make_wallet()
        good = self.read_doc()
        bad_docs = [
            "not json",
            json.dumps(dict(good, v=2)),
            json.dumps(dict(good, nonce="!!!")),
            json.dumps(dict(good, nonce=base64.b64encode(b"short").decode())),
            json.dumps({k: v for k, v in good.items() if k != "data"}),
            json.dumps(dict(good, kdf="scrypt")),
            json.dumps(dict(good, kdf=dict(good["kdf"], name="pbkdf2"))),
            json.dumps(dict(good, kdf=dict(good["kdf"], n=3 ** 10))),       # not 2^k
            json.dumps(dict(good, kdf=dict(good["kdf"], n=2 ** 30))),       # too big
            json.dumps(dict(good, kdf=dict(good["kdf"], n=2 ** 22, r=32))),  # 16 GiB
            json.dumps(dict(good, kdf=dict(good["kdf"], n="many"))),
            json.dumps(dict(good, kdf=dict(good["kdf"], salt=""))),
            json.dumps([1, 2]),
        ]
        for text in bad_docs:
            with open(self.wallet, "w") as f:
                f.write(text)
            with self.subTest(text=text[:60]):
                self.assert_refused()


class ThrottleTest(VaultTest):
    def wrong(self, v, times=1):
        for _ in range(times):
            with self.assertRaises(V.WrongPin):
                v.unlock(OTHER_PIN)

    def test_free_tries_then_wait(self):
        self.make_wallet()
        v = self.new_vault()
        self.wrong(v, V.FREE_TRIES - 1)
        self.assertEqual(v.wait_seconds(), 0)
        self.wrong(v)
        self.assertEqual(v.failed_tries(), V.FREE_TRIES)
        self.assertEqual(v.wait_seconds(), V.BASE_WAIT_S)

    def test_locked_out_even_with_the_right_pin(self):
        self.make_wallet()
        v = self.new_vault()
        self.wrong(v, V.FREE_TRIES)
        with self.assertRaises(V.LockedOut) as cm:
            v.unlock(PIN)
        self.assertEqual(cm.exception.seconds, V.BASE_WAIT_S)
        self.assertFalse(v.unlocked)
        self.assertEqual(v.failed_tries(), V.FREE_TRIES)     # a refused try is not counted

    def test_wait_doubles_and_is_capped(self):
        self.make_wallet()
        v = self.new_vault()
        self.wrong(v, V.FREE_TRIES)
        expected = V.BASE_WAIT_S
        for _ in range(12):
            self.assertEqual(v.wait_seconds(), min(expected, V.MAX_WAIT_S))
            self.clock.now += v.wait_seconds()
            self.wrong(v)
            expected *= 2
        self.assertEqual(v.wait_seconds(), V.MAX_WAIT_S)

    def test_right_pin_after_the_wait_resets_the_count(self):
        self.make_wallet()
        v = self.new_vault()
        self.wrong(v, V.FREE_TRIES)
        self.clock.now += V.BASE_WAIT_S
        self.wrong(v)
        self.clock.now += 2 * V.BASE_WAIT_S
        v.unlock(PIN)
        self.assertEqual(v.failed_tries(), 0)
        self.assertFalse(os.path.exists(v.throttle_path))

    def test_count_survives_restart(self):
        self.make_wallet()
        self.wrong(self.new_vault(), V.FREE_TRIES)
        self.assertGreater(self.new_vault().wait_seconds(), 0)

    def test_clock_going_backwards_does_not_lift_the_wait(self):
        self.make_wallet()
        v = self.new_vault()
        self.wrong(v, V.FREE_TRIES)
        self.clock.now -= 10 * V.MAX_WAIT_S
        self.assertEqual(v.wait_seconds(), V.BASE_WAIT_S)

    def test_try_is_counted_before_the_key_is_derived(self):
        # Killing the app while scrypt runs must not make the guess free.
        self.make_wallet()
        v = self.new_vault()
        with mock.patch.object(V, "derive_key", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                v.unlock(OTHER_PIN)
        self.assertEqual(v.failed_tries(), 1)

    def test_damaged_file_is_not_a_try(self):
        self.make_wallet()
        with open(self.wallet, "w") as f:
            f.write("{}")
        v = self.new_vault()
        with self.assertRaises(V.VaultError):
            v.unlock(PIN)
        self.assertEqual(v.failed_tries(), 0)

    def test_garbage_throttle_file_counts_as_zero(self):
        self.make_wallet()
        v = self.new_vault()
        with open(v.throttle_path, "w") as f:
            f.write("[")
        self.assertEqual(v.wait_seconds(), 0)
        v.unlock(PIN)


class ChangePinTest(VaultTest):
    def test_new_pin_works_old_does_not(self):
        v = self.make_wallet()
        salt = self.read_doc()["kdf"]["salt"]
        v.change_pin(PIN, OTHER_PIN)
        self.assertNotEqual(self.read_doc()["kdf"]["salt"], salt)
        with self.assertRaises(V.WrongPin):
            self.new_vault().unlock(PIN)
        v2 = self.new_vault()
        v2.unlock(OTHER_PIN)
        self.assertEqual(v2.cards, [TEST_CARD])

    def test_failed_save_keeps_the_old_pin(self):
        v = self.make_wallet()
        with mock.patch.object(V, "_write_atomic", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                v.change_pin(PIN, OTHER_PIN)
        v.save()
        with self.assertRaises(V.WrongPin):
            self.new_vault().unlock(OTHER_PIN)
        v2 = self.new_vault()
        v2.unlock(PIN)
        self.assertEqual(v2.cards, [TEST_CARD])

    def test_wrong_old_pin_is_counted_and_throttled(self):
        v = self.make_wallet()
        for _ in range(V.FREE_TRIES):
            with self.assertRaises(V.WrongPin):
                v.change_pin("0000", OTHER_PIN)
        with self.assertRaises(V.LockedOut):
            v.change_pin(PIN, OTHER_PIN)
        self.clock.now += V.MAX_WAIT_S
        v.change_pin(PIN, OTHER_PIN)
        self.assertEqual(v.failed_tries(), 0)

    def test_needs_unlocked_wallet_and_valid_new_pin(self):
        v = self.make_wallet()
        with self.assertRaises(V.VaultError):
            v.change_pin(PIN, "12")
        v.lock()
        with self.assertRaises(V.VaultError):
            v.change_pin(PIN, OTHER_PIN)


class FilesTest(VaultTest):
    def mode(self, path):
        return stat.S_IMODE(os.stat(path).st_mode)

    def test_wallet_and_throttle_files_are_private(self):
        old_umask = os.umask(0)
        try:
            v = self.make_wallet()
            with self.assertRaises(V.WrongPin):
                self.new_vault().unlock(OTHER_PIN)
        finally:
            os.umask(old_umask)
        self.assertEqual(self.mode(self.wallet), 0o600)
        self.assertEqual(self.mode(v.throttle_path), 0o600)
        self.assertEqual(self.mode(os.path.dirname(self.wallet)), 0o700)

    def test_stale_temp_file_does_not_leak_its_permissions(self):
        v = self.make_wallet()
        tmp = self.wallet + ".tmp"
        with open(tmp, "w") as f:
            f.write("stale")
        os.chmod(tmp, 0o644)
        v.save()
        self.assertEqual(self.mode(self.wallet), 0o600)
        self.assertFalse(os.path.exists(tmp))

    def test_failed_write_keeps_the_old_wallet(self):
        v = self.make_wallet()
        before = self.read_bytes()
        v.cards = []
        with mock.patch.object(V.os, "fsync", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                v.save()
        self.assertEqual(self.read_bytes(), before)
        self.assertFalse(os.path.exists(self.wallet + ".tmp"))

    def test_delete_all_removes_wallet_and_tries(self):
        v = self.make_wallet()
        with self.assertRaises(V.WrongPin):
            self.new_vault().unlock(OTHER_PIN)
        v.delete_all()
        self.assertFalse(v.exists())
        self.assertFalse(os.path.exists(v.throttle_path))
        self.assertFalse(v.unlocked)


class GcmTest(VaultTest):
    def test_known_answer(self):
        # NIST GCM test vector (McGrew & Viega, test case 13): zero key and IV,
        # empty plaintext.
        tag = V.gcm().encrypt(bytes(32), bytes(12), b"", b"")
        self.assertEqual(tag.hex(), "530f8afbc74536b9a963b4f1c4cb738b")
        self.assertEqual(V.gcm().decrypt(bytes(32), bytes(12), b"", tag), b"")

    def test_wrong_aad_fails(self):
        key, nonce = os.urandom(32), os.urandom(12)
        blob = V.gcm().encrypt(key, nonce, b"header", b"secret")
        self.assertEqual(V.gcm().decrypt(key, nonce, b"header", blob), b"secret")
        self.assertIsNone(V.gcm().decrypt(key, nonce, b"headeR", blob))
        self.assertIsNone(V.gcm().decrypt(key, nonce, b"header", blob[:5]))
