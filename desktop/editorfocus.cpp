#include "editorfocus.h"

#include <QApplication>
#include <QDBusConnection>
#include <QDBusMessage>
#include <QDBusPendingCallWatcher>
#include <QTimer>
#include <QWidget>
#include <utility>

void restoreEditorForStop(QWidget *window, std::function<void()> stop)
{
    // A pointer press can arrive before Qt observes the compositor's keyboard
    // focus change. Let KWin check the active window for every sidebar request.
    // KGlobalAccel dispatches the script action asynchronously. Wait for the
    // compositor's actual focus handoff. The timeout also handles a missing
    // script or an editor that was closed or moved away in the meantime.
    auto *handoff = new QTimer(window);
    handoff->setSingleShot(true);
    QObject::connect(handoff, &QTimer::timeout, handoff, [handoff, stop = std::move(stop)]() mutable {
        if (stop) {
            auto finish = std::exchange(stop, {});
            handoff->deleteLater();
            finish();
        }
    });
    QObject::connect(qApp, &QGuiApplication::focusWindowChanged, handoff, [handoff, window] {
        if (!window->isActiveWindow())
            handoff->start(0);
    });
    auto message = QDBusMessage::createMethodCall(
        "org.kde.kglobalaccel", "/component/kwin", "org.kde.kglobalaccel.Component", "invokeShortcut");
    message << QStringLiteral("TypeAssistRestoreEditor");
    auto *request = new QDBusPendingCallWatcher(QDBusConnection::sessionBus().asyncCall(message), handoff);
    QObject::connect(request, &QDBusPendingCallWatcher::finished, handoff, [handoff, request] {
        if (request->isError())
            handoff->start(0);
    });
    handoff->start(250);
}
