import QtQuick 2.3

// Host stage for the simulator. The selected dash (an 800x480 Item that binds
// to the global "rpmtest" context property) is loaded into the Loader below and
// scaled to fit the view while preserving aspect ratio.
// The dash sits in the IC7's own front: panel picture 152.4 x 91.44 mm behind a 150 x 88.8 mm window, so the outer
// 6 to 7 pixels are hidden (taking the panel as centred). showFront false = the whole 800x480 picture.
Rectangle {
    id: root
    color: "#787d84"
    property url dashSource: ""
    property bool showFront: true
    readonly property real pixelsPerMm: 800 / 152.4
    readonly property real shownWidth: showFront ? 212 * pixelsPerMm : 824      // front picture 212 x 130 mm, window centre 70 mm down
    readonly property real shownHeight: showFront ? 130 * pixelsPerMm : 504
    // plain bool for Python (PySide6 can't convert the Loader.Status enum)
    readonly property bool dashFailed: loader.status === Loader.Error

    // Reload helper invoked from Python when the dash selection changes.
    function setDash(src) {
        if (loader.source == src) {
            loader.source = "";   // force a fresh reload of the same dash
        }
        root.dashSource = src;
        loader.source = src;
    }

    Item {
        id: stage
        width: 800
        height: 480
        anchors.centerIn: parent
        anchors.verticalCenterOffset: root.showFront ? 5 * root.pixelsPerMm * scale : 0
        scale: Math.min(root.width / root.shownWidth, root.height / root.shownHeight)
        transformOrigin: Item.Center

        Rectangle { anchors.fill: parent; anchors.margins: root.showFront ? 0 : -6; color: "#000000" }

        Loader {
            id: loader
            clip: true                 // nothing shows outside the 800x480 panel
            objectName: "dashLoader"
            anchors.fill: parent
            asynchronous: false
            source: root.dashSource
            onStatusChanged: {
                if (status === Loader.Error)
                    console.log("Dash load error for " + root.dashSource);
            }
        }

        Image {
            visible: root.showFront
            source: "ic7_front/ic7_front.png"
            width: 212 * root.pixelsPerMm; height: 130 * root.pixelsPerMm
            x: 400 - width / 2; y: 240 - 70 * root.pixelsPerMm
            smooth: true; mipmap: true
        }

        // Visible diagnostic if a dash fails to load (e.g. a missing QML
        // module) instead of a silent black screen.
        Column {
            anchors.centerIn: parent
            width: parent.width - 80
            spacing: 10
            visible: loader.status === Loader.Error
            Text {
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                color: "#ff6b6b"
                font.pixelSize: 22
                text: "This dash failed to load"
            }
            Text {
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
                color: "#c2c8d2"
                font.pixelSize: 14
                text: root.dashSource + "\n\nCheck the terminal for the QML error. " +
                      "A 'module ... is not installed' message usually means a " +
                      "full PySide6 install is needed:  pip install PySide6"
            }
        }
    }
}
