#include "statuswindow.h"
#include "dictationtest.h"
#include "installationpage.h"
#include "settingscard.h"
#include "settingspage.h"

#include <QAction>
#include <QApplication>
#include <QFrame>
#include <QHideEvent>
#include <QHBoxLayout>
#include <QIcon>
#include <QLabel>
#include <QLineEdit>
#include <QListWidget>
#include <QLocale>
#include <QProgressBar>
#include <QPushButton>
#include <QScrollArea>
#include <QShortcut>
#include <QStackedWidget>
#include <QVBoxLayout>
#include <algorithm>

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

StatusWindow::StatusWindow(QAction *action, std::function<void(QByteArray)> sendCommand)
    : dictationAction(action)
{
    setWindowTitle("Type Assist");
    resize(920, 610);
    auto *layout = new QHBoxLayout(this);
    layout->setContentsMargins(0, 0, 0, 0);
    layout->setSpacing(0);

    auto *sidebar = new QWidget;
    sidebar->setFixedWidth(qMax(214, fontMetrics().horizontalAdvance("MMMMMMMMMMMMMMMM") + 36));
    sidebar->setBackgroundRole(QPalette::Base);
    sidebar->setAutoFillBackground(true);
    auto *rail = new QVBoxLayout(sidebar);
    rail->setContentsMargins(14, 18, 14, 15);
    rail->setSpacing(9);
    layout->addWidget(sidebar);

    auto *brand = new QHBoxLayout;
    brand->setSpacing(9);
    auto *logo = new QLabel;
    logo->setPixmap(windowIcon().pixmap(QSize(32, 32), devicePixelRatioF()));
    brand->addWidget(logo);
    auto *name = label("Type Assist");
    name->setFont(sizedFont(font(), 1.25));
    brand->addWidget(name, 1);
    rail->addLayout(brand);
    rail->addSpacing(4);

    search = new QLineEdit;
    search->setPlaceholderText("Search settings…");
    search->setAccessibleName("Search settings");
    search->setClearButtonEnabled(true);
    search->addAction(QIcon::fromTheme("edit-find"), QLineEdit::LeadingPosition);
    rail->addWidget(search);
    auto *find = new QShortcut(QKeySequence::Find, this);
    connect(find, &QShortcut::activated, this, [this] { search->setFocus(); search->selectAll(); });

    navigation = new QListWidget;
    navigation->setObjectName("navigation");
    navigation->setAccessibleName("Settings pages");
    navigation->setFrameShape(QFrame::NoFrame);
    navigation->setIconSize({20, 20});
    navigation->setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
    navigation->setSpacing(1);
    navigation->setStyleSheet(
        "QListWidget#navigation { background: transparent; }"
        "QListWidget#navigation::item { padding: 0 8px; border-radius: 5px; }"
        "QListWidget#navigation::item:selected { background: palette(highlight); color: palette(highlighted-text); }");
    rail->addWidget(navigation, 1);

    auto *separator = new QFrame;
    separator->setFrameShape(QFrame::HLine);
    rail->addWidget(separator);
    auto *status = new QHBoxLayout;
    activityIcon = new QLabel;
    activity = label();
    activity->setWordWrap(true);
    status->addWidget(activityIcon);
    status->addWidget(activity, 1);
    rail->addLayout(status);

    auto *memory = new QHBoxLayout;
    memory->addWidget(label("VRAM"));
    vram = label();
    vram->setAlignment(Qt::AlignRight | Qt::AlignVCenter);
    memory->addWidget(vram, 1);
    rail->addLayout(memory);
    vramMeter = new QProgressBar;
    vramMeter->setAccessibleName("Dictation VRAM usage");
    vramMeter->setTextVisible(false);
    vramMeter->setFixedHeight(7);
    vramMeter->setRange(0, 100);
    rail->addWidget(vramMeter);
    rail->addSpacing(2);

    testButton = new QPushButton(QIcon::fromTheme("audio-input-microphone"), "Test dictation");
    testButton->setMinimumHeight(34);
    rail->addWidget(testButton);
    connect(testButton, &QPushButton::clicked, this, [this] {
        if (!test)
            test = new DictationTest(this);
        test->show();
        test->raise();
        test->activateWindow();
    });

    auto *buttons = new QHBoxLayout;
    buttons->setSpacing(6);
    start = new QPushButton(QIcon::fromTheme("media-playback-start"), "Start");
    stop = new QPushButton(QIcon::fromTheme("media-playback-stop"), "Stop");
    start->setMinimumHeight(36);
    stop->setMinimumHeight(36);
    stop->setAccessibleName("Stop dictation");
    start->setToolTip("Start dictation");
    stop->setToolTip("Stop dictation and finish the current phrase");
    buttons->addWidget(start, 1);
    buttons->addWidget(stop, 1);
    rail->addLayout(buttons);
    connect(start, &QPushButton::clicked, this, [this] {
        waitingForEditor = state != ServiceState::Setup && isActiveWindow();
        dictationAction->trigger();
    });
    connect(qApp, &QGuiApplication::applicationStateChanged, this, [this](Qt::ApplicationState current) {
        if (current != Qt::ApplicationActive)
            waitingForEditor = false;
    });
    // Begin on press: a release can arrive several decoder updates after KWin gave
    // the panel focus. Keyboard and accessibility button presses use the same signal.
    connect(stop, &QPushButton::pressed, this, [this, sendCommand] {
        setFocus(Qt::OtherFocusReason);
        // Only return to an editor the user could have visited during this session.
        if (waitingForEditor || (test && test->isRunning()))
            dictationAction->trigger();
        else
            sendCommand("stop");
    });
    connect(action, &QAction::changed, this, &StatusWindow::updateButtons);

    auto *divider = new QFrame;
    divider->setFixedWidth(1);
    divider->setBackgroundRole(QPalette::Mid);
    divider->setAutoFillBackground(true);
    layout->addWidget(divider);

    auto *workspace = new QVBoxLayout;
    workspace->setContentsMargins(0, 0, 0, 0);
    layout->addLayout(workspace, 1);
    pages = new QStackedWidget;
    workspace->addWidget(pages, 1);
    message = label();
    message->setContentsMargins(22, 0, 22, 12);
    message->setWordWrap(true);
    message->setTextInteractionFlags(Qt::TextSelectableByMouse);
    message->hide();
    workspace->addWidget(message);

    installation = new InstallationPage(sendCommand);
    audio = new SettingsPage(SettingsPage::Section::Audio, sendCommand);
    performance = new SettingsPage(SettingsPage::Section::Performance, sendCommand);
    addPage("Dictation", "Start listening, then focus the text field where you want your words to appear.",
            "input-keyboard", "voice typing speech session statistics words uptime activity shortcut", dictationPage());
    addPage("Speech Model", "The recognition engine used for dictation and testing.",
            "audio-input-microphone", "speech recognition engine transcribe.cpp parakeet english language quantization GGUF Vulkan",
            installation->speechModelPage([this] { showInstallation(); }));
    addPage("Audio", "Choose your microphone and when a pause finishes a phrase.",
            "audio-volume-high", "input device microphone source silence phrase pause punctuation", audio);
    addPage("Performance", "Manage how long the model stays on your GPU between sessions.",
            "speedometer", "GPU VRAM memory idle delay unload Vulkan hardware", performance);
    installationIndex = pages->count();
    addPage("Installation", "Download the English model or verify the copy on this computer.",
            "drive-harddisk", "files storage path download verify repair checksum install setup", installation);

    auto *empty = new QWidget;
    auto *noMatches = new QVBoxLayout(empty);
    noMatches->addStretch();
    auto *none = label("No matching settings");
    none->setFont(sizedFont(font(), 1.3));
    noMatches->addWidget(none, 0, Qt::AlignHCenter);
    auto *clear = new QPushButton("Clear search");
    connect(clear, &QPushButton::clicked, search, &QLineEdit::clear);
    noMatches->addWidget(clear, 0, Qt::AlignHCenter);
    noMatches->addStretch();
    emptyIndex = pages->addWidget(empty);
    connect(navigation, &QListWidget::currentRowChanged, this, [this](int row) {
        pages->setCurrentIndex(row < 0 ? emptyIndex : row);
    });
    connect(search, &QLineEdit::textChanged, this, &StatusWindow::filterPages);
    connect(search, &QLineEdit::returnPressed, this, [this] {
        if (navigation->currentItem())
            navigation->setFocus();
    });
    navigation->setCurrentRow(0);
    navigation->setFocus();
    updateButtons();
}

void StatusWindow::addPage(const QString &title, const QString &description, const QString &icon,
                           const QString &keywords, QWidget *body)
{
    auto pageIcon = QIcon::fromTheme(icon);
    if (pageIcon.isNull())
        pageIcon = QIcon::fromTheme("preferences-system");
    auto *item = new QListWidgetItem(pageIcon, title, navigation);
    item->setData(Qt::UserRole, title + " " + description + " " + keywords);
    item->setSizeHint({0, qMax(36, fontMetrics().height() + 16)});

    auto *page = new QWidget;
    auto *column = new QVBoxLayout(page);
    column->setContentsMargins(28, 24, 28, 24);
    column->setSpacing(6);
    auto *heading = label(title);
    heading->setFont(sizedFont(font(), 1.65));
    column->addWidget(heading);
    auto *intro = label(description);
    intro->setWordWrap(true);
    column->addWidget(intro);
    column->addSpacing(12);
    column->addWidget(body);
    column->addStretch();
    auto *scroll = new QScrollArea;
    scroll->setFrameShape(QFrame::NoFrame);
    scroll->setWidgetResizable(true);
    scroll->setWidget(page);
    page->setBackgroundRole(QPalette::Window);
    pages->addWidget(scroll);
}

QWidget *StatusWindow::dictationPage()
{
    auto *body = new QWidget;
    auto *layout = new QVBoxLayout(body);
    layout->setContentsMargins(0, 0, 0, 0);
    layout->setSpacing(16);

    auto *summary = new QFrame;
    summary->setObjectName("activitySummary");
    summary->setStyleSheet("QFrame#activitySummary { background: palette(base); border: 1px solid palette(mid); border-radius: 8px; }");
    auto *metrics = new QHBoxLayout(summary);
    metrics->setContentsMargins(18, 16, 18, 16);
    metrics->setSpacing(12);
    auto metric = [&](const QString &caption) {
        auto *column = new QVBoxLayout;
        column->setSpacing(4);
        auto *value = label("—");
        value->setFont(sizedFont(font(), 1.55));
        value->setAccessibleDescription(caption);
        column->addWidget(value);
        column->addWidget(label(caption));
        metrics->addLayout(column, 1);
        return value;
    };
    words = metric("Words typed");
    sessions = metric("Sessions");
    uptime = metric("Service uptime");
    layout->addWidget(summary);

    auto *engine = new SettingsCard("Speech recognition");
    model = engine->addValue("Speech model", "Local English recognition");
    gpu = engine->addValue("GPU", "Device used for Vulkan inference");
    residency = engine->addValue("Model in memory", "Current GPU worker state");
    layout->addWidget(engine);
    return body;
}

void StatusWindow::filterPages(const QString &query)
{
    int first = -1;
    const auto terms = query.simplified().split(' ', Qt::SkipEmptyParts);
    for (int i = 0; i < navigation->count(); ++i) {
        auto *item = navigation->item(i);
        const QString text = item->data(Qt::UserRole).toString();
        const bool matches = std::all_of(terms.cbegin(), terms.cend(), [&text](const QString &term) {
            return text.contains(term, Qt::CaseInsensitive);
        });
        item->setHidden(!matches);
        if (matches && first == -1)
            first = i;
    }
    if (first == -1 || !navigation->currentItem() || navigation->currentItem()->isHidden())
        navigation->setCurrentRow(first);
}

void StatusWindow::showInstallation()
{
    search->clear();
    navigation->setCurrentRow(installationIndex);
}

void StatusWindow::commandFinished(const QByteArray &command, const QString &error)
{
    if (command == "install-model")
        installation->commandFinished(error);
    else if (command.startsWith("settings ")) {
        audio->commandFinished(command, error);
        performance->commandFinished(command, error);
    }
}

void StatusWindow::updateButtons()
{
    const bool recording = state == ServiceState::Recording;
    const bool setup = state == ServiceState::Setup;
    const bool enabled = dictationAction->isEnabled();
    start->setText(setup ? "Set up" : "Start");
    start->setAccessibleName(setup ? "Set up dictation" : "Start dictation");
    start->setEnabled(enabled && !recording);
    stop->setEnabled(enabled && recording);
    testButton->setEnabled(test || (enabled && (state == ServiceState::Idle || state == ServiceState::Error)));
}

void StatusWindow::hideEvent(QHideEvent *event)
{
    if (test)
        test->close();
    QWidget::hideEvent(event);
}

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

void StatusWindow::updateStatus(ServiceState next, const QJsonObject &stats, const QString &error)
{
    state = next;
    const bool online = state != ServiceState::Stopped && state != ServiceState::Unavailable && state != ServiceState::Checking;
    const bool dictating = state == ServiceState::Recording || state == ServiceState::Finishing;
    const auto device = stats.value("gpu_device").toObject();
    const auto localModel = stats.value("installation").toObject();
    installation->updateModel(localModel, device, online, dictating);
    for (auto *page : {audio, performance})
        page->updateSettings(stats.value("settings").toObject(), stats.value("sources").toArray(), online, stats);
    const auto info = describe(state);
    activity->setText(state == ServiceState::Recording && stats.value("test_active").toBool()
                          ? QStringLiteral("Testing dictation") : info.activity);
    activity->setToolTip(info.service);
    activityIcon->setPixmap(QIcon::fromTheme(info.icon).pixmap(QSize(18, 18), devicePixelRatioF()));
    updateButtons();

    const QString unknown = QStringLiteral("—");
    const QLocale locale;
    const auto count = stats.value("vram_bytes").toInteger(-1);
    const auto total = device.value("memory_total").toInteger();
    const auto used = count == 0 ? QStringLiteral("0 MiB") : locale.formattedDataSize(count, 1);
    vram->setText(count >= 0 ? used : (online && !stats.isEmpty() ? QStringLiteral("Unavailable") : unknown));
    const auto memoryTip = total > 0 ? QString("Dictation GPU memory · %1 total").arg(locale.formattedDataSize(total, 1)) : QString("Dictation GPU memory");
    vram->setToolTip(memoryTip);
    vramMeter->setToolTip(memoryTip);
    vramMeter->setVisible(count >= 0 && total > 0);
    if (count >= 0 && total > 0)
        vramMeter->setValue(qBound(0, qRound(100.0 * count / total), 100));

    model->setText(localModel.value("name").toString(unknown));
    gpu->setText(stats.value("gpu_name").toString(device.value("name").toString(unknown)));
    const auto loaded = stats.value("model_loaded");
    residency->setText(loaded.isBool() ? (loaded.toBool() ? "Loaded" : dictating ? "Preparing" : "Unloaded") : unknown);
    const auto formatted = [&stats, &locale, &unknown](const char *key) {
        const auto value = stats.value(key);
        return value.isDouble() ? locale.toString(value.toInteger()) : unknown;
    };
    words->setText(formatted("words"));
    sessions->setText(formatted("sessions"));
    const auto seconds = stats.value("uptime_seconds");
    uptime->setText(seconds.isDouble() ? duration(seconds.toInteger()) : unknown);
    message->setText(error);
    message->setVisible(!error.isEmpty());
}
