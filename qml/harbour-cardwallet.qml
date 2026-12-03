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
    // "", "off", "waiting", "reading", "error"
    property string nfcState: ""

    signal cardRead(var card)
    signal cardFailed(string message)

    initialPage: Component { StartPage { } }
    cover: Qt.resolvedUrl("cover/CoverPage.qml")
    allowedOrientations: defaultAllowedOrientations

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
    function lockNow() {
        if (!unlocked) return
        unlocked = false
        cards = []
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
            setHandler("cardfailed", function(m) { app.cardFailed(m) })
            importModule("backend", function() {
                app.call("status", [], function(s) {
                    app.walletExists = s.exists
                    app.minPin = s.minPin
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
