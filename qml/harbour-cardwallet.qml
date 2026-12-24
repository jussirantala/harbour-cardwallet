import QtQuick 2.0
import Sailfish.Silica 1.0
import io.thp.pyotherside 1.4
import "pages"

ApplicationWindow {
    id: app

    property bool ready: false
    property bool walletExists: false
    property bool unlocked: false
    // The sample wallet (DEMO mode), never the user's own
    property bool demo: false
    property var cards: []
    property int minPin: 4
    property int maxPin: 32
    // "", "off", "waiting", "reading", "error"
    property string nfcState: ""
    property string lastCopied: ""

    signal cardRead(var card)
    signal cardFailed(string code)

    initialPage: Component { StartPage { } }
    cover: Qt.resolvedUrl("cover/CoverPage.qml")
    allowedOrientations: defaultAllowedOrientations

    // The backend returns error codes, never English text (see python/backend.py).
    // `detail` is technical log text and is only used for "internal".
    function errorText(code, detail) {
        switch (code) {
        case "card_number_missing": return qsTr("Enter the card number.")
        case "card_number_length": return qsTr("A card number has 8 to 19 digits.")
        case "expiry_format": return qsTr("Write the expiry date as MM/YY.")
        case "cvv_format": return qsTr("The security code (CVV) has 3 or 4 digits.")
        case "pin_not_digits": return qsTr("The PIN can only contain digits.")
        case "pin_too_short": return qsTr("The PIN must have at least %1 digits.").arg(minPin)
        case "pin_too_long": return qsTr("The PIN can have at most %1 digits.").arg(maxPin)
        case "wallet_exists": return qsTr("A wallet already exists.")
        case "wallet_damaged": return qsTr("The wallet file is damaged.")
        case "wallet_version": return qsTr("The wallet file was made by a newer version of the app.")
        case "wallet_locked": return qsTr("The wallet is locked.")
        case "wrong_pin": return qsTr("Wrong PIN.")
        case "too_many_pins": return qsTr("Too many wrong PINs.")
        case "wrong_current_pin": return qsTr("The current PIN is wrong.")
        case "save_failed": return qsTr("Could not save the wallet.")
        case "card_not_bank_card": return qsTr("That is not a bank card.")
        case "card_no_number": return qsTr("The card did not give its number.")
        case "card_communication": return qsTr("Could not talk to the card. Keep it still against the back of the phone.")
        case "card_no_payment_app": return qsTr("No payment application found. Is this a bank card?")
        case "card_refused": return qsTr("The card refused to be read.")
        default: return qsTr("Internal error, see the log")
        }
    }

    function call(name, args, cb) {
        py.call("backend.backend." + name, args || [], function(r) { if (cb) cb(r) })
    }

    function refreshCards(cb) {
        call("cards", [], function(c) {
            cards = c
            if (cb) cb()
        })
    }

    function cardById(id) {
        for (var i = 0; i < cards.length; i++)
            if (cards[i].id === id) return cards[i]
        return null
    }

    // Replace the whole page stack with one page, even if a page
    // transition is running at that moment.
    function resetTo(url, props) {
        if (pageStack.busy) pageStack.completeAnimation()
        pageStack.clear()
        pageStack.push(Qt.resolvedUrl(url), props || {}, PageStackAction.Immediate)
    }

    function showPin() {
        resetTo("pages/PinPage.qml", { mode: walletExists ? "unlock" : "create" })
        pinCheck.restart()
    }

    function opened() {
        walletExists = true
        // The PIN check can finish after the app went to the background:
        // lock again instead of leaving the wallet open behind the cover.
        if (!applicationActive) {
            call("lock")
            showPin()
            return
        }
        unlocked = true
        refreshCards(function() {
            if (unlocked) resetTo("pages/CardsPage.qml")
        })
    }

    // Make sure the PIN page really is on screen after locking.
    Timer {
        id: pinCheck
        interval: 300
        onTriggered: {
            var p = pageStack.currentPage
            if (!app.unlocked && app.ready && !(p && p.objectName === "pinPage"))
                app.showPin()
        }
    }

    // Lock as soon as the app leaves the foreground: the key and the card
    // data are dropped from memory and the PIN is needed again.
    // clearClipboard: only for a deliberate lock; leaving the app must keep
    // a copied value pasteable into another app.
    function lockNow(clearClipboard) {
        if (!unlocked) return
        unlocked = false
        cards = []
        if (clearClipboard && lastCopied !== "" && Clipboard.text === lastCopied) Clipboard.text = ""
        lastCopied = ""
        nfcState = ""
        call("lock")
        showPin()
    }

    onApplicationActiveChanged: if (!applicationActive) lockNow()

    Python {
        id: py

        Component.onCompleted: {
            addImportPath(Qt.resolvedUrl("../python"))
            setHandler("nfc", function(s) { app.nfcState = s })
            setHandler("cardread", function(c) { app.cardRead(c) })
            setHandler("cardfailed", function(c) { app.cardFailed(c) })
            importModule("backend", function() {
                app.call("status", [], function(s) {
                    app.walletExists = s.exists
                    app.minPin = s.minPin
                    app.maxPin = s.maxPin
                    app.demo = s.demo
                    app.ready = true
                    if (s.demoPin) {
                        // The sample wallet: its PIN is printed in the README, so
                        // the app opens it itself. That shows the card list
                        // without typing, useful for a first look.
                        app.call("unlock", [s.demoPin], function(r) {
                            if (r.error) app.showPin()
                            else app.opened()
                        })
                    } else {
                        app.showPin()
                    }
                })
            })
        }

        onError: {
            console.log("python error: " + traceback)
            Notices.show(qsTr("Internal error, see the log"))
        }
    }
}
