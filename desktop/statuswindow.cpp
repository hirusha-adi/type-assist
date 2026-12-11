#include "statuswindow.h"
#include "installationpage.h"
#include "settingspage.h"

#include <KTitleWidget>
#include <QAction>
#include <QFrame>
#include <QGridLayout>
#include <QHBoxLayout>
#include <QIcon>
#include <QLabel>
#include <QLocale>
#include <QTabWidget>
#include <QToolButton>
#include <QVBoxLayout>
#include <utility>

Presentation describe(ServiceState state)
{
    switch (state) {
    case ServiceState::Stopped:
        return {"type-assist-offline", "Service stopped", "Dictation is offline"};
    case ServiceState::Setup:
        return {"type-assist-warning", "Service running", "Setup required"};
    case ServiceState::Verifying:
        return {"type-assist-finishing", "Service running", "Checking speech model"};
    case ServiceState::Idle:
        return {"io.github.hirusha_adi.TypeAssist.Desktop", "Service running", "Ready to dictate"};
    case ServiceState::Recording:
        return {"type-assist-listening", "Service running", "Recording"};
    case ServiceState::Finishing:
        return {"type-assist-finishing", "Service running", "Finishing dictation"};
    case ServiceState::Error:
        return {"type-assist-warning", "Service running", "Dictation reported an error"};
    case ServiceState::Unavailable:
        return {"type-assist-warning", "Service unavailable", "Unable to read service status"};
    case ServiceState::Checking:
        return {"type-assist-offline", "Checking service", "Connecting to Type Assist"};
    }
    Q_UNREACHABLE();
}

static QLabel *label(const QString &text = {})
{
    auto *widget = new QLabel(text);
    widget->setTextFormat(Qt::PlainText);
    return widget;
}

static QFont sizedFont(const QFont &base, qreal scale)
{
    QFont font(base);
    if (font.pointSizeF() > 0)
        font.setPointSizeF(font.pointSizeF() * scale);
    else if (font.pixelSize() > 0)
        font.setPixelSize(qRound(font.pixelSize() * scale));
    font.setWeight(QFont::DemiBold);
    return font;
}

StatusWindow::StatusWindow(QAction *dictationAction, std::function<void(QByteArray)> sendCommand)
{
    setWindowTitle("Type Assist");
    resize(520, 435);
    auto *outer = new QVBoxLayout(this);
    outer->setContentsMargins(10, 10, 10, 10);
    tabs = new QTabWidget;
    outer->addWidget(tabs);
    auto *dictation = new QWidget;
    installation = new InstallationPage(sendCommand);
    settings = new SettingsPage(std::move(sendCommand));
    tabs->addTab(dictation, QIcon::fromTheme("io.github.hirusha_adi.TypeAssist.Desktop"), "Dictation");
    tabs->addTab(installation, QIcon::fromTheme("drive-harddisk"), "Installation");
    tabs->addTab(settings, QIcon::fromTheme("configure"), "Settings");

    auto *layout = new QVBoxLayout(dictation);
    layout->setContentsMargins(20, 18, 20, 18);
    layout->setSpacing(6);
    auto *statusRow = new QHBoxLayout;
    statusRow->setSpacing(12);
    layout->addLayout(statusRow);
    header = new KTitleWidget;
    statusRow->addWidget(header, 1, Qt::AlignVCenter);
    auto *microphone = new QToolButton;
    microphone->setToolButtonStyle(Qt::ToolButtonTextBesideIcon);
    microphone->setIconSize({24, 24});
    microphone->setMinimumHeight(40);
    microphone->setFocusPolicy(Qt::StrongFocus);
    microphone->setDefaultAction(dictationAction);
    auto updateName = [microphone, dictationAction] {
        microphone->setAccessibleName(dictationAction->text());
    };
    connect(dictationAction, &QAction::changed, microphone, updateName);
    updateName();
    statusRow->addWidget(microphone, 0, Qt::AlignVCenter);
    layout->addSpacing(12);

    layout->addWidget(label("Dictation VRAM"));
    vram = label();
    vram->setFont(sizedFont(font(), 1.9));
    layout->addWidget(vram);
    gpu = label();
    gpu->setWordWrap(true);
    layout->addWidget(gpu);
    layout->addSpacing(10);

    auto *line = new QFrame;
    line->setFrameShape(QFrame::HLine);
    line->setFrameShadow(QFrame::Sunken);
    layout->addWidget(line);
    layout->addSpacing(8);

    auto *stats = new QGridLayout;
    stats->setHorizontalSpacing(24);
    stats->setVerticalSpacing(8);
    stats->setColumnStretch(0, 1);
    layout->addLayout(stats);
    auto addStat = [stats](const QString &name) {
        const int row = stats->count() / 2;
        auto *value = label();
        value->setAlignment(Qt::AlignRight | Qt::AlignVCenter);
        stats->addWidget(label(name), row, 0);
        stats->addWidget(value, row, 1);
        return value;
    };
    model = addStat("Speech model");
    sessions = addStat("Dictation sessions");
    words = addStat("Words typed");
    uptime = addStat("Service uptime");

    message = label();
    message->setWordWrap(true);
    message->setTextInteractionFlags(Qt::TextSelectableByMouse);
    layout->addWidget(message);
    layout->addStretch();
}

void StatusWindow::showInstallation()
{
    tabs->setCurrentWidget(installation);
}

void StatusWindow::commandFinished(const QByteArray &command, const QString &error)
{
    if (command == "install-model")
        installation->commandFinished(error);
    else if (command.startsWith("settings"))
        settings->commandFinished(error);
}

// Show the two most significant units so long-running services stay readable.
static QString duration(qint64 seconds)
{
    const qint64 minutes = seconds / 60;
    const qint64 hours = minutes / 60;
    if (hours >= 24)
        return QString("%1d %2h").arg(hours / 24).arg(hours % 24);
    if (hours > 0)
        return QString("%1h %2m").arg(hours).arg(minutes % 60);
    if (minutes > 0)
        return QString("%1m %2s").arg(minutes).arg(seconds % 60);
    return QString("%1s").arg(seconds);
}

void StatusWindow::updateStatus(ServiceState state, const QJsonObject &stats, const QString &error)
{
    const bool online = state != ServiceState::Stopped && state != ServiceState::Unavailable && state != ServiceState::Checking;
    const bool dictating = state == ServiceState::Recording || state == ServiceState::Finishing;
    installation->updateModel(stats.value("installation").toObject(), stats.value("gpu_device"), online, dictating);
    settings->updateSettings(stats.value("settings").toObject(), stats.value("sources").toArray(), online);
    const auto info = describe(state);
    header->setText(info.service);
    header->setComment(info.activity);

    const bool haveStats = !stats.isEmpty();
    const QString unknown = QStringLiteral("—");
    const QLocale locale;
    const auto bytes = stats.value("vram_bytes");
    QString memory = haveStats ? QStringLiteral("Unavailable") : unknown;
    if (bytes.isDouble() && bytes.toInteger(-1) >= 0) {
        const auto count = bytes.toInteger();
        memory = count == 0 ? QStringLiteral("0 MiB") : locale.formattedDataSize(count, 1);
    }
    vram->setText(memory);
    gpu->setText(stats.value("gpu_name").toString(stats.value("gpu_device").toObject().value("name").toString()));
    gpu->setVisible(!gpu->text().isEmpty());

    const auto loaded = stats.value("model_loaded");
    QString modelState = unknown;
    if (loaded.isBool()) {
        if (loaded.toBool())
            modelState = "Loaded";
        else if (state == ServiceState::Recording || state == ServiceState::Finishing)
            modelState = "Preparing";
        else
            modelState = "Unloaded";
    }
    model->setText(modelState);
    const auto count = [&stats, &locale, &unknown](const char *key) {
        const auto value = stats.value(key);
        return value.isDouble() ? locale.toString(value.toInteger()) : unknown;
    };
    words->setText(count("words"));
    sessions->setText(count("sessions"));
    const auto seconds = stats.value("uptime_seconds");
    uptime->setText(seconds.isDouble() ? duration(qint64(seconds.toDouble())) : unknown);
    message->setText(error);
    message->setVisible(!error.isEmpty());
}
