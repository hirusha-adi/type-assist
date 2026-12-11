#include "statuswindow.h"
#include "editorfocus.h"

#include <KDBusService>
#include <KStatusNotifierItem>
#include <KWindowSystem>
#include <QAction>
#include <QApplication>
#include <QCommandLineParser>
#include <QIcon>
#include <QJsonDocument>
#include <QLocalSocket>
#include <QMenu>
#include <QProcess>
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
        menu->addSeparator();
        exitAction = menu->addAction(QIcon::fromTheme("application-exit"), "Exit", this, &Tray::exitApplication);
        item.setContextMenu(menu);
        connect(&item, &KStatusNotifierItem::activateRequested, this, &Tray::showWindow);

        connect(&poll, &QTimer::timeout, this, &Tray::refresh);
        timeout.setSingleShot(true);
        connect(&timeout, &QTimer::timeout, this, [this] {
            finish(ServiceState::Unavailable, {}, "The service did not respond in time.");
        });
        stopTimeout.setSingleShot(true);
        connect(&stopTimeout, &QTimer::timeout, this, [this] {
            stopUnit.kill();
            verifyStopped();
        });
        connect(&stopUnit, &QProcess::finished, this, &Tray::verifyStopped);
        connect(&stopUnit, &QProcess::errorOccurred, this, [this](QProcess::ProcessError error) {
            if (error == QProcess::FailedToStart)
                verifyStopped();
        });
        update(ServiceState::Checking, {}, {});
        poll.start(2000);
        refresh();
    }

    void showWindow()
    {
        if (exitPhase != ExitPhase::None)
            return;
        if (!window) {
            window = std::make_unique<StatusWindow>(dictationAction, [this](QByteArray command) {
                submitWindowCommand(command);
            });
            window->installEventFilter(this);
        }
        window->updateStatus(state, stats, exitError.isEmpty() ? errorMessage : exitError);
        if (state == ServiceState::Setup)
            window->showInstallation();
        if (window->isMinimized())
            window->showNormal();
        else
            window->show();
        KWindowSystem::updateStartupId(window->windowHandle());
        KWindowSystem::activateWindow(window->windowHandle());
        poll.setInterval(1000);
        // Opening the window needs the full snapshot, even if the tray was polling.
        if (pending && pendingCommand == "status")
            closeRequest();
        refresh();
    }

protected:
    bool eventFilter(QObject *object, QEvent *event) override
    {
        if (object == window.get()) {
            if (event->type() == QEvent::WindowStateChange && window->isMinimized())
                window->hide();
            if (event->type() == QEvent::Hide)
                poll.setInterval(2000);
        }
        return QObject::eventFilter(object, event);
    }

private:
    enum class ExitPhase { None, Requesting, StoppingUnit, Verifying };

    void update(ServiceState next, QJsonObject data, QString error)
    {
        const auto info = describe(next);
        if (item.iconName() != info.icon || state != next) {
            item.setIconByName(info.icon);
            item.setToolTip(info.icon, "Type Assist", info.service + " · " + info.activity);
            const bool recording = next == ServiceState::Recording;
            if (next == ServiceState::Setup)
                dictationAction->setText("Set up dictation");
            else
                dictationAction->setText(recording ? "Stop dictation" : "Start dictation");
            dictationAction->setIcon(recording ? QIcon::fromTheme("media-playback-stop") : QApplication::windowIcon());
        }
        dictationAction->setEnabled(exitPhase == ExitPhase::None &&
                                   (next == ServiceState::Idle || next == ServiceState::Recording
                                    || next == ServiceState::Error || next == ServiceState::Setup));
        state = next;
        stats = std::move(data);
        errorMessage = std::move(error);
        if (window && window->isVisible()) {
            window->updateStatus(state, stats, exitError.isEmpty() ? errorMessage : exitError);
            if (!initialTabChosen && stats.contains("installation") && next != ServiceState::Verifying) {
                initialTabChosen = true;
                if (next == ServiceState::Setup)
                    window->showInstallation();
            }
        }
    }

    void refresh()
    {
        if (pending || restoringEditor || exitPhase != ExitPhase::None)
            return;
        const bool detailed = window && window->isVisible() && !window->isMinimized();
        sendRequest(detailed ? "stats" : "status");
    }

    void changeDictation()
    {
        if (!dictationAction->isEnabled())
            return;
        if (state == ServiceState::Setup) {
            showWindow();
            return;
        }
        dictationAction->setEnabled(false);
        if (pending)
            closeRequest(); // Supersede a read-only poll.
        // Send the action the user saw, even if the shortcut just changed the state.
        sendRequest(state == ServiceState::Recording ? "stop" : "start");
    }

    void submitWindowCommand(const QByteArray &command)
    {
        if (exitPhase != ExitPhase::None || restoringEditor || (pending && pendingCommand != "status" && pendingCommand != "stats")) {
            window->commandFinished(command, "Another request is in progress. Try again in a moment.");
            return;
        }
        if (pending)
            closeRequest();
        dictationAction->setEnabled(false);
        if (command == "stop" && !stats.value("test_active").toBool()) {
            // A sidebar click can take focus from the field receiving this phrase.
            restoringEditor = true;
            restoreEditorForStop(window.get(), [this] {
                restoringEditor = false;
                if (exitPhase == ExitPhase::None)
                    sendRequest("stop");
            });
        } else {
            sendRequest(command);
        }
    }

    bool isWindowCommand() const
    {
        return pendingCommand == "install-model" || pendingCommand.startsWith("settings ");
    }

    void exitApplication()
    {
        if (exitPhase != ExitPhase::None)
            return;
        exitPhase = ExitPhase::Requesting;
        exitError.clear();
        poll.stop();
        dictationAction->setEnabled(false);
        exitAction->setEnabled(false);
        if (window)
            window->hide(); // Return focus to the editor before flushing pending words.
        if (pending) {
            if (isWindowCommand())
                window->commandFinished(pendingCommand, "Type Assist is exiting.");
            closeRequest();
        }
        sendRequest("quit");
    }

    void verifyStopped()
    {
        if (exitPhase != ExitPhase::StoppingUnit)
            return;
        stopTimeout.stop();
        exitPhase = ExitPhase::Verifying;
        // systemctl can succeed for an inactive unit even if a manual daemon is running.
        sendRequest("status");
    }

    void sendRequest(const QByteArray &command)
    {
        pendingCommand = command;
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
        if (exitPhase == ExitPhase::Requesting) {
            if (line == "exiting") {
                closeRequest();
                QCoreApplication::quit();
            } else {
                finish(ServiceState::Unavailable, {}, {});
            }
            return;
        }
        QString status = QString::fromUtf8(line);
        if (isWindowCommand()) {
            const QByteArray command = pendingCommand;
            closeRequest();
            window->commandFinished(command, status == "ok" ? QString() :
                                    (status.startsWith("error: ") ? status.mid(7) : "Unexpected service reply."));
            refresh();
            return;
        }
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
        else if (status == "setup")
            next = ServiceState::Setup;
        else if (status == "checking-model")
            next = ServiceState::Verifying;
        else {
            finish(ServiceState::Unavailable, {}, "The service returned an unrecognized status.");
            return;
        }
        const bool changedDictation = pendingCommand == "start" || pendingCommand == "stop";
        if (changedDictation && window && window->isVisible())
            data = stats; // The acknowledgement contains only the state. Keep the last readings until refresh.
        finish(next, std::move(data), std::move(error));
        if (changedDictation && window && window->isVisible())
            refresh();
    }

    void finish(ServiceState next, QJsonObject data, QString error)
    {
        if (isWindowCommand())
            window->commandFinished(pendingCommand, error.isEmpty() ? "The dictation service is offline." : error);
        closeRequest();
        if (exitPhase != ExitPhase::None && next == ServiceState::Stopped) {
            QCoreApplication::quit();
            return;
        }
        if (exitPhase == ExitPhase::Requesting) {
            exitPhase = ExitPhase::StoppingUnit;
            stopTimeout.start(10000);
            stopUnit.start("systemctl", {"--user", "stop", "type-assist.service"});
            return;
        }
        if (exitPhase == ExitPhase::Verifying) {
            exitPhase = ExitPhase::None;
            exitAction->setEnabled(true);
            exitError = "Could not confirm the dictation service stopped. Choose Exit to try again.";
            update(next, std::move(data), std::move(error));
            poll.start();
            showWindow();
            return;
        }
        update(next, std::move(data), std::move(error));
    }

    void closeRequest()
    {
        timeout.stop();
        pending->disconnect(this);
        pending->abort();
        pending->deleteLater();
        pending = nullptr;
        pendingCommand.clear();
    }

    const QString socketPath;
    KStatusNotifierItem item;
    QAction *dictationAction;
    QAction *exitAction;
    ExitPhase exitPhase = ExitPhase::None;
    QProcess stopUnit;
    QTimer stopTimeout;
    QString exitError;
    QTimer poll;
    QTimer timeout;
    QLocalSocket *pending = nullptr;
    QByteArray pendingCommand;
    std::unique_ptr<StatusWindow> window;
    bool initialTabChosen = false;
    bool restoringEditor = false;
    ServiceState state = ServiceState::Checking;
    QJsonObject stats;
    QString errorMessage;
};

int main(int argc, char **argv)
{
    QApplication app(argc, argv);
    app.setApplicationName("TypeAssist.Desktop");
    app.setOrganizationDomain("hirusha_adi.github.io");
    app.setDesktopFileName("io.github.hirusha_adi.TypeAssist.Desktop");
    app.setWindowIcon(QIcon::fromTheme(app.desktopFileName()));
    app.setApplicationDisplayName("Type Assist");
    app.setQuitOnLastWindowClosed(false);
    QCommandLineParser parser;
    parser.addHelpOption();
    parser.addOption({"background", "Start in the system tray."});
    parser.process(app);
    KDBusService service(KDBusService::Unique);
    std::unique_ptr<Tray> tray;
    bool showOnStartup = !parser.isSet("background");
    QString startupToken;
    // Tray registration can dispatch a cold D-Bus activation before the
    // constructor returns. Preserve the token while KDBusService exposes it.
    QObject activationReceiver;
    QObject::connect(&service, &KDBusService::activateRequested, &activationReceiver, [&](const QStringList &arguments) {
        if (arguments.contains("--background"))
            return;
        if (tray) {
            tray->showWindow();
        } else {
            showOnStartup = true;
            startupToken = qEnvironmentVariable("XDG_ACTIVATION_TOKEN");
        }
    });
    tray = std::make_unique<Tray>();
    if (showOnStartup) {
        if (!startupToken.isEmpty())
            KWindowSystem::setCurrentXdgActivationToken(startupToken);
        tray->showWindow();
    }
    return app.exec();
}
