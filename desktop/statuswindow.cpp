#include "statuswindow.h"

#include <KTitleWidget>
#include <QAction>
#include <QFrame>
#include <QGridLayout>
#include <QHBoxLayout>
#include <QIcon>
#include <QLabel>
#include <QLocale>
#include <QToolButton>
#include <QVBoxLayout>

Presentation describe(ServiceState state)
{
    switch (state) {
    case ServiceState::Stopped:
        return {"microphone-sensitivity-muted", "Service stopped", "Dictation is offline"};
    case ServiceState::Idle:
        return {"audio-input-microphone", "Service running", "Ready to dictate"};
    case ServiceState::Recording:
        return {"media-record", "Service running", "Recording"};
    case ServiceState::Finishing:
        return {"process-working-symbolic", "Service running", "Finishing dictation"};
    case ServiceState::Error:
        return {"dialog-warning", "Service running", "Dictation reported an error"};
    case ServiceState::Unavailable:
        return {"dialog-warning", "Service unavailable", "Unable to read service status"};
    case ServiceState::Checking:
        return {"network-connect", "Checking service", "Connecting to Type Assist"};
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

StatusWindow::StatusWindow(QAction *dictationAction)
{
    setWindowTitle("Type Assist");
    setWindowIcon(QIcon::fromTheme("audio-input-microphone"));
    setMinimumWidth(350);

    auto *layout = new QVBoxLayout(this);
    layout->setContentsMargins(22, 20, 22, 20);
    layout->setSpacing(6);
    auto *headerRow = new QHBoxLayout;
    auto *microphone = new QToolButton;
    microphone->setToolButtonStyle(Qt::ToolButtonIconOnly);
    microphone->setIconSize({36, 36});
    microphone->setMinimumSize(50, 50);
    microphone->setFocusPolicy(Qt::StrongFocus);
    microphone->setDefaultAction(dictationAction);
    auto updateName = [microphone, dictationAction] {
        microphone->setAccessibleName(dictationAction->text());
    };
    connect(dictationAction, &QAction::changed, microphone, updateName);
    updateName();
    headerRow->addWidget(microphone, 0, Qt::AlignVCenter);
    header = new KTitleWidget;
    headerRow->addWidget(header, 1);
    layout->addLayout(headerRow);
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
    gpu->setText(stats.value("gpu_name").toString());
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
