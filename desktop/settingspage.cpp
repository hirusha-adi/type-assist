#include "settingspage.h"
#include "settingscard.h"

#include <QComboBox>
#include <QIcon>
#include <QJsonDocument>
#include <QLabel>
#include <QLocale>
#include <QPushButton>
#include <QSignalBlocker>
#include <QSpinBox>
#include <QVBoxLayout>
#include <utility>

SettingsPage::SettingsPage(Section section, std::function<void(QByteArray)> sendCommand)
{
    auto *layout = new QVBoxLayout(this);
    layout->setContentsMargins(0, 0, 0, 0);
    layout->setSpacing(14);
    auto edited = [this] {
        feedback.clear();
        updateControls();
    };
    if (section == Section::Audio) {
        auto *capture = new SettingsCard("Microphone");
        input = new QComboBox;
        input->setAccessibleName("Audio input");
        input->setSizeAdjustPolicy(QComboBox::AdjustToMinimumContentsLengthWithIcon);
        input->setMinimumContentsLength(19);
        input->addItem("System default", QString());
        capture->addRow("&Audio input", "Microphone for your next dictation session.", input);
        layout->addWidget(capture);
        auto *phrasing = new SettingsCard("Phrase detection");
        pause = new QSpinBox;
        pause->setAccessibleName("Phrase-ending pause");
        pause->setRange(300, 2000);
        pause->setSingleStep(20);
        pause->setValue(700);
        pause->setSuffix(" ms");
        connect(pause, &QSpinBox::editingFinished, this, [this] {
            pause->setValue(qRound(pause->value() / 20.0) * 20);
        });
        phrasing->addRow("&Phrase-ending pause", "Silence that ends a phrase and commits its punctuation.", pause);
        layout->addWidget(phrasing);
        connect(input, &QComboBox::currentIndexChanged, this, edited);
        connect(pause, &QSpinBox::valueChanged, this, edited);
    } else {
        auto *hardware = new SettingsCard("Graphics device");
        gpu = hardware->addValue("Vulkan GPU");
        totalMemory = hardware->addValue("Total device memory");
        residency = hardware->addValue("Speech model", "Current state in GPU memory.");
        layout->addWidget(hardware);
        auto *memory = new SettingsCard("GPU memory");
        idle = new QSpinBox;
        idle->setAccessibleName("Keep model in VRAM");
        idle->setRange(0, 600);
        idle->setValue(90);
        idle->setSuffix(" s");
        idle->setSpecialValueText("Release immediately");
        memory->addRow("&Keep model in VRAM", "How long the model stays loaded after dictation stops.", idle);
        layout->addWidget(memory);
        connect(idle, &QSpinBox::valueChanged, this, edited);
    }
    save = new QPushButton(QIcon::fromTheme("document-save"), "Save settings");
    message = new QLabel;
    message->setTextFormat(Qt::PlainText);
    message->setWordWrap(true);
    message->setTextInteractionFlags(Qt::TextSelectableByMouse);
    layout->addWidget(message);
    layout->addWidget(save, 0, Qt::AlignRight);
    layout->addStretch();

    connect(save, &QPushButton::clicked, this, [this, send = std::move(sendCommand)] {
        submitted = values();
        feedback = "Saving settings…";
        updateControls();
        send("settings " + QJsonDocument(submitted).toJson(QJsonDocument::Compact));
    });
    updateControls();
}

QJsonObject SettingsPage::values() const
{
    QJsonObject result = saved;
    if (input) {
        result.insert("source", input->currentData().toString());
        result.insert("pause_ms", pause->value());
    } else {
        result.insert("idle_seconds", idle->value());
    }
    return result;
}

void SettingsPage::applySnapshot(const QJsonObject &settings, const QJsonArray &sources)
{
    // Adopt changes to untouched fields while keeping edits on either open page.
    // A repeat poll must never reset a spin box mid-entry or close an input list.
    const auto local = values();
    const auto nextValue = [&](const char *key) {
        return saved.isEmpty() || local.value(key) == saved.value(key) ? settings.value(key) : local.value(key);
    };
    if (input) {
        const auto selected = nextValue("source").toString();
        const QSignalBlocker blockInput(input);
        if (sources != knownSources || input->findData(selected) < 0) {
            input->clear();
            input->addItem("System default", QString());
            for (const auto &item : sources) {
                const auto source = item.toObject();
                const auto name = source.value("name").toString();
                if (!name.isEmpty() && input->findData(name) < 0)
                    input->addItem(source.value("description").toString(name), name);
            }
            if (input->findData(selected) < 0)
                input->addItem(selected + " (unavailable)", selected);
            knownSources = sources;
        }
        const int selectedIndex = input->findData(selected);
        if (input->currentIndex() != selectedIndex)
            input->setCurrentIndex(selectedIndex);
        input->setToolTip(input->currentText());
    }
    auto *spin = input ? pause : idle;
    const int next = nextValue(input ? "pause_ms" : "idle_seconds").toInt(input ? 700 : 90);
    if (spin->value() != next) {
        const QSignalBlocker block(spin);
        spin->setValue(next);
    }
    saved = settings;
}

void SettingsPage::updateSettings(const QJsonObject &settings, const QJsonArray &sources, bool online,
                                  const QJsonObject &stats)
{
    if (!settings.isEmpty())
        applySnapshot(settings, sources);
    available = online && !saved.isEmpty();
    if (gpu) {
        const auto device = stats.value("gpu_device").toObject();
        const QString unknown = QStringLiteral("—");
        if (!online || !stats.isEmpty()) {
            QString deviceName = device.value("name").toString();
            if (deviceName.isEmpty())
                deviceName = stats.value("gpu_name").toString();
            if (!online)
                deviceName = unknown;
            else if (deviceName.isEmpty())
                deviceName = device.value("error").toString().isEmpty() ? "Detecting GPU…" : "Unavailable";
            gpu->setText(deviceName);
            const auto total = device.value("memory_total").toInteger();
            totalMemory->setText(online && total > 0 ? QLocale().formattedDataSize(total, 1) : unknown);
            const auto loaded = stats.value("model_loaded");
            const QString state = stats.value("state").toString();
            QString modelState = unknown;
            if (online && loaded.isBool()) {
                if (loaded.toBool())
                    modelState = "Loaded";
                else if (state == "recording" || state == "finishing")
                    modelState = "Preparing";
                else
                    modelState = "Unloaded";
            }
            residency->setText(modelState);
        }
    }
    updateControls();
}

void SettingsPage::commandFinished(const QByteArray &command, const QString &error)
{
    const auto requested = QJsonDocument::fromJson(command.mid(sizeof("settings ") - 1)).object();
    const bool mine = !submitted.isEmpty() && submitted == requested;
    // The command contains all three settings. Share the accepted values with
    // both pages before another save can reuse the previous snapshot.
    if (error.isEmpty() && !requested.isEmpty())
        applySnapshot(requested, knownSources);
    if (mine) {
        submitted = {};
        feedback = error.isEmpty() ? QStringLiteral("Settings saved.") : error;
    }
    updateControls();
}

void SettingsPage::updateControls()
{
    const bool editable = available && submitted.isEmpty();
    if (input) {
        input->setEnabled(editable);
        pause->setEnabled(editable);
    } else {
        idle->setEnabled(editable);
    }
    save->setEnabled(editable && !saved.isEmpty() && values() != saved);
    const QString text = available ? feedback : QStringLiteral("Connect to the dictation service to change settings.");
    message->setText(text);
    message->setVisible(!text.isEmpty());
}
