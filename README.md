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

## Sample wallet (demo mode)

To open the app on that sample wallet instead of your own, put an empty file
named `DEMO` in `~/.local/share/harbour-cardwallet/harbour-cardwallet/` (or
start the app with `CARDWALLET_DEMO=1`), then restart the app. Remove the
file and restart to get back to your own wallet.

- The sample wallet is a separate file,
  `~/.local/share/harbour-cardwallet/harbour-cardwallet/demo/wallet.json`.
  Your own `wallet.json` is not read, changed or unlocked in demo mode.
- Its PIN is 1234 and the app enters it itself, which is why the list is
  visible straight away. Demo mode is decided once when the app starts, and
  the public PIN is only ever offered to the sample file, never to your own
  wallet.
- Because its PIN is public, the card list says "Sample wallet: do not add
  real cards". Anything you add there is effectively unprotected.

## Security

The cards are stored in one file,
`~/.local/share/harbour-cardwallet/harbour-cardwallet/wallet.json`
(mode 0600, in a 0700 directory):

- encrypted with AES-256-GCM (the system OpenSSL, `libcrypto.so.3`, through
  ctypes), which also detects any change to the file: a damaged or tampered
  file is refused, it never decrypts to wrong data
- the key is derived from your PIN with scrypt (N = 2^18, r = 8, p = 1:
  about 0.7 s and 256 MB of memory per try on a phone) and a random 16-byte
  salt; changing the PIN picks a new salt
- every save uses a new random 12-byte nonce
- the file header (format version and scrypt parameters) is authenticated
  too, so it cannot be swapped for weaker parameters; parameters that would
  need absurd time or memory are refused before any work is done
- writes are atomic (temporary file, fsync, rename), so a crash leaves either
  the old or the new wallet
- the PIN has 4 to 32 digits; the key and the cards are only kept in memory
  while the app is open and unlocked

After 5 wrong PINs the app makes you wait 30 s, then 1 min, 2 min, ... up
to 1 hour between tries. A try is counted before the key is derived, so
closing the app in the middle of a try does not make it free, and the
"current PIN" field of Change PIN is counted the same way. The count is kept
in a plain file next to the wallet (`wallet.json.tries`).

### Limits

This only slows down guessing **through the app**. Anyone who copies the
wallet file (with root access, from a backup, or with malware running as
your user) can try PINs on a computer without any limit, and scrypt only
slows each try down:

| PIN | Time to try every PIN on one phone core |
|---|---|
| 4 digits | about 2 hours |
| 6 digits | about 8 days |
| 8 digits | about 2 years |

A fast computer with many cores does this much faster. Use a long PIN if
that matters to you. The same person can also delete the try counter or set
the clock forward to skip the wait.

Other limits:

- If you forget the PIN, the cards cannot be recovered; "Forgot PIN?" under
  the keypad deletes them so you can start over.
- While the wallet is open, the key and the card details are ordinary Python
  objects in the app's memory. Python cannot reliably wipe them; they are
  dropped when the app locks, but copies may stay in freed memory until it
  is reused. Something that can read the app's memory can read the cards.
- Copying a field puts it on the system clipboard, where other apps can
  read it until something else is copied.
- The app makes no backups and does not sync the file anywhere. If the
  phone or the file is lost, so are the cards.
- The app locks as soon as it leaves the foreground (also if the PIN check
  finishes after you switched away), and the cover never shows card data.

The number, expiry date and security code together are enough to pay at
most online shops. Treat this app like the card itself.

Wallets made by earlier versions open as before: the file format
(version 1) has not changed.

## How it works

The UI is QML/Silica (Qt 5.6, ES5 JavaScript) and the logic is Python via
PyOtherSide (`python/backend.py` for the UI, `python/vault.py` for the
encryption). Card reading uses Sailfish's NFC daemon (`nfcd`) over the
system D-Bus (`org.sailfishos.nfc.IsoDep.Transmit`) and only runs while the
add/edit form is open. The sandbox only needs the `NFC` permission; the app
has no network access.

## Building

The package is `noarch` (QML and Python only). With the Sailfish SDK:

    mb2 -t SailfishOS-4.6.0.13-aarch64 build

or push a `v*` tag: GitHub Actions runs the tests, builds the RPM with the
Sailfish OS SDK and creates a GitHub release with the RPM attached.

## Tests

The unit tests use only the Python standard library and OpenSSL's
libcrypto; they run on any Linux machine with Python 3 (no phone and no
PyOtherSide needed, it is stubbed):

    python3 -m unittest discover -s python

They cover encryption round trips, wrong PINs, tamper detection, the
wrong-PIN wait, file permissions, compatibility with wallets from 0.1.2,
the separation of the sample wallet, and card number checks (Luhn, brand,
expiry). They use temporary directories, never your real wallet. GitHub
Actions runs them on every push and pull request.

To run them before every commit: `git config core.hooksPath .githooks`
(this also enables the `commit-msg` hook, which checks the commit message format;
see Contributing).

## Contributing

Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/):
`<type>(<optional scope>): <summary>`, with type one of `feat`, `fix`, `docs`,
`test`, `refactor`, `perf`, `build`, `ci`, `chore`, `revert` (see AGENTS.md).

Enable the local hooks once per clone with `git config core.hooksPath .githooks`:
`pre-commit` runs the unit tests and `commit-msg` rejects messages that are not
Conventional Commits.

CI checks pushes and pull requests:

- `lint`: actionlint over the workflows and a Python byte-compile check.
- `test`: the unit tests.
- `commit-lint`: commitlint (config-conventional) over the new commits
  (pushes to main and pull requests).
- `pr-title`: the pull request title is a Conventional Commit (it becomes the
  squash-merge message).

## License

PolyForm Noncommercial 1.0.0: you may use, change and share this for any
noncommercial purpose - your own phone, research, teaching, a club or a charity.
You may not sell it, put it to commercial use, or sublicense it. Code taken
from elsewhere keeps its own license.

<https://polyformproject.org/licenses/noncommercial/1.0.0>
