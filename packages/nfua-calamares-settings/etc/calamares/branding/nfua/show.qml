/* NFUA OS installer slideshow: text slides in our own words (pictures come with the user's art). */
import QtQuick 2.0
import calamares.slideshow 1.0

Presentation {
    id: presentation

    function nextSlide() { presentation.goToNextSlide(); }

    Timer {
        id: advanceTimer
        interval: 12000
        running: presentation.activatedInCalamares
        repeat: true
        onTriggered: nextSlide()
    }

    Slide {
        Text {
            anchors.centerIn: parent
            width: parent.width * 0.8
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
            font.pixelSize: 22
            text: "NFUA OS is being installed.<br/><br/>The desktop you know: a taskbar, a Start menu, Explorer, Settings and a Task Manager, all on a fast free system."
        }
    }
    Slide {
        Text {
            anchors.centerIn: parent
            width: parent.width * 0.8
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
            font.pixelSize: 22
            text: "Restore points keep the system part safe: one click and a restart take it back to how it was. Your own files are never touched."
        }
    }
    Slide {
        Text {
            anchors.centerIn: parent
            width: parent.width * 0.8
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
            font.pixelSize: 22
            text: "Updates happen when you say so. App Installer finds programs, drivers and extras, and every update can be undone."
        }
    }

    function onActivate() { presentation.currentSlide = 0; }
    function onLeave() { }
}
