import QtQuick
import Quickshell
import "plugin" as Plugin

ShellRoot {
    Plugin.Main { id: widget }
    property int stage: 0
    property int ticks: 0
    property string fingerprint: ""
    function fail(message) {
        console.error("FAIL", message, widget.statusJson())
        Qt.quit()
    }
    Timer {
        interval: 40
        repeat: true
        running: true
        onTriggered: {
            if (++ticks > 200) return fail("Timeout in stage " + stage)
            var status = JSON.parse(widget.statusJson())
            if (status.error) return fail(status.error)
            if (stage === 0) {
                if (widget.currentTheme !== "demo") return
                if (widget.report || widget.checking) return fail("Startup should only read state")
                if (widget.startCheck(true) !== "started") return fail("Cannot start a full audit")
                if (widget.startCheck(true) !== "busy") return fail("Concurrent refresh started")
                stage++
                return
            }
            if (widget.checking) return
            if (stage === 1) {
                if (!widget.report || status.badge !== "A" || status.runtime !== "reviewed"
                    || widget.report.findings.length !== 22 || widget.report.categories.length !== 5)
                    return fail("Incomplete audit")
                fingerprint = widget.report.inputFingerprint
                widget.report = null
                widget.readState()
                stage++
                return
            }
            if (stage === 2) {
                if (!widget.report) return
                if (status.stale || widget.report.inputFingerprint !== fingerprint) return fail("Saved state")
                if (widget.startCheck(false) !== "started") return fail("Cache check refused")
                stage++
                return
            }
            if (!widget.report || status.badge !== "A" || widget.report.inputFingerprint !== fingerprint)
                return fail("Changed after cache check")
            if (stage === 3) {
                widget.open()
                stage++
                return
            }
            if (!widget.output) return
            if (!widget.opened || status.error || !widget.accepted(JSON.parse(widget.output)))
                return fail("Open panel audit failed")
            if (stage === 4) {
                if (widget.startCheck(true) !== "started") return fail("Panel refresh refused")
                stage++
                return
            }
            widget.close()
            console.log("PASS real analyzer, panel, state, refresh and cache")
            Qt.quit()
        }
    }
}
