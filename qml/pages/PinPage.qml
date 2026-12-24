import QtQuick 2.0
import Sailfish.Silica 1.0

Page {
    id: page
    objectName: "pinPage"

    // "unlock", "create" (choose a PIN), "confirm" (type it again)
    property string mode: "unlock"
    property string firstPin: ""
    property string pin: ""
    property string error: ""
    property bool busy: false
    property int wait: 0

    backNavigation: false

    function title() {
        if (mode === "create") return qsTr("Choose a PIN")
        if (mode === "confirm") return qsTr("Type the PIN again")
        return qsTr("Card Wallet")
    }

    function press(d) {
        if (busy || wait > 0 || pin.length >= app.maxPin) return
        error = ""
        pin += d
    }

    function submit() {
        if (busy || wait > 0) return
        if (pin.length < app.minPin) {
            error = qsTr("At least %1 digits").arg(app.minPin)
            return
        }
        if (mode === "create") {
            firstPin = pin
            pin = ""
            mode = "confirm"
        } else if (mode === "confirm") {
            if (pin !== firstPin) {
                error = qsTr("The PINs did not match. Try again.")
                firstPin = ""
                pin = ""
                mode = "create"
                return
            }
            busy = true
            app.call("create", [pin], function(r) {
                busy = false
                pin = ""
                firstPin = ""
                if (r.error) { error = app.errorText(r.error, r.detail); mode = "create" }
                else app.opened()
            })
        } else {
            busy = true
            app.call("unlock", [pin], function(r) {
                busy = false
                pin = ""
                if (!r.error) { app.opened(); return }
                error = app.errorText(r.error, r.detail)
                if (r.wait) wait = r.wait
            })
        }
    }

    Component.onCompleted: {
        if (mode === "unlock")
            app.call("status", [], function(s) { wait = s.wait })
    }

    Timer {
        running: page.wait > 0
        interval: 1000
        repeat: true
        onTriggered: page.wait = Math.max(0, page.wait - 1)
    }

    function forgotPin() {
        pageStack.push(resetDialog, { acceptDestination: page, acceptDestinationAction: PageStackAction.Pop })
    }

    SilicaFlickable {
        anchors.fill: parent
        contentHeight: column.height


        Column {
            id: column
            width: parent.width
            spacing: Theme.paddingLarge

            PageHeader { title: page.title() }

            Label {
                x: Theme.horizontalPageMargin
                width: parent.width - 2 * Theme.horizontalPageMargin
                visible: page.mode === "create"
                wrapMode: Text.Wrap
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.secondaryHighlightColor
                text: qsTr("The cards are encrypted with this PIN. Use at least %1 digits; 6 or more is much safer. "
                           + "If you forget the PIN, the saved cards cannot be recovered.").arg(app.minPin)
            }

            Item {
                width: parent.width
                height: Theme.itemSizeMedium

                Label {
                    anchors.centerIn: parent
                    font.pixelSize: Theme.fontSizeHuge
                    color: Theme.highlightColor
                    text: Array(page.pin.length + 1).join("●")
                }
                Label {
                    anchors.centerIn: parent
                    visible: page.pin === "" && !page.busy
                    color: Theme.secondaryHighlightColor
                    text: page.mode === "unlock" ? qsTr("Enter your PIN")
                        : page.mode === "confirm" ? qsTr("Type the same PIN again")
                        : qsTr("Type a new PIN")
                }
                BusyIndicator {
                    anchors.centerIn: parent
                    running: page.busy
                    size: BusyIndicatorSize.Medium
                }
            }

            Label {
                x: Theme.horizontalPageMargin
                width: parent.width - 2 * Theme.horizontalPageMargin
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.Wrap
                color: page.wait > 0 || page.error ? Theme.errorColor : Theme.secondaryColor
                text: page.wait > 0 ? qsTr("Too many wrong PINs. Try again in %1 s.").arg(page.wait)
                                    : page.error ? page.error : " "
            }

            Keypad {
                id: keypad
                vanityDialNumbersVisible: false
                symbolsVisible: false
                enabled: !page.busy && page.wait === 0
                opacity: enabled ? 1 : Theme.opacityLow
                onClicked: page.press(number)
            }

            Item {
                width: parent.width
                height: Theme.itemSizeLarge

                IconButton {
                    anchors { left: parent.left; leftMargin: Theme.horizontalPageMargin * 2; verticalCenter: parent.verticalCenter }
                    icon.source: "image://theme/icon-m-backspace"
                    enabled: page.pin.length > 0 && !page.busy
                    onClicked: page.pin = page.pin.slice(0, -1)
                    onPressAndHold: page.pin = ""
                }

                Button {
                    anchors { right: parent.right; rightMargin: Theme.horizontalPageMargin; verticalCenter: parent.verticalCenter }
                    text: page.mode === "unlock" ? qsTr("Open") : page.mode === "create" ? qsTr("Next") : qsTr("Create")
                    enabled: page.pin.length >= app.minPin && !page.busy && page.wait === 0
                    onClicked: page.submit()
                }
            }

            Button {
                anchors.horizontalCenter: parent.horizontalCenter
                visible: page.mode === "unlock"
                preferredWidth: Theme.buttonWidthLarge
                color: Theme.secondaryColor
                backgroundColor: "transparent"
                text: qsTr("Forgot PIN?")
                onClicked: page.forgotPin()
            }
        }
    }

    Component {
        id: resetDialog
        Dialog {
            onAccepted: app.call("reset", [], function() {
                app.walletExists = false
                Notices.show(qsTr("Wallet deleted"))
                page.wait = 0
                page.pin = ""
                page.firstPin = ""
                page.error = ""
                page.mode = "create"
            })
            Column {
                width: parent.width
                DialogHeader { acceptText: qsTr("Delete") }
                Label {
                    x: Theme.horizontalPageMargin
                    width: parent.width - 2 * Theme.horizontalPageMargin
                    wrapMode: Text.Wrap
                    color: Theme.highlightColor
                    text: qsTr("Delete all saved cards and choose a new PIN? The cards cannot be recovered without the old PIN.")
                }
            }
        }
    }
}
