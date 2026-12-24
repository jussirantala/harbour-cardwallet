import QtQuick 2.0
import Sailfish.Silica 1.0

Page {
    id: page

    property string cardId
    property var card: app.cardById(cardId)
    property bool showCvv: false

    function copy(text, what) {
        Clipboard.text = text
        app.lastCopied = text
        Notices.show(qsTr("%1 copied").arg(what))
    }

    // Leave if the card disappears (deleted, or the wallet was locked).
    onCardChanged: if (!card && status === PageStatus.Active) pageStack.pop()

    SilicaFlickable {
        anchors.fill: parent
        contentHeight: column.height + Theme.paddingLarge

        PullDownMenu {
            MenuItem {
                text: qsTr("Delete")
                onClicked: {
                    var id = page.cardId
                    remorse.execute(qsTr("Deleting"), function() {
                        app.call("delete_card", [id], function(r) {
                            if (r.error) { Notices.show(app.errorText(r.error, r.detail)); return }
                            app.refreshCards()
                            pageStack.pop()
                        })
                    })
                }
            }
            MenuItem {
                text: qsTr("Edit")
                onClicked: pageStack.push(Qt.resolvedUrl("EditCardDialog.qml"),
                            { card: page.card, acceptDestination: page,
                              acceptDestinationAction: PageStackAction.Pop })
            }
        }

        RemorsePopup { id: remorse }

        Column {
            id: column
            width: parent.width

            PageHeader {
                title: page.card ? (page.card.label || page.card.brand || qsTr("Card")) : ""
                description: page.card && page.card.label ? page.card.brand : ""
            }

            CopyField {
                label: qsTr("Card number")
                value: page.card ? page.card.numberGrouped : ""
                mono: true
                big: true
                warning: page.card && !page.card.luhnOk ? qsTr("Check digit does not match: the number may have a typo") : ""
                onCopy: page.copy(page.card.number, qsTr("Card number"))
            }
            CopyField {
                label: qsTr("Expires")
                value: page.card ? page.card.expiry : ""
                mono: true
                warning: page.card && page.card.expired ? qsTr("Expired") : ""
                onCopy: page.copy(value, label)
            }
            CopyField {
                label: qsTr("Security code (CVV)")
                value: !page.card ? "" : !page.card.cvv ? "" : page.showCvv ? page.card.cvv : "•••"
                mono: true
                hint: page.card && page.card.cvv && !page.showCvv ? qsTr("Tap to show") : ""
                onTapped: page.showCvv = !page.showCvv
                onCopy: page.copy(page.card.cvv, qsTr("CVV"))
            }
            CopyField {
                label: qsTr("Name on card")
                value: page.card ? page.card.name : ""
                onCopy: page.copy(value, label)
            }
            CopyField {
                label: qsTr("Note")
                value: page.card ? page.card.note : ""
                onCopy: page.copy(value, label)
            }
            DetailItem {
                visible: page.card && page.card.added
                label: qsTr("Added")
                value: page.card ? page.card.added : ""
            }
        }
    }
}
