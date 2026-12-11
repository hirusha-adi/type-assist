#include "settingspage.h"

#include <KTitleWidget>
#include <QComboBox>
#include <QFormLayout>
#include <QIcon>
#include <QJsonDocument>
#include <QLabel>
#include <QPushButton>
#include <QSignalBlocker>
#include <QSpinBox>
#include <QVBoxLayout>
#include <utility>

SettingsPage::SettingsPage(std::function<void(QByteArray)> sendCommand)
{
    auto *layout = new QVBoxLayout(this);
    layout->setContentsMargins(20, 18, 20, 18);
    layout->setSpacing(12);
    heading = new KTitleWidget;
    heading->setText("Dictation settings");
    layout->addWidget(heading);

    auto *form = new QFormLayout;
    form->setFieldGrowthPolicy(QFormLayout::AllNonFixedFieldsGrow);
    form->setRowWrapPolicy(QFormLayout::WrapLongRows);
    form->setVerticalSpacing(12);
    input = new QComboBox;
    input->setSizeAdjustPolicy(QComboBox::AdjustToMinimumContentsLengthWithIcon);
    input->setMinimumContentsLength(15);
    input->addItem("System default", QString());
    form->addRow("&Audio input", input);

    pause = new QSpinBox;
    pause->setRange(300, 2000);
    pause->setSingleStep(20);
    pause->setValue(700);
    pause->setSuffix(" ms");
    pause->setToolTip("Silence needed to finish a phrase and commit its punctuation.");
    form->addRow("&Phrase-ending pause", pause);
    auto *pauseHelp = new QLabel(pause->toolTip());
    pauseHelp->setWordWrap(true);
    form->addRow(QString(), pauseHelp);

    idle = new QSpinBox;
    idle->setRange(0, 600);
    idle->setValue(90);
    idle->setSuffix(" s");
    idle->setSpecialValueText("Release immediately");
    idle->setToolTip("How long the speech model stays in GPU memory after dictation stops.");
    form->addRow("&Keep model in VRAM", idle);
    auto *memoryHelp = new QLabel(idle->toolTip());
    memoryHelp->setWordWrap(true);
    form->addRow(QString(), memoryHelp);
    layout->addLayout(form);

    save = new QPushButton(QIcon::fromTheme("document-save"), "Save settings");
    layout->addWidget(save, 0, Qt::AlignLeft);
    message = new QLabel;
    message->setTextFormat(Qt::PlainText);
    message->setWordWrap(true);
    layout->addWidget(message);
    layout->addStretch();

    auto edited = [this] {
        showMessage({});
        updateControls();
    };
    connect(input, &QComboBox::currentIndexChanged, this, edited);
    connect(pause, &QSpinBox::valueChanged, this, edited);
    connect(idle, &QSpinBox::valueChanged, this, edited);
    connect(pause, &QSpinBox::editingFinished, this, [this] {
        pause->setValue(qRound(pause->value() / 20.0) * 20);
    });
    connect(save, &QPushButton::clicked, this, [this, send = std::move(sendCommand)] {
        submitted = values();
        showMessage("Saving settings…");
        updateControls();
        send("settings " + QJsonDocument(submitted).toJson(QJsonDocument::Compact));
    });
    updateControls();
}

QJsonObject SettingsPage::values() const
{
    return {{"source", input->currentData().toString()}, {"pause_ms", pause->value()}, {"idle_seconds", idle->value()}};
}

void SettingsPage::updateSettings(const QJsonObject &settings, const QJsonArray &sources, bool online)
{
    heading->setComment(online ? QString() : QStringLiteral("Connect to the dictation service to change settings."));
    available = online && (!settings.isEmpty() || !saved.isEmpty());
    if (settings.isEmpty()) {
        updateControls();
        return;
    }
    // Only touch controls when their source data changes. A timer tick must
    // never interrupt text entry in a spin box or dismiss an open input list.
    const bool pristine = saved.isEmpty() || (values() == saved && submitted.isEmpty());
    const QJsonObject latest{{"source", settings.value("source").toString()},
                             {"pause_ms", settings.value("pause_ms").toInt(700)},
                             {"idle_seconds", settings.value("idle_seconds").toInt(90)}};
    const auto selected = pristine ? latest.value("source").toString() : input->currentData().toString();
    if (sources != knownSources || input->findData(selected) < 0) {
        const QSignalBlocker block(input);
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
        input->setCurrentIndex(input->findData(selected));
        knownSources = sources;
    }
    if (pristine && latest != saved) {
        const QSignalBlocker blockInput(input), blockPause(pause), blockIdle(idle);
        input->setCurrentIndex(input->findData(selected));
        pause->setValue(latest.value("pause_ms").toInt());
        idle->setValue(latest.value("idle_seconds").toInt());
    }
    saved = latest;
    updateControls();
}

void SettingsPage::commandFinished(const QString &error)
{
    if (error.isEmpty() && !submitted.isEmpty())
        saved = submitted;
    submitted = {};
    showMessage(error.isEmpty() ? QStringLiteral("Settings saved.") : error);
    updateControls();
}

void SettingsPage::updateControls()
{
    const bool editable = available && submitted.isEmpty();
    input->setEnabled(editable);
    pause->setEnabled(editable);
    idle->setEnabled(editable);
    save->setEnabled(editable && !saved.isEmpty() && values() != saved);
}

void SettingsPage::showMessage(const QString &text)
{
    message->setText(text);
    message->setVisible(!text.isEmpty());
}
