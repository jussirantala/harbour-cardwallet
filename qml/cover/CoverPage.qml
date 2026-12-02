import QtQuick 2.0
import Sailfish.Silica 1.0

// The cover never shows card data: the app locks as soon as it is in the background.
CoverBackground {
    Column {
        anchors.centerIn: parent
        width: parent.width - 2 * Theme.paddingLarge
        spacing: Theme.paddingMedium

        Icon {
            anchors.horizontalCenter: parent.horizontalCenter
            source: "image://theme/icon-m-device-lock"
        }
        Label {
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.Wrap
            color: Theme.highlightColor
            text: qsTr("Card Wallet")
        }
        Label {
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.secondaryColor
            text: app.unlocked ? qsTr("Open") : qsTr("Locked")
        }
    }
}
