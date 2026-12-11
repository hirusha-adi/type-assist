// Wayland does not send a minimize event to the application. Closing its
// status window hides it in the tray and removes its taskbar entry.
function watchTypeAssist(window) {
    if (!window.normalWindow || window.desktopFileName !== "io.github.hirusha_adi.TypeAssist.Desktop")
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
