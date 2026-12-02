import QtQuick 2.0
import Sailfish.Silica 1.0

// One labelled value with a copy button. Hidden when the value is empty.
BackgroundItem {
    id: field

    property string label
    property string value
    property string hint
    property string warning
    property bool mono: false
    property bool big: false

    signal copy()
    signal tapped()

    visible: value !== ""
    height: col.height + 2 * Theme.paddingMedium
    onClicked: tapped()

    Column {
        id: col
        anchors {
            left: parent.left; leftMargin: Theme.horizontalPageMargin
            right: copyButton.left; rightMargin: Theme.paddingMedium
            verticalCenter: parent.verticalCenter
        }
        Label {
            width: parent.width
            font.pixelSize: Theme.fontSizeSmall
            color: Theme.secondaryHighlightColor
            text: field.label
        }
        Label {
            width: parent.width
            wrapMode: field.big ? Text.NoWrap : Text.Wrap
            font.family: field.mono ? "monospace" : Theme.fontFamily
            font.pixelSize: field.big ? Theme.fontSizeLarge : Theme.fontSizeMedium
            fontSizeMode: field.big ? Text.HorizontalFit : Text.FixedSize
            color: Theme.highlightColor
            text: field.value
        }
        Label {
            width: parent.width
            visible: text !== ""
            wrapMode: Text.Wrap
            font.pixelSize: Theme.fontSizeExtraSmall
            color: field.warning ? Theme.errorColor : Theme.secondaryColor
            text: field.warning || field.hint
        }
    }

    IconButton {
        id: copyButton
        anchors { right: parent.right; rightMargin: Theme.paddingMedium; verticalCenter: parent.verticalCenter }
        icon.source: "image://theme/icon-m-clipboard"
        onClicked: field.copy()
    }
}
