import QtQuick 2.0
import Sailfish.Silica 1.0

Page {
    id: page
    backNavigation: false

    SilicaListView {
        id: list
        anchors.fill: parent
        model: app.cards

        header: PageHeader {
            title: qsTr("Card Wallet")
            description: app.demo ? qsTr("Sample wallet: do not add real cards") : ""
        }

        PullDownMenu {
            MenuItem {
                text: qsTr("Lock")
                onClicked: app.lockNow(true)
            }
            MenuItem {
                text: qsTr("Change PIN")
                onClicked: pageStack.push(Qt.resolvedUrl("ChangePinPage.qml"))
            }
            MenuItem {
                text: qsTr("Add card")
                onClicked: pageStack.push(Qt.resolvedUrl("EditCardDialog.qml"),
                            { acceptDestination: page, acceptDestinationAction: PageStackAction.Pop })
            }
        }

        ViewPlaceholder {
            enabled: list.count === 0
            text: qsTr("No cards")
            hintText: qsTr("Pull down to add a card")
        }

        delegate: ListItem {
            id: item
            contentHeight: Theme.itemSizeMedium
            menu: ContextMenu {
                MenuItem {
                    text: qsTr("Move up")
                    visible: index > 0
                    onClicked: app.call("move_card", [modelData.id, -1], function() { app.refreshCards() })
                }
                MenuItem {
                    text: qsTr("Move down")
                    visible: index < list.count - 1
                    onClicked: app.call("move_card", [modelData.id, 1], function() { app.refreshCards() })
                }
                MenuItem {
                    text: qsTr("Delete")
                    onClicked: {
                        var id = modelData.id
                        item.remorseAction(qsTr("Deleting"), function() {
                            app.call("delete_card", [id], function(r) {
                                if (r.error) Notices.show(app.errorText(r.error, r.detail))
                                app.refreshCards()
                            })
                        })
                    }
                }
            }

            onClicked: pageStack.push(Qt.resolvedUrl("CardPage.qml"), { cardId: modelData.id })

            // Small card drawing in the brand's colour.
            Rectangle {
                id: icon
                x: Theme.horizontalPageMargin
                anchors.verticalCenter: parent.verticalCenter
                width: Theme.iconSizeMedium * 1.4
                height: width * 0.63
                radius: Theme.paddingSmall
                opacity: modelData.expired ? Theme.opacityLow : 1
                color: {
                    var b = (modelData.brand || "").toLowerCase()
                    if (b.indexOf("visa") >= 0) return "#1a1f71"
                    if (b.indexOf("master") >= 0 || b.indexOf("maestro") >= 0) return "#eb5f07"
                    if (b.indexOf("american") >= 0) return "#2e77bb"
                    return "#555a64"
                }
                Rectangle {                     // chip
                    x: parent.width * 0.12; y: parent.height * 0.3
                    width: parent.width * 0.2; height: parent.height * 0.25
                    radius: 2
                    color: "#e6d7a8"
                }
                Text {
                    anchors { right: parent.right; bottom: parent.bottom; margins: parent.height * 0.1 }
                    font.pixelSize: parent.height * 0.26
                    font.family: "monospace"
                    color: "white"
                    text: modelData.last4
                }
            }

            Column {
                anchors {
                    left: icon.right; leftMargin: Theme.paddingLarge
                    right: parent.right; rightMargin: Theme.horizontalPageMargin
                    verticalCenter: parent.verticalCenter
                }
                Label {
                    width: parent.width
                    truncationMode: TruncationMode.Fade
                    color: item.highlighted ? Theme.highlightColor : Theme.primaryColor
                    text: modelData.label || modelData.brand || qsTr("Card")
                }
                Label {
                    width: parent.width
                    truncationMode: TruncationMode.Fade
                    font.pixelSize: Theme.fontSizeSmall
                    color: modelData.expired ? Theme.errorColor
                                             : item.highlighted ? Theme.secondaryHighlightColor : Theme.secondaryColor
                    text: "•••• " + modelData.last4
                          + (modelData.expiry ? "   " + modelData.expiry : "")
                          + (modelData.expired ? "  " + qsTr("expired") : "")
                          + (modelData.label && modelData.brand ? "   " + modelData.brand : "")
                }
            }
        }

        VerticalScrollDecorator {}
    }
}
