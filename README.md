# Card Wallet for Sailfish OS

Payment card details on a Sailfish OS phone, encrypted behind a PIN.

![Card Wallet with two sample cards](screenshots/sample-wallet.jpg)
![Typing the PIN](screenshots/pin-page.jpg)

The cards shown are samples: 4000 0000 0000 0002 and 5500 0000 0000 0004 are
published test numbers, with the name TESTCARD.

## Features

| Feature | Details |
|---|---|
| Fields | Number, expiry date, security code (CVV), name on the card, label, note |
| Adding a card | Hold the card to the back of the phone (NFC, optional) or type it in |
| Copying | One tap per field; the CVV stays hidden until tapped |
| Locking | Locks when the app leaves the foreground; the cover never shows card data |

The security code is not on the card's chip, so it must always be typed. Most
newer cards do not give the cardholder's name over NFC either.

## Install

Download the RPM from the GitHub Releases page. To build it (`noarch`, QML and
Python only) with the Sailfish SDK:

    mb2 -t SailfishOS-4.6.0.13-aarch64 build

Pushing a `v*` tag makes GitHub Actions run the tests, build the RPM and create
a GitHub release with the RPM attached.

## Demo mode

Shows a sample wallet instead of your own. Put an empty file named `DEMO` in
`~/.local/share/harbour-cardwallet/harbour-cardwallet/` and restart the app, or
start it with `CARDWALLET_DEMO=1`. Remove the file and restart to go
back to your wallet.

| Item | Value |
|---|---|
| Sample file | `~/.local/share/harbour-cardwallet/harbour-cardwallet/demo/wallet.json` |
| PIN | 1234, entered by the app itself |
| Your wallet | `wallet.json` is not read, changed or unlocked |

Demo mode is decided once at start, and the public PIN is only offered to the
sample file. The card list shows "Sample wallet: do not add real cards", because
anything added there is effectively unprotected.

## Security

Cards are stored in
`~/.local/share/harbour-cardwallet/harbour-cardwallet/wallet.json`
(mode 0600, in a 0700 directory).

| Aspect | Implementation |
|---|---|
| Encryption | AES-256-GCM via system OpenSSL (`libcrypto.so.3`) and ctypes; a damaged or tampered file is refused, never decrypted to wrong data |
| Key | scrypt from the PIN (N = 2^18, r = 8, p = 1: about 0.7 s and 256 MB per try on a phone), random 16-byte salt, new salt when the PIN changes |
| Nonce | New random 12-byte nonce on every save |
| Header | Format version and scrypt parameters are authenticated; parameters needing absurd time or memory are refused before any work |
| Writes | Atomic (temporary file, fsync, rename) |
| PIN | 4 to 32 digits |
| Memory | Key and cards are kept only while the app is open and unlocked |

Wallets from earlier versions open as before: file format version 1 has not
changed.

### Wrong PIN delay

After 5 wrong PINs the app makes you wait 30 s, then 1 min, 2 min, ... up to
1 hour between tries. A try is counted before the key is derived, so closing the
app mid-try is not free; the "current PIN" field of Change PIN counts the same
way. The count is a plain file next to the wallet (`wallet.json.tries`).

### Limits

The delay only slows guessing **through the app**. Anyone who copies the wallet
file (root access, a backup, malware running as your user) can try PINs on a
computer without limit; scrypt only slows each try:

| PIN | Time to try every PIN on one phone core |
|---|---|
| 4 digits | about 2 hours |
| 6 digits | about 8 days |
| 8 digits | about 2 years |

A fast multi-core computer is much quicker, so use a long PIN if that matters.
The same person can also delete the try counter or set the clock forward to
skip the wait.

- A forgotten PIN cannot be recovered; "Forgot PIN?" under the keypad deletes
  the cards so you can start over.
- While open, the key and cards are ordinary Python objects. Python cannot
  reliably wipe them: they are dropped on lock, but copies may stay in freed
  memory. Anything that can read the app's memory can read the cards.
- Copying a field puts it on the system clipboard, readable by other apps until
  something else is copied. The Lock menu item clears it if it still holds the
  last copied value; leaving the app does not, so you can paste into another app.
- No backups and no sync: if the phone or file is lost, so are the cards.
- The app also locks if the PIN check finishes after you switched away.

Number, expiry date and security code together are enough to pay at most online
shops. Treat this app like the card itself.

## How it works

| Part | Technology |
|---|---|
| UI | QML/Silica (Qt 5.6, ES5 JavaScript) |
| Logic | Python via PyOtherSide: `python/backend.py` (UI), `python/vault.py` (encryption) |
| NFC | `nfcd` over the system D-Bus (`org.sailfishos.nfc.IsoDep.Transmit`), only while the add/edit form is open |
| Permissions | `NFC` only; no network access |

## Development

The unit tests need only the Python standard library and OpenSSL's libcrypto,
and run on any Linux machine with Python 3 (PyOtherSide is stubbed):

    python3 -m unittest discover -s python

They cover encryption round trips, wrong PINs, tamper detection, the wrong-PIN
wait, file permissions, compatibility with 0.1.2 wallets, sample wallet
separation, and card number checks (Luhn, brand, expiry), using temporary
directories only.

## Contributing

Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/):
`<type>(<optional scope>): <summary>`, with type one of `feat`, `fix`, `docs`,
`test`, `refactor`, `perf`, `build`, `ci`, `chore`, `revert` (see AGENTS.md).

Enable the local hooks once per clone:

    git config core.hooksPath .githooks

| Hook | Action |
|---|---|
| `pre-commit` | Runs the unit tests |
| `commit-msg` | Rejects messages that are not Conventional Commits |

CI checks pushes and pull requests:

| Check | Purpose |
|---|---|
| `lint` | actionlint over the workflows, Python byte-compile check |
| `test` | Unit tests |
| `commit-lint` | commitlint (config-conventional) over new commits (pushes to main, pull requests) |
| `pr-title` | PR title is a Conventional Commit (it becomes the squash-merge message) |

## License

PolyForm Noncommercial 1.0.0: use, change and share for any noncommercial
purpose (your own phone, research, teaching, a club or a charity). You may not
sell it, use it commercially, or sublicense it. Code taken from elsewhere keeps
its own license.

<https://polyformproject.org/licenses/noncommercial/1.0.0>
