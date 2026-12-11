#pragma once

#include <functional>

class QWidget;

// Finish the handoff before the daemon emits any remaining words.
void restoreEditorForStop(QWidget *window, std::function<void()> stop);
