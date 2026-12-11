#include "installationpage.h"

#include <KTitleWidget>
#include <QFormLayout>
#include <QIcon>
#include <QLabel>
#include <QLineEdit>
#include <QLocale>
#include <QProgressBar>
#include <QPushButton>
#include <QVBoxLayout>
#include <utility>

InstallationPage::InstallationPage(std::function<void(QByteArray)> sendCommand)
{
    auto *layout = new QVBoxLayout(this);
    layout->setContentsMargins(20, 18, 20, 18);
    layout->setSpacing(12);
    heading = new KTitleWidget;
    layout->addWidget(heading);

    auto *details = new QFormLayout;
    details->setRowWrapPolicy(QFormLayout::WrapLongRows);
    details->setFieldGrowthPolicy(QFormLayout::AllNonFixedFieldsGrow);
    details->setVerticalSpacing(10);
    auto addDetail = [details](const QString &name) {
        auto *value = new QLabel;
        value->setTextFormat(Qt::PlainText);
        value->setWordWrap(true);
        details->addRow(name, value);
        return value;
    };
    language = addDetail("Language");
    format = addDetail("Model format");
    size = addDetail("Model size");
    gpu = addDetail("GPU device");
    path = new QLineEdit;
    path->setReadOnly(true);
    details->addRow("Model file", path);
    layout->addLayout(details);

    progress = new QProgressBar;
    progress->setAccessibleName("Model installation progress");
    layout->addWidget(progress);
    message = new QLabel;
    message->setTextFormat(Qt::PlainText);
    message->setWordWrap(true);
    message->setTextInteractionFlags(Qt::TextSelectableByMouse);
    layout->addWidget(message);

    action = new QPushButton;
    connect(action, &QPushButton::clicked, this, [this, send = std::move(sendCommand)] {
        pending = true;
        requestError.clear();
        render();
        send("install-model");
    });
    layout->addWidget(action, 0, Qt::AlignLeft);
    layout->addStretch();
    render();
}

void InstallationPage::updateModel(const QJsonObject &details, const QJsonValue &device, bool online, bool dictating)
{
    if (!details.isEmpty())
        model = details;
    available = online && !model.isEmpty();
    busyDictating = dictating;
    if (!device.isUndefined())
        gpuDevice = device.toObject();
    if (!online) {
        model = {};
        gpuDevice = {};
    }
    render();
}

void InstallationPage::commandFinished(const QString &error)
{
    pending = false;
    requestError = error;
    render();
}

void InstallationPage::render()
{
    const QString unknown = QStringLiteral("—");
    const auto state = model.value("state").toString();
    const auto total = model.value("size_bytes").toInteger();
    const auto completed = model.value("completed_bytes").toInteger();
    const bool working = state == "checking" || state == "downloading";
    const QLocale locale;
    heading->setText(model.value("name").toString("Speech model"));
    const auto gpuError = gpuDevice.value("error").toString();
    QString description = "Connect to the dictation service to view installation details.";
    QString caption = "Download model";
    QString icon = "download";
    if (state == "missing") {
        description = "Download this model to start dictating.";
    } else if (state == "ready") {
        description = "Model installed";
        caption = "Verify and repair";
        icon = "view-refresh";
    } else if (state == "checking") {
        description = "Verifying the model file…";
        caption = "Verifying…";
    } else if (state == "downloading") {
        description = "Downloading the speech model…";
        caption = "Downloading…";
    } else if (state == "damaged") {
        description = "The installed model needs repair.";
        caption = "Verify and repair";
        icon = "view-refresh";
    } else if (state == "error") {
        description = "Model installation failed.";
        caption = "Retry";
        icon = "view-refresh";
    }
    if (busyDictating && !working)
        description = "Finish dictation before verifying or installing the model.";
    heading->setComment(description);
    language->setText(model.value("language").toString(unknown));
    format->setText(model.value("format").toString(unknown));
    size->setText(total > 0 ? locale.formattedDataSize(total, 1) : unknown);
    QString device = gpuDevice.value("name").toString();
    if (!gpuError.isEmpty())
        device = gpuError;
    else if (device.isEmpty())
        device = available ? QStringLiteral("Detecting GPU…") : unknown;
    gpu->setText(device);
    const auto file = model.value("path").toString();
    if (path->text() != file) {
        path->setText(file);
        path->setCursorPosition(0);
        path->setToolTip(file);
    }
    path->setPlaceholderText(unknown);
    progress->setVisible(working);
    if (working && total > 0 && (completed > 0 || state == "downloading")) {
        progress->setRange(0, 1000);
        progress->setValue(qBound(0, qRound(1000.0 * completed / total), 1000));
        progress->setFormat(locale.formattedDataSize(completed, 1) + " of " + locale.formattedDataSize(total, 1) + " · %p%");
    } else if (working) {
        progress->setRange(0, 0);
    }
    const auto error = requestError.isEmpty() ? model.value("error").toString() : requestError;
    message->setText(error);
    message->setVisible(!error.isEmpty());
    action->setVisible(!working);
    action->setText(caption);
    action->setIcon(QIcon::fromTheme(icon));
    action->setEnabled(available && !pending && !busyDictating &&
                       (state == "missing" || state == "damaged" || state == "ready" || state == "error"));
}
