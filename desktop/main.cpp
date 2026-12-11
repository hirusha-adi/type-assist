#include "statuswindow.h"

#include <KStatusNotifierItem>
#include <KWindowSystem>
#include <QAction>
#include <QApplication>
#include <QIcon>
#include <QJsonDocument>
#include <QLocalSocket>
#include <QMenu>
#include <QStandardPaths>
#include <QTimer>
#include <memory>
#include <utility>

class Tray : public QObject {
public:
    Tray()
        : socketPath(QStandardPaths::writableLocation(QStandardPaths::RuntimeLocation)
                     + "/type-assist/control.sock")
    {
        item.setTitle("Type Assist");
        item.setCategory(KStatusNotifierItem::ApplicationStatus);
        item.setStandardActionsEnabled(false);
        // Passive tray items may disappear from Plasma when the service stops.
        item.setStatus(KStatusNotifierItem::Active);
        auto *menu = new QMenu;
        dictationAction = menu->addAction("Start dictation", this, &Tray::changeDictation);
        menu->addAction(QIcon::fromTheme("dialog-information"), "Show status", this, &Tray::showWindow);
        item.setContextMenu(menu);
        connect(&item, &KStatusNotifierItem::activateRequested, this, &Tray::showWindow);

        connect(&poll, &QTimer::timeout, this, &Tray::refresh);
        timeout.setSingleShot(true);
        connect(&timeout, &QTimer::timeout, this, [this] {
            finish(ServiceState::Unavailable, {}, "The service did not respond in time.");
        });
        update(ServiceState::Checking, {}, {});
        poll.start(2000);
        refresh();
    }

protected:
    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (object == window.get() && event->type() == QEvent::Hide)
            poll.setInterval(2000);
        return QObject::eventFilter(object, event);
    }

private:
    void showWindow()
    {
        if (!window) {
            window = std::make_unique<StatusWindow>(dictationAction);
            window->installEventFilter(this);
        }
        window->updateStatus(state, stats, errorMessage);
        if (window->isMinimized())
            window->showNormal();
        else
            window->show();
        KWindowSystem::activateWindow(window->windowHandle());
        poll.setInterval(1000);
        if (!pending)
            refresh();
    }

    void update(ServiceState next, QJsonObject data, QString error)
    {
        const auto info = describe(next);
        if (item.iconName() != info.icon || state != next) {
            item.setIconByName(info.icon);
            item.setToolTip(info.icon, "Type Assist", info.service + " · " + info.activity);
            const bool recording = next == ServiceState::Recording;
            dictationAction->setText(recording ? "Stop dictation" : "Start dictation");
            dictationAction->setIcon(QIcon::fromTheme(recording ? "media-playback-stop" : "audio-input-microphone"));
        }
        dictationAction->setEnabled(next == ServiceState::Idle || next == ServiceState::Recording
                                    || next == ServiceState::Error);
        state = next;
        stats = std::move(data);
        errorMessage = std::move(error);
        if (window && window->isVisible())
            window->updateStatus(state, stats, errorMessage);
    }

    void refresh()
    {
        if (pending)
            return;
        const bool detailed = window && window->isVisible() && !window->isMinimized();
        sendRequest(detailed ? "stats" : "status");
    }

    void changeDictation()
    {
        if (!dictationAction->isEnabled())
            return;
        dictationAction->setEnabled(false);
        // Give the editor focus before the daemon starts or flushes its last words.
        if (window)
            window->hide();
        if (pending)
            closeRequest(); // Supersede a read-only poll.
        // Send the action the user saw, even if the shortcut just changed the state.
        sendRequest(state == ServiceState::Recording ? "stop" : "start");
    }

    void sendRequest(const QByteArray &command)
    {
        const bool detailed = command == "stats";
        pending = new QLocalSocket(this);
        pending->setReadBufferSize(65536);
        connect(pending, &QLocalSocket::connected, this, [this, command] {
            pending->write(command + '\n');
        });
        connect(pending, &QLocalSocket::readyRead, this, [this, detailed] {
            if (pending->canReadLine())
                readResponse(detailed);
            else if (pending->bytesAvailable() >= pending->readBufferSize())
                finish(ServiceState::Unavailable, {}, "The service sent an oversized response.");
        });
        connect(pending, &QLocalSocket::errorOccurred, this, [this, detailed](QLocalSocket::LocalSocketError error) {
            if (pending->canReadLine()) {
                readResponse(detailed);
                return;
            }
            if (error == QLocalSocket::ServerNotFoundError || error == QLocalSocket::ConnectionRefusedError)
                finish(ServiceState::Stopped, {}, {});
            else
                finish(ServiceState::Unavailable, {}, pending->errorString());
        });
        timeout.start(3000);
        pending->connectToServer(socketPath);
    }

    void readResponse(bool detailed)
    {
        const QByteArray line = pending->readLine().trimmed();
        QString status = QString::fromUtf8(line);
        QJsonObject data;
        QString error;
        if (status.startsWith("error:")) {
            // The daemon also uses this response to report a previous dictation failure.
            finish(ServiceState::Error, {}, status.mid(6).trimmed());
            return;
        }
        if (detailed) {
            data = QJsonDocument::fromJson(line).object();
            status = data.value("state").toString();
            error = data.value("error").toString();
        }
        ServiceState next;
        if (status == "idle")
            next = error.isEmpty() ? ServiceState::Idle : ServiceState::Error;
        else if (status == "recording")
            next = ServiceState::Recording;
        else if (status == "finishing")
            next = ServiceState::Finishing;
        else {
            finish(ServiceState::Unavailable, {}, "The service returned an unrecognized status.");
            return;
        }
        finish(next, std::move(data), std::move(error));
    }

    void finish(ServiceState next, QJsonObject data, QString error)
    {
        closeRequest();
        update(next, std::move(data), std::move(error));
    }

    void closeRequest()
    {
        timeout.stop();
        pending->disconnect(this);
        pending->abort();
        pending->deleteLater();
        pending = nullptr;
    }

    const QString socketPath;
    KStatusNotifierItem item;
    QAction *dictationAction;
    QTimer poll;
    QTimer timeout;
    QLocalSocket *pending = nullptr;
    std::unique_ptr<StatusWindow> window;
    ServiceState state = ServiceState::Checking;
    QJsonObject stats;
    QString errorMessage;
};

int main(int argc, char **argv)
{
    QApplication app(argc, argv);
    app.setApplicationName("type-assist-tray");
    app.setApplicationDisplayName("Type Assist");
    app.setQuitOnLastWindowClosed(false);
    Tray tray;
    return app.exec();
}
