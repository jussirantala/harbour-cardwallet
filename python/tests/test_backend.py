"""Tests for backend.py: card validation and formatting, the QML API, and
the isolation of the sample (DEMO) wallet from the user's own wallet."""
import datetime
import os
from unittest import mock

from tests.support import TempDirTest, import_backend

import vault as V

B = import_backend()

# Published test numbers only.
VISA = "4111111111111111"
VISA_2 = "4000000000000002"
MASTERCARD = "5500000000000004"
MASTERCARD_2SERIES = "2223000048400011"
AMEX = "378282246310005"
DISCOVER = "6011111111111117"
JCB = "3530111333300000"


class LuhnTest(TempDirTest):
    def test_valid_test_numbers(self):
        for n in (VISA, VISA_2, MASTERCARD, MASTERCARD_2SERIES, AMEX, DISCOVER, JCB,
                  "4111 1111 1111 1111", "4111-1111-1111-1111"):
            self.assertTrue(B.luhn_ok(n), n)

    def test_typos_and_short_numbers_fail(self):
        for n in ("4111111111111112", "4111111111111121", "", "0", "4242", "abc"):
            self.assertFalse(B.luhn_ok(n), n)


class FormattingTest(TempDirTest):
    def test_brand_from_number(self):
        self.assertEqual(B.brand_of(VISA), "Visa")
        self.assertEqual(B.brand_of(MASTERCARD), "Mastercard")
        self.assertEqual(B.brand_of(MASTERCARD_2SERIES), "Mastercard")
        self.assertEqual(B.brand_of(AMEX), "American Express")
        self.assertEqual(B.brand_of(DISCOVER), "Discover")
        self.assertEqual(B.brand_of(JCB), "JCB")
        self.assertEqual(B.brand_of("9999999999999999"), "")

    def test_grouping(self):
        self.assertEqual(B.group(VISA), "4111 1111 1111 1111")
        self.assertEqual(B.group(AMEX), "3782 822463 10005")
        self.assertEqual(B.group("4111 1111-1111 1111"), "4111 1111 1111 1111")
        self.assertEqual(B.group("1234567890123456789"), "1234 5678 9012 3456 789")

    def test_expiry_normalisation(self):
        cases = {"1/27": "01/27", "01/27": "01/27", "01/2027": "01/27",
                 "0127": "01/27", "012027": "01/27", " 12 / 30 ": "12/30", "": ""}
        for raw, want in cases.items():
            self.assertEqual(B.normalize_expiry(raw), want, raw)
        for bad in ("13/27", "00/27", "1/2", "127", "ab/cd", "1/123"):
            self.assertIsNone(B.normalize_expiry(bad), bad)

    def test_expired(self):
        today = datetime.date.today()
        this_month = "%02d/%02d" % (today.month, today.year % 100)
        self.assertFalse(B.expired(this_month))
        self.assertFalse(B.expired(""))
        self.assertTrue(B.expired("01/20"))
        self.assertFalse(B.expired("12/99"))

    def test_emv_name(self):
        self.assertEqual(B.emv_name("TESTCARD/ANNA"), "Anna Testcard")
        self.assertEqual(B.emv_name("CARDHOLDER/VISA"), "")
        self.assertEqual(B.emv_name(" / "), "")


class ValidateTest(TempDirTest):
    def test_clean_card(self):
        c, err = B.validate({"number": "4111 1111 1111 1111", "expiry": "1/30",
                             "cvv": "123", "label": "  Work  ", "name": "TESTCARD"})
        self.assertEqual(err, "")
        self.assertEqual(c["number"], VISA)
        self.assertEqual(c["expiry"], "01/30")
        self.assertEqual(c["label"], "Work")
        self.assertEqual(c["brand"], "Visa")
        self.assertEqual(set(c), set(B.FIELDS))

    def test_errors(self):
        bad = [
            {"number": ""},
            {"number": "1234567"},
            {"number": "1" * 20},
            {"number": VISA, "expiry": "13/30"},
            {"number": VISA, "cvv": "12"},
            {"number": VISA, "cvv": "12345"},
            {"number": VISA, "cvv": "abc"},
        ]
        codes = ["card_number_missing", "card_number_length", "card_number_length",
                 "expiry_format", "cvv_format", "cvv_format", "cvv_format"]
        for card, code in zip(bad, codes):
            c, err = B.validate(card)
            self.assertIsNone(c, card)
            self.assertEqual(err, code, card)

    def test_luhn_typo_is_saved_but_flagged(self):
        c, err = B.validate({"number": "4111111111111112"})
        self.assertEqual(err, "")
        self.assertFalse(B.for_qml(c)["luhnOk"])

    def test_long_text_is_cut_and_none_is_empty(self):
        c, _ = B.validate({"number": VISA, "note": "x" * 500, "name": None})
        self.assertEqual(len(c["note"]), 200)
        self.assertEqual(c["name"], "")

    def test_brand_from_chip_is_kept(self):
        c, _ = B.validate({"number": VISA, "brand": "Visa Electron"})
        self.assertEqual(c["brand"], "Visa Electron")

    def test_for_qml(self):
        q = B.for_qml({"number": AMEX, "expiry": "01/20"})
        self.assertEqual(q["numberGrouped"], "3782 822463 10005")
        self.assertEqual(q["last4"], "0005")
        self.assertTrue(q["luhnOk"])
        self.assertTrue(q["expired"])


class BackendApiTest(TempDirTest):
    def setUp(self):
        TempDirTest.setUp(self)
        self.b = B.Backend(self.dir)

    def test_create_add_edit_move_delete(self):
        self.assertFalse(self.b.status()["exists"])
        self.assertEqual(self.b.create("2580")["error"], "")
        r1 = self.b.save_card({"number": VISA, "expiry": "12/30", "label": "One"})
        r2 = self.b.save_card({"number": MASTERCARD, "expiry": "06/31", "label": "Two"})
        self.assertEqual(r1["error"], "")
        self.assertEqual([c["label"] for c in self.b.cards()], ["One", "Two"])

        self.b.save_card({"id": r1["id"], "number": VISA, "label": "Renamed"})
        self.b.move_card(r2["id"], -1)
        self.assertEqual([c["label"] for c in self.b.cards()], ["Two", "Renamed"])

        self.b.delete_card(r2["id"])
        self.b.lock()
        self.assertEqual(self.b.cards(), [])
        self.assertEqual(self.b.unlock("2580")["error"], "")
        cards = self.b.cards()
        self.assertEqual([c["label"] for c in cards], ["Renamed"])
        self.assertEqual(cards[0]["id"], r1["id"])

    def test_wrong_pin_reports_tries_and_wait(self):
        self.b.create("2580")
        self.b.lock()
        for i in range(V.FREE_TRIES):
            r = self.b.unlock("0000")
            self.assertEqual(r["error"], "wrong_pin")
            self.assertEqual(r["failed"], i + 1)
        self.assertEqual(r["wait"], V.BASE_WAIT_S)
        r = self.b.unlock("2580")
        self.assertEqual(r["error"], "too_many_pins")
        self.assertGreater(r["wait"], 0)
        self.assertEqual(self.b.cards(), [])

    def test_change_pin_lockout_reports_too_many_pins(self):
        self.b.create("2580")
        for i in range(V.FREE_TRIES):
            r = self.b.change_pin("0000", "13579")
            self.assertEqual(r["error"], "wrong_current_pin")
        self.assertEqual(self.b.change_pin("2580", "13579")["error"],
                         "too_many_pins")

    def test_locked_wallet_refuses_changes(self):
        self.b.create("2580")
        self.b.lock()
        self.assertNotEqual(self.b.save_card({"number": VISA})["error"], "")
        self.assertNotEqual(self.b.delete_card("x")["error"], "")
        self.assertNotEqual(self.b.change_pin("2580", "13579")["error"], "")

    def test_failed_save_keeps_cards_in_memory_consistent(self):
        self.b.create("2580")
        with mock.patch.object(V.os, "fsync", side_effect=OSError("disk full")):
            r = self.b.save_card({"number": VISA})
        self.assertEqual(r["error"], "save_failed")
        self.assertEqual(r["detail"], "disk full")
        self.assertEqual(self.b.cards(), [])

    def test_errors_are_returned_not_raised(self):
        self.assertNotEqual(self.b.unlock("2580")["error"], "")   # no wallet yet
        self.b.create("2580")
        self.assertNotEqual(self.b.create("2580")["error"], "")
        self.assertEqual(self.b.change_pin("1111", "13579")["error"],
                         "wrong_current_pin")
        self.b.lock()
        self.assertEqual(self.b.unlock("٢٥٨٠")["error"], "wrong_pin")

    def test_vault_errors_are_codes(self):
        self.assertEqual(self.b.create("12a4")["error"], "pin_not_digits")
        self.assertEqual(self.b.create("12")["error"], "pin_too_short")
        self.assertEqual(self.b.create("1" * 40)["error"], "pin_too_long")
        self.assertEqual(self.b.create("2580")["error"], "")
        self.assertEqual(self.b.create("2580")["error"], "wallet_exists")
        self.assertEqual(self.b.status()["maxPin"], V.MAX_PIN)
        self.b.lock()
        self.assertEqual(self.b.save_card({"number": VISA})["error"], "wallet_locked")
        with open(self.b.vault.path, "w") as f:
            f.write("not json")
        self.assertEqual(self.b.unlock("2580")["error"], "wallet_damaged")

    def test_technical_vault_error_is_internal(self):
        r = self.b._vault_error(V.VaultError("cipher init failed"))
        self.assertEqual(r["error"], "internal")
        self.assertEqual(r["detail"], "cipher init failed")

    def test_reset_deletes_the_wallet(self):
        self.b.create("2580")
        self.b.reset()
        self.assertFalse(self.b.status()["exists"])
        self.assertFalse(self.b.status()["unlocked"])


class DemoIsolationTest(TempDirTest):
    def make_real_wallet(self):
        real = B.Backend(self.dir)
        real.create("2580")
        real.save_card({"number": VISA, "label": "Mine"})
        real.lock()
        with open(self.path("wallet.json"), "rb") as f:
            return real, f.read()

    def test_normal_backend_never_offers_the_demo_pin(self):
        real = B.Backend(self.dir)
        # Turning DEMO on after start must not leak the public PIN to the
        # real wallet's PIN screen.
        open(self.path("DEMO"), "w").close()
        with mock.patch.dict(os.environ, {"CARDWALLET_DEMO": "1"}):
            st = real.status()
        self.assertEqual(st["demoPin"], "")
        self.assertFalse(st["demo"])
        with self.assertRaises(V.VaultError):
            real.demo_setup()
        self.assertFalse(os.path.exists(self.path("wallet.json")))

    def test_demo_uses_its_own_file_and_leaves_the_real_wallet_alone(self):
        real, before = self.make_real_wallet()
        demo = B.Backend(self.dir, demo=True)
        self.assertEqual(demo.vault.path, self.path("demo", "wallet.json"))
        demo.demo_setup()
        st = demo.status()
        self.assertTrue(st["demo"])
        self.assertEqual(st["demoPin"], B.DEMO_PIN)
        self.assertEqual([c["number"] for c in demo.cards()],
                         [c["number"] for c in B.DEMO_CARDS])
        with open(self.path("wallet.json"), "rb") as f:
            self.assertEqual(f.read(), before)

        # The demo PIN does not open the real wallet.
        self.assertEqual(real.unlock(B.DEMO_PIN)["error"], "wrong_pin")
        self.assertEqual(real.unlock("2580")["error"], "")
        self.assertEqual([c["label"] for c in real.cards()], ["Mine"])

    def test_demo_setup_is_idempotent(self):
        demo = B.Backend(self.dir, demo=True)
        demo.demo_setup()
        demo.lock()
        demo.demo_setup()
        self.assertEqual(len(demo.cards()), len(B.DEMO_CARDS))

    def test_demo_cards_are_public_test_numbers(self):
        for card in B.DEMO_CARDS:
            self.assertIn(card["number"], (VISA_2, MASTERCARD))
            self.assertTrue(B.luhn_ok(card["number"]))

    def test_demo_mode_switches(self):
        with mock.patch.dict(os.environ, {"XDG_DATA_HOME": self.dir}):
            os.environ.pop("CARDWALLET_DEMO", None)
            self.assertFalse(B.demo_mode())
            os.makedirs(B.data_dir())
            open(os.path.join(B.data_dir(), "DEMO"), "w").close()
            self.assertTrue(B.demo_mode())
        with mock.patch.dict(os.environ, {"CARDWALLET_DEMO": "1"}):
            self.assertTrue(B.demo_mode())

    def test_demo_env_other_than_1_is_off(self):
        with mock.patch.dict(os.environ, {"XDG_DATA_HOME": self.dir}):
            for value in ("0", ""):
                with mock.patch.dict(os.environ, {"CARDWALLET_DEMO": value}):
                    self.assertFalse(B.demo_mode())

    def test_module_backend_is_not_demo_in_tests(self):
        self.assertFalse(B.backend.demo)
        self.assertTrue(B.backend.vault.path.startswith(os.environ["XDG_DATA_HOME"]))
