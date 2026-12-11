#include "installationpage.h"
#include "settingscard.h"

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
    layout->setContentsMargins(0, 0, 0, 0);
    layout->setSpacing(14);

    auto *files = new SettingsCard("Model files");
    installationStatus = files->addValue("Installation status");
    size = files->addValue("Download size");
    path = new QLineEdit;
    path->setReadOnly(true);
    path->setAccessibleName("Model file");
    path->setMinimumWidth(fontMetrics().horizontalAdvance(QLatin1Char('n')) * 27);
    files->addRow("Model &file", "Location of the local model.", path);
    layout->addWidget(files);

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
    layout->addWidget(action, 0, Qt::AlignRight);
    layout->addStretch();
    render();
}

QWidget *InstallationPage::speechModelPage(std::function<void()> showInstallation)
{
    if (modelPage)
        return modelPage;
    modelPage = new QWidget;
    auto *layout = new QVBoxLayout(modelPage);
    layout->setContentsMargins(0, 0, 0, 0);
    layout->setSpacing(14);
    auto *engine = new SettingsCard("Speech engine");
    engine->addValue("Engine", "Local speech recognition runtime.")->setText("transcribe.cpp");
    engine->addValue("Compute backend", "Runs inference on your graphics device.")->setText("Vulkan GPU");
    layout->addWidget(engine);

    auto *details = new SettingsCard("Model details");
    name = details->addValue("Model", "Streaming speech recognition.");
    language = details->addValue("Language");
    format = details->addValue("Weight format", "Quantization of the installed weights.");
    modelStatus = details->addValue("Installation status");
    layout->addWidget(details);

    auto *manage = new QPushButton(QIcon::fromTheme("folder-download"), "Manage installation");
    connect(manage, &QPushButton::clicked, modelPage, std::move(showInstallation));
    layout->addWidget(manage, 0, Qt::AlignRight);
    layout->addStretch();
    render();
    return modelPage;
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
    QString status = "Service unavailable";
    QString caption = "Download model";
    QString icon = "download";
    if (state == "missing") {
        status = "Download required";
    } else if (state == "ready") {
        status = "Installed and verified";
        caption = "Verify and repair";
        icon = "view-refresh";
    } else if (state == "checking") {
        status = "Verifying model…";
    } else if (state == "downloading") {
        status = "Downloading model…";
    } else if (state == "damaged") {
        status = "Repair required";
        caption = "Verify and repair";
        icon = "view-refresh";
    } else if (state == "error") {
        status = "Installation failed";
        caption = "Retry";
        icon = "view-refresh";
    }
    installationStatus->setText(status);
    if (modelPage) {
        name->setText(model.value("name").toString(unknown));
        language->setText(model.value("language").toString(unknown));
        format->setText(model.value("format").toString(unknown));
        modelStatus->setText(status);
    }
    size->setText(total > 0 ? locale.formattedDataSize(total, 1) : unknown);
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
    QStringList notices;
    const auto error = requestError.isEmpty() ? model.value("error").toString() : requestError;
    if (!error.isEmpty())
        notices.append(error);
    const auto gpuError = gpuDevice.value("error").toString();
    if (!gpuError.isEmpty())
        notices.append(gpuError);
    if (busyDictating && !working)
        notices.append("Finish dictation before verifying or installing the model.");
    message->setText(notices.join('\n'));
    message->setVisible(!notices.isEmpty());
    action->setVisible(!working);
    action->setText(caption);
    action->setIcon(QIcon::fromTheme(icon));
    action->setEnabled(available && !pending && !busyDictating &&
                       (state == "missing" || state == "damaged" || state == "ready" || state == "error"));
}
