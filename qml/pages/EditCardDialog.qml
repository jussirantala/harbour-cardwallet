import QtQuick 2.0
import Sailfish.Silica 1.0

// Add a card (card == null) or edit one. Every field can be typed by hand;
// holding a card against the phone fills in the number and expiry date.
Dialog {
    id: dialog

    property var card: null
    property string problem: ""
    property string readStatus: ""
    // Brand from the card chip (e.g. "Visa Electron"); only used while the
    // number still matches. Otherwise the backend guesses it from the number.
    property string brand: card ? card.brand : ""
    property string brandNumber: card ? card.number : ""
    // Digits of the number field; set in its onTextChanged.
    property string digits: card ? card.number : ""
    readonly property string shownBrand: digits === brandNumber ? brand : ""

    // Hints for the keyboard: digits only where possible, and never let the
    // keyboard learn or suggest what is typed here.
    readonly property int privateHints: Qt.ImhNoPredictiveText | Qt.ImhSensitiveData | Qt.ImhNoAutoUppercase

    function values() {
        return {
            id: card ? card.id : "",
            label: labelField.text,
            number: numberField.text,
            expiry: expiryField.text,
            name: nameField.text,
            cvv: cvvField.text,
            note: noteField.text,
            brand: shownBrand
        }
    }

    function recheck() {
        app.call("check", [values()], function(r) { dialog.problem = r.error })
    }

    function duplicateOf(number) {
        var n = number.replace(/\D/g, "")
        for (var i = 0; i < app.cards.length; i++) {
            var c = app.cards[i]
            if (c.number === n && (!card || c.id !== card.id)) return c
        }
        return null
    }

    canAccept: digits.length > 0 && problem === ""

    onAccepted: {
        app.call("save_card", [values()], function(r) {
            if (r.error) Notices.show(r.error)
            else Notices.show(dialog.card ? qsTr("Card saved") : qsTr("Card added"))
            app.refreshCards()
        })
    }

    // Look for a card only while this form is on screen.
    onStatusChanged: {
        if (status === PageStatus.Active) app.call("scan", [true])
        else if (status === PageStatus.Deactivating) app.call("scan", [false])
    }
    Component.onDestruction: app.call("scan", [false])

    Connections {
        target: app
        onCardRead: {
            dialog.brand = card.brand
            dialog.brandNumber = card.number
            numberField.text = card.number
            if (card.expiry) expiryField.text = card.expiry
            if (card.name && nameField.text === "") nameField.text = card.name
            if (labelField.text === "" && card.application) labelField.placeholderText = card.application
            dialog.readStatus = qsTr("Read from the card. Type the security code (CVV) from the back of the card.")
            cvvField.forceActiveFocus()
        }
        onCardFailed: dialog.readStatus = message
    }

    SilicaFlickable {
        anchors.fill: parent
        contentHeight: column.height + Theme.paddingLarge

        Column {
            id: column
            width: parent.width

            DialogHeader {
                acceptText: qsTr("Save")
                title: dialog.card ? qsTr("Edit card") : qsTr("Add card")
            }

            // ------------------------------------------------ NFC
            Row {
                x: Theme.horizontalPageMargin
                width: parent.width - 2 * Theme.horizontalPageMargin
                spacing: Theme.paddingMedium
                height: Math.max(nfcIcon.height, nfcText.height) + Theme.paddingMedium

                Item {
                    width: nfcIcon.width; height: nfcIcon.height
                    Icon {
                        id: nfcIcon
                        source: "image://theme/icon-m-nfc"
                        visible: app.nfcState !== "reading"
                        color: Theme.highlightColor
                    }
                    BusyIndicator {
                        anchors.centerIn: parent
                        size: BusyIndicatorSize.Small
                        running: app.nfcState === "reading"
                    }
                }
                Label {
                    id: nfcText
                    width: parent.width - nfcIcon.width - parent.spacing
                    anchors.verticalCenter: parent.verticalCenter
                    wrapMode: Text.Wrap
                    font.pixelSize: Theme.fontSizeSmall
                    color: Theme.secondaryHighlightColor
                    text: dialog.readStatus !== "" && app.nfcState !== "reading" ? dialog.readStatus
                        : app.nfcState === "reading" ? qsTr("Reading the card… keep it still.")
                        : app.nfcState === "off" ? qsTr("NFC is off. Turn it on to fill in the card by tapping it, or type the details below.")
                        : app.nfcState === "error" ? qsTr("NFC is not available. Type the details below.")
                        : qsTr("Hold the card against the back of the phone to fill in the number and expiry date, or type them below.")
                }
            }
            Button {
                anchors.horizontalCenter: parent.horizontalCenter
                visible: app.nfcState === "off"
                text: qsTr("Turn on NFC")
                onClicked: app.call("enable_nfc", [], function(err) {
                    if (err) Notices.show(qsTr("Turn on NFC in Settings > NFC."))
                })
            }

            // ------------------------------------------------ fields
            TextField {
                id: numberField
                width: parent.width
                label: qsTr("Card number")
                description: dialog.shownBrand
                placeholderText: qsTr("Card number")
                text: dialog.card ? dialog.card.number : ""
                inputMethodHints: Qt.ImhDigitsOnly | dialog.privateHints
                font.family: text !== "" ? "monospace" : Theme.fontFamily
                onTextChanged: {
                    dialog.digits = text.replace(/\D/g, "")
                    dialog.recheck()
                }
                EnterKey.iconSource: "image://theme/icon-m-enter-next"
                EnterKey.onClicked: expiryField.focus = true
            }
            Label {
                x: Theme.horizontalPageMargin
                width: parent.width - 2 * Theme.horizontalPageMargin
                property var dup: dialog.duplicateOf(dialog.digits)
                visible: dup !== null
                wrapMode: Text.Wrap
                font.pixelSize: Theme.fontSizeExtraSmall
                color: Theme.secondaryHighlightColor
                text: dup ? qsTr("This card is already saved as \"%1\".").arg(dup.label || dup.brand || dup.last4) : ""
            }
            TextField {
                id: expiryField
                width: parent.width
                label: qsTr("Expires (MM/YY)")
                placeholderText: qsTr("Expires (MM/YY)")
                text: dialog.card ? dialog.card.expiry : ""
                inputMethodHints: Qt.ImhPreferNumbers | dialog.privateHints
                font.family: text !== "" ? "monospace" : Theme.fontFamily
                onTextChanged: dialog.recheck()
                EnterKey.iconSource: "image://theme/icon-m-enter-next"
                EnterKey.onClicked: cvvField.focus = true
            }
            TextField {
                id: cvvField
                width: parent.width
                label: qsTr("Security code (CVV)")
                placeholderText: qsTr("Security code (CVV)")
                text: dialog.card ? dialog.card.cvv : ""
                inputMethodHints: Qt.ImhDigitsOnly | dialog.privateHints
                font.family: text !== "" ? "monospace" : Theme.fontFamily
                onTextChanged: dialog.recheck()
                EnterKey.iconSource: "image://theme/icon-m-enter-next"
                EnterKey.onClicked: nameField.focus = true
            }
            TextField {
                id: nameField
                width: parent.width
                label: qsTr("Name on card")
                placeholderText: qsTr("Name on card")
                text: dialog.card ? dialog.card.name : ""
                inputMethodHints: Qt.ImhNoPredictiveText | Qt.ImhSensitiveData
                EnterKey.iconSource: "image://theme/icon-m-enter-next"
                EnterKey.onClicked: labelField.focus = true
            }
            TextField {
                id: labelField
                width: parent.width
                label: qsTr("Label, e.g. \"Work Visa\"")
                placeholderText: qsTr("Label, e.g. \"Work Visa\"")
                text: dialog.card ? dialog.card.label : ""
                inputMethodHints: Qt.ImhNoPredictiveText | Qt.ImhSensitiveData
                EnterKey.iconSource: "image://theme/icon-m-enter-next"
                EnterKey.onClicked: noteField.focus = true
            }
            TextArea {
                id: noteField
                width: parent.width
                label: qsTr("Note")
                placeholderText: qsTr("Note")
                text: dialog.card ? dialog.card.note : ""
                inputMethodHints: Qt.ImhNoPredictiveText | Qt.ImhSensitiveData
            }

            Label {
                x: Theme.horizontalPageMargin
                width: parent.width - 2 * Theme.horizontalPageMargin
                visible: dialog.problem !== "" && numberField.text !== ""
                wrapMode: Text.Wrap
                color: Theme.errorColor
                text: dialog.problem
            }
        }
        VerticalScrollDecorator {}
    }
}
