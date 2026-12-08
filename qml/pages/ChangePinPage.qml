import QtQuick 2.0
import Sailfish.Silica 1.0

Page {
    id: page

    property string error: ""
    property bool busy: false
    readonly property int hints: Qt.ImhDigitsOnly | Qt.ImhNoPredictiveText | Qt.ImhSensitiveData
    readonly property bool canChange: !busy && oldField.text.length >= app.minPin
                                      && newField.text.length >= app.minPin && newField.text === againField.text

    function change() {
        if (!canChange) return
        busy = true
        error = ""
        // Re-deriving the key takes about a second.
        app.call("change_pin", [oldField.text, newField.text], function(r) {
            busy = false
            if (r.error) {
                page.error = app.errorText(r.error, r.detail)
                oldField.text = ""
                return
            }
            Notices.show(qsTr("PIN changed"))
            pageStack.pop()
        })
    }

    SilicaFlickable {
        anchors.fill: parent
        contentHeight: column.height + Theme.paddingLarge

        Column {
            id: column
            width: parent.width

            PageHeader { title: qsTr("Change PIN") }

            PasswordField {
                id: oldField
                width: parent.width
                label: qsTr("Current PIN")
                placeholderText: label
                inputMethodHints: page.hints
                onTextChanged: page.error = ""
                EnterKey.iconSource: "image://theme/icon-m-enter-next"
                EnterKey.onClicked: newField.focus = true
            }
            PasswordField {
                id: newField
                width: parent.width
                label: qsTr("New PIN, at least %1 digits").arg(app.minPin)
                placeholderText: label
                inputMethodHints: page.hints
                EnterKey.iconSource: "image://theme/icon-m-enter-next"
                EnterKey.onClicked: againField.focus = true
            }
            PasswordField {
                id: againField
                width: parent.width
                label: text !== "" && text !== newField.text ? qsTr("Does not match") : qsTr("New PIN again")
                placeholderText: qsTr("New PIN again")
                inputMethodHints: page.hints
                EnterKey.enabled: page.canChange
                EnterKey.iconSource: "image://theme/icon-m-enter-accept"
                EnterKey.onClicked: page.change()
            }

            Item { width: 1; height: Theme.paddingLarge }

            Button {
                anchors.horizontalCenter: parent.horizontalCenter
                text: qsTr("Change PIN")
                enabled: page.canChange
                onClicked: page.change()
            }

            Item { width: 1; height: Theme.paddingLarge }

            BusyIndicator {
                anchors.horizontalCenter: parent.horizontalCenter
                size: BusyIndicatorSize.Medium
                running: page.busy
                visible: running
            }
            Label {
                x: Theme.horizontalPageMargin
                width: parent.width - 2 * Theme.horizontalPageMargin
                visible: text !== ""
                wrapMode: Text.Wrap
                horizontalAlignment: Text.AlignHCenter
                color: Theme.errorColor
                text: page.error
            }
        }
    }
}
