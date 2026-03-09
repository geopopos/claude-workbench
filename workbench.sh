#!/bin/bash
# Launch the Claude Workbench TUI
# If not in tmux, creates a tmux session. If in tmux, runs the TUI directly.

KANBAN_DIR="$HOME/claude_work/kanban"
VENV_PYTHON="$KANBAN_DIR/.venv/bin/python3"
SCRIPT="$KANBAN_DIR/workbench.py"

exec "$VENV_PYTHON" "$SCRIPT"
