#include <QApplication>
#include <QCloseEvent>
#include <QDir>
#include <QFileInfo>
#include <QFontDatabase>
#include <QFormLayout>
#include <QGroupBox>
#include <QHBoxLayout>
#include <QIcon>
#include <QLabel>
#include <QLineEdit>
#include <QListWidget>
#include <QPlainTextEdit>
#include <QProcess>
#include <QProgressBar>
#include <QPushButton>
#include <QStandardPaths>
#include <QStyle>
#include <QTimer>
#include <QToolButton>
#include <QVBoxLayout>
#include <unistd.h>

static QLabel *textLabel(const QString &text = {})
{
    auto *label = new QLabel(text);
    label->setTextFormat(Qt::PlainText);
    label->setWordWrap(true);
    return label;
}

class Installer : public QWidget {
public:
    Installer()
        : payloadDir(QCoreApplication::applicationDirPath() + "/app")
        , script(payloadDir + "/install.sh")
        , launcher(QDir::homePath() + "/.local/bin/type-assist")
    {
        setWindowTitle("Install Type Assist");
        resize(560, 450);
        const QString artwork = payloadDir + "/desktop/icons/io.github.hirusha_adi.TypeAssist.Desktop.svg";
        const auto icon = QFileInfo(artwork).isFile() ? QIcon(artwork) : style()->standardIcon(QStyle::SP_ComputerIcon);
        setWindowIcon(icon);

        auto *layout = new QVBoxLayout(this);
        layout->setContentsMargins(24, 22, 24, 18);
        layout->setSpacing(12);
        auto *header = new QHBoxLayout;
        header->setSpacing(14);
        auto *art = new QLabel;
        art->setPixmap(icon.pixmap(QSize(56, 56), devicePixelRatioF()));
        header->addWidget(art, 0, Qt::AlignVCenter);
        auto *summary = new QVBoxLayout;
        title = textLabel();
        auto font = title->font();
        if (font.pointSizeF() > 0)
            font.setPointSizeF(font.pointSizeF() * 1.55);
        else
            font.setPixelSize(qRound(font.pixelSize() * 1.55));
        font.setWeight(QFont::DemiBold);
        title->setFont(font);
        summary->addWidget(title);
        description = textLabel();
        summary->addWidget(description);
        header->addLayout(summary, 1);
        layout->addLayout(header);

        details = new QGroupBox("For your account");
        auto *detailsLayout = new QVBoxLayout(details);
        auto *paths = new QFormLayout;
        paths->setRowWrapPolicy(QFormLayout::WrapLongRows);
        paths->setFieldGrowthPolicy(QFormLayout::AllNonFixedFieldsGrow);
        auto addPath = [paths](const QString &name, const QString &path) {
            auto *value = new QLineEdit(QDir::toNativeSeparators(path));
            value->setReadOnly(true);
            value->setFrame(false);
            value->setCursorPosition(0);
            value->setToolTip(value->text());
            paths->addRow(name, value);
        };
        addPath("Command", launcher);
        addPath("App data", QStandardPaths::writableLocation(QStandardPaths::GenericDataLocation) + "/type-assist");
        detailsLayout->addLayout(paths);
        detailsLayout->addWidget(textLabel("Existing settings and models are kept. On first launch, you can choose to download the English speech model."));
        layout->addWidget(details);

        packages = new QGroupBox("System packages");
        auto *packageLayout = new QVBoxLayout(packages);
        packageStatus = textLabel();
        packageLayout->addWidget(packageStatus);
        packageList = new QListWidget;
        packageList->setAccessibleName("Missing Arch packages");
        packageList->setSelectionMode(QAbstractItemView::ExtendedSelection);
        packageList->setMinimumHeight(78);
        packageList->setMaximumHeight(128);
        packageLayout->addWidget(packageList);
        layout->addWidget(packages);

        progress = new QProgressBar;
        progress->setAccessibleName("Installation progress");
        progress->setRange(0, 0);
        layout->addWidget(progress);

        logToggle = new QToolButton;
        logToggle->setText("Installation log");
        logToggle->setCheckable(true);
        logToggle->setToolButtonStyle(Qt::ToolButtonTextBesideIcon);
        logToggle->setArrowType(Qt::RightArrow);
        logToggle->setAutoRaise(true);
        layout->addWidget(logToggle, 0, Qt::AlignLeft);
        log = new QPlainTextEdit;
        log->setAccessibleName("Installation log");
        log->setReadOnly(true);
        log->setMaximumBlockCount(3500);
        log->setFont(QFontDatabase::systemFont(QFontDatabase::FixedFont));
        log->setMinimumHeight(90);
        log->hide();
        layout->addWidget(log);
        connect(logToggle, &QToolButton::toggled, this, [this](bool expanded) {
            logToggle->setArrowType(expanded ? Qt::DownArrow : Qt::RightArrow);
            log->setVisible(expanded);
        });

        layout->addStretch(1);
        auto *buttons = new QHBoxLayout;
        buttons->addStretch(1);
        cancel = new QPushButton("Cancel");
        primary = new QPushButton;
        primary->setDefault(true);
        buttons->addWidget(cancel);
        buttons->addWidget(primary);
        layout->addLayout(buttons);
        connect(cancel, &QPushButton::clicked, this, &QWidget::close);
        connect(primary, &QPushButton::clicked, this, [this] {
            if (stage == Stage::Ready)
                install();
            else if (stage == Stage::Failed)
                check();
            else if (stage == Stage::Done)
                launch();
        });

        connect(&process, &QProcess::readyReadStandardOutput, this, [this] {
            readLines(stdoutBuffer, process.readAllStandardOutput(), true);
        });
        connect(&process, &QProcess::readyReadStandardError, this, [this] {
            readLines(stderrBuffer, process.readAllStandardError(), false);
        });
        connect(&process, &QProcess::finished, this, &Installer::finished);
        connect(&process, &QProcess::errorOccurred, this, [this](QProcess::ProcessError error) {
            if (error == QProcess::FailedToStart)
                fail("Could not start the setup script.", process.errorString());
        });
        checkTimeout.setSingleShot(true);
        connect(&checkTimeout, &QTimer::timeout, this, [this] {
            if (stage == Stage::Checking) {
                checkTimedOut = true;
                process.kill();
            }
        });
        check();
    }

protected:
    void closeEvent(QCloseEvent *event) override
    {
        if (stage == Stage::Installing) {
            event->ignore();
            description->setText("Installation is running. You can close this window when it finishes.");
            return;
        }
        if (stage == Stage::Checking) {
            stage = Stage::Closing;
            checkTimeout.stop();
            process.disconnect(this);
            process.kill();
        }
        QWidget::closeEvent(event);
    }

private:
    enum class Stage { Checking, Ready, Installing, Failed, Done, Closing };

    void check()
    {
        stage = Stage::Checking;
        checkTimedOut = false;
        title->setText("Set up Type Assist");
        description->setText("Dictate English into your applications with a local GPU speech model.");
        details->show();
        packages->show();
        packageStatus->setText("Checking installed packages…");
        missing.clear();
        packageList->clear();
        packageList->hide();
        progress->hide();
        primary->setText("Install");
        primary->setEnabled(false);
        cancel->setText("Cancel");
        cancel->setFocus(Qt::OtherFocusReason);
        logToggle->setChecked(false);
        logToggle->hide();
        log->clear();
        if (geteuid() == 0) {
            fail("Run the installer from your desktop account.", "Close this window and open Install Type Assist as your usual user.");
            return;
        }
        const QFileInfo backend(script);
        if (!backend.isFile() || !backend.isReadable()) {
            fail("The setup files are missing or unreadable.",
                 "Extract the entire Type Assist archive, keeping Install Type Assist beside the app folder, then retry.\nExpected file: " + script);
            return;
        }
        checkTimeout.start(15000);
        run("--check");
    }

    void install()
    {
        stage = Stage::Installing;
        title->setText("Installing Type Assist");
        description->setText("Preparing your installation…");
        details->hide();
        packages->hide();
        progress->show();
        primary->setText("Installing…");
        primary->setEnabled(false);
        cancel->setEnabled(false);
        logToggle->show();
        log->clear();
        shortcutNotes.clear();
        run("--no-launch");
    }

    void run(const QString &argument)
    {
        stdoutBuffer.clear();
        stderrBuffer.clear();
        process.setWorkingDirectory(payloadDir);
        process.start("/bin/bash", {script, argument});
    }

    void readLines(QByteArray &buffer, QByteArray bytes, bool stdoutStream)
    {
        buffer += bytes.replace('\r', '\n');
        qsizetype start = 0;
        for (qsizetype end; (end = buffer.indexOf('\n', start)) != -1; start = end + 1)
            handleLine(QString::fromUtf8(buffer.constData() + start, end - start), stdoutStream);
        buffer.remove(0, start);
    }

    void handleLine(const QString &line, bool stdoutStream)
    {
        if (line.isEmpty())
            return;
        if (stage == Stage::Checking && stdoutStream) {
            const auto name = line.trimmed();
            if (!name.isEmpty() && !missing.contains(name))
                missing.append(name);
            return;
        }
        logToggle->show();
        log->appendPlainText(line);
        if (stage == Stage::Installing && (line.startsWith("Sign out and back into Plasma once")
                                           || line.startsWith("Choose a shortcut for Type Assist"))
            && !shortcutNotes.contains(line))
            shortcutNotes.append(line);
        if (stage == Stage::Installing && stdoutStream && line.startsWith("==> "))
            description->setText(line.mid(4).trimmed());
    }

    void finished(int code, QProcess::ExitStatus status)
    {
        checkTimeout.stop();
        if (stage == Stage::Closing)
            return;
        readLines(stdoutBuffer, process.readAllStandardOutput() + "\n", true);
        readLines(stderrBuffer, process.readAllStandardError() + "\n", false);
        if (checkTimedOut) {
            fail("The package check timed out.", "Check that pacman responds on this computer, then retry.");
        } else if (status != QProcess::NormalExit || code != 0) {
            const bool checking = stage == Stage::Checking;
            fail(checking ? "Could not check system packages." : "Type Assist could not be installed.",
                 QString("Setup exited with code %1. Review the log, resolve the reported issue, then retry.").arg(code));
        } else if (stage == Stage::Checking) {
            stage = Stage::Ready;
            if (missing.isEmpty()) {
                packageStatus->setText("All required packages are installed.");
            } else {
                packageStatus->setText("Installation will request administrator approval for these missing packages.");
                packageList->addItems(missing);
                packageList->show();
            }
            primary->setEnabled(true);
        } else if (stage == Stage::Installing) {
            stage = Stage::Done;
            title->setText("Type Assist is installed");
            QString summary = "Launch Type Assist to open the dictation window. You can also find it in the applications menu.";
            if (!shortcutNotes.isEmpty())
                summary += "\n\n" + shortcutNotes.join('\n');
            description->setText(summary);
            progress->hide();
            cancel->setText("Done");
            cancel->setEnabled(true);
            primary->setText("Launch Type Assist");
            primary->setEnabled(true);
            layout()->activate();
            resize(width(), qMax(sizeHint().height(), layout()->totalHeightForWidth(width())));
        }
    }

    void fail(const QString &summary, const QString &detail)
    {
        stage = Stage::Failed;
        checkTimeout.stop();
        title->setText("Setup needs attention");
        description->setText(summary);
        details->hide();
        packages->hide();
        progress->hide();
        log->appendPlainText(detail);
        logToggle->show();
        logToggle->setChecked(true);
        cancel->setText("Close");
        cancel->setEnabled(true);
        primary->setText("Retry");
        primary->setEnabled(true);
    }

    void launch()
    {
        if (QProcess::startDetached(launcher, {})) {
            close();
        } else {
            description->setText("Could not launch Type Assist. Open it from the applications menu or retry below.");
            log->appendPlainText("Could not start " + launcher);
            logToggle->setChecked(true);
        }
    }

    const QString payloadDir;
    const QString script;
    const QString launcher;
    QLabel *title;
    QLabel *description;
    QGroupBox *details;
    QGroupBox *packages;
    QLabel *packageStatus;
    QListWidget *packageList;
    QProgressBar *progress;
    QToolButton *logToggle;
    QPlainTextEdit *log;
    QPushButton *cancel;
    QPushButton *primary;
    QProcess process;
    QTimer checkTimeout;
    QByteArray stdoutBuffer, stderrBuffer;
    QStringList missing;
    QStringList shortcutNotes;
    bool checkTimedOut = false;
    Stage stage = Stage::Checking;
};

int main(int argc, char **argv)
{
    QApplication app(argc, argv);
    app.setApplicationName("type-assist-setup");
    app.setApplicationDisplayName("Install Type Assist");
    Installer installer;
    installer.show();
    return app.exec();
}
