const typeAssistId = "io.github.hirusha_adi.TypeAssist.Desktop";

// Wayland does not send a minimize event to the application. Closing its
// status window hides it in the tray and removes its taskbar entry.
function watchTypeAssist(window) {
    if (!window.normalWindow || window.desktopFileName !== typeAssistId)
        return;

    function hideIfMinimized() {
        if (window.minimized)
            window.closeWindow();
    }
    window.minimizedChanged.connect(hideIfMinimized);
    hideIfMinimized();
}

workspace.windowAdded.connect(watchTypeAssist);
workspace.windowList().forEach(watchTypeAssist);

// While the user clicks Stop in Type Assist, KWin briefly gives its window
// keyboard focus. Return the final words to the editor the user just left.
let previousEditor = null;

function rememberEditor(window) {
    if (!window || window.desktopFileName === typeAssistId)
        return;
    previousEditor = window.normalWindow && window.wantsInput ? window.internalId.toString() : null;
}
workspace.windowActivated.connect(rememberEditor);
rememberEditor(workspace.activeWindow);
workspace.currentDesktopChanged.connect(() => { previousEditor = null; });
workspace.currentActivityChanged.connect(() => { previousEditor = null; });

registerShortcut("TypeAssistRestoreEditor", "Type Assist: return to the dictation editor", "", () => {
    const active = workspace.activeWindow;
    if (!previousEditor || !active || !active.normalWindow || active.desktopFileName !== typeAssistId)
        return;
    const target = workspace.windowList().find(w => w.internalId.toString() === previousEditor);
    if (!target || target.deleted || target.minimized || target.hidden || !target.wantsInput)
        return;
    if (!target.onAllDesktops && !target.desktops.includes(workspace.currentDesktop))
        return;
    if (target.activities.length && !target.activities.includes(workspace.currentActivity))
        return;
    workspace.activeWindow = target;
});
