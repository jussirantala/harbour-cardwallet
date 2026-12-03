# Card Wallet for Sailfish OS

Keep the details of your payment cards on your Sailfish OS phone, encrypted
behind a PIN:

- card number, expiry date, security code (CVV), name on the card, a label
  and a note
- add a card by holding it against the back of the phone (NFC fills in the
  number and expiry date, and the name if the card has it) or type
  everything by hand; NFC is optional
- copy any field with one tap; the CVV stays hidden until you tap it
- the app locks as soon as it leaves the foreground, and the cover never
  shows card data

The security code is never stored on the card's chip, so it always has to
be typed in. Most newer cards do not give the cardholder's name over NFC
either.

The card list, and the keypad it opens behind:

![Card Wallet with two sample cards](screenshots/sample-wallet.jpg)
![Typing the PIN](screenshots/pin-page.jpg)

Both cards in the first picture are samples: 4000 0000 0000 0002 and 5500
0000 0000 0004 are published test numbers, and the name on them is TESTCARD.
To open the app on that sample wallet instead of your own, put an empty file
named `DEMO` in `~/.local/share/harbour-cardwallet/harbour-cardwallet/`.
The sample wallet is a separate file under `demo/`, so your own `wallet.json`
is never touched; its PIN is 1234 and the app types it in itself, which is
why the list is visible straight away.

## Security

The cards are stored in one file,
`~/.local/share/harbour-cardwallet/harbour-cardwallet/wallet.json`:

- encrypted with AES-256-GCM (the system OpenSSL, `libcrypto.so.3`)
- the key is derived from your PIN with scrypt (N = 2^18, r = 8, p = 1:
  about 0.7 s and 256 MB of memory per try on a phone)
- the PIN has at least 4 digits; the key is only kept in memory while the
  app is open and unlocked

After 5 wrong PINs the app makes you wait 30 s, then 1 min, 2 min, ... up
to 1 hour between tries. This only slows down guessing **through the app**.
Anyone who copies the wallet file (with root access, from a backup, or with
malware running as your user) can try PINs on a computer without any limit,
and scrypt only slows each try down:

| PIN | Time to try every PIN on one phone core |
|---|---|
| 4 digits | about 2 hours |
| 6 digits | about 8 days |
| 8 digits | about 2 years |

A fast computer with many cores does this much faster. Use a long PIN if
that matters to you. If you forget the PIN, the cards cannot be recovered;
"Forgot PIN?" under the keypad deletes them so you can start over.

The file is not included in any cloud sync by the app. Copying a field puts
it on the system clipboard, where other apps can read it until something
else is copied.

The number, expiry date and security code together are enough to pay at
most online shops. Treat this app like the card itself.

## How it works

The UI is QML/Silica and the logic is Python via PyOtherSide. Card reading
uses Sailfish's NFC daemon (`nfcd`) over the system D-Bus
(`org.sailfishos.nfc.IsoDep.Transmit`) and only runs while the add/edit form
is open. The sandbox only needs the `NFC` permission; the app has no
network access.

## Building

    rpmbuild -bb rpm/harbour-cardwallet.spec

or push a `v*` tag: GitHub Actions builds the RPM with the Sailfish OS SDK
and attaches it to the release.

## License

PolyForm Noncommercial 1.0.0: you may use, change and share this for any
noncommercial purpose - your own phone, research, teaching, a club or a charity.
You may not sell it, put it to commercial use, or sublicense it. Code taken
from elsewhere keeps its own license.

<https://polyformproject.org/licenses/noncommercial/1.0.0>
