#!/usr/bin/env python3
"""Claude Work — Kanban Workbench TUI

A Textual-based kanban board that runs in a tmux left pane.
Press 'r' on a task to resume it in a Claude Code session in the right pane.
Press Enter to open full task detail view.
"""

import json
import os
import subprocess
import time
from pathlib import Path
from threading import Thread

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.reactive import reactive
from textual.screen import Screen
from textual.widgets import Footer, Header, Input, Label, Markdown, Select, Static
from watchfiles import watch

BOARD_DIR = Path.home() / "claude_work" / "kanban"
TASKS_DIR = BOARD_DIR / "tasks"
KBMD = f"kanban-md --dir {BOARD_DIR}"

COLUMNS = ["backlog", "in-progress", "paused", "done"]

PRIORITY_COLORS = {
    "critical": "#ff5555",
    "high": "#ffb86c",
    "medium": "#8be9fd",
    "low": "#6272a4",
}

COLUMN_STYLES = {
    "backlog": ("#6272a4", "BACKLOG"),
    "in-progress": ("#50fa7b", "IN PROGRESS"),
    "paused": ("#ffb86c", "PAUSED"),
    "done": ("#6272a4", "DONE"),
}


def load_tasks():
    try:
        result = subprocess.run(
            f"{KBMD} list --json", shell=True,
            capture_output=True, text=True, timeout=5,
        )
        if result.returncode == 0 and result.stdout.strip():
            return json.loads(result.stdout)
    except (subprocess.TimeoutExpired, json.JSONDecodeError):
        pass
    return []


def get_task_detail(task_id):
    try:
        result = subprocess.run(
            f"{KBMD} show {task_id} --json", shell=True,
            capture_output=True, text=True, timeout=5,
        )
        if result.returncode == 0 and result.stdout.strip():
            return json.loads(result.stdout)
    except (subprocess.TimeoutExpired, json.JSONDecodeError):
        pass
    return None


def create_task(title, tags=None, priority="medium"):
    cmd = f'{KBMD} create "{title}" --priority {priority}'
    if tags:
        cmd += f" --tags {tags}"
    subprocess.run(cmd, shell=True, capture_output=True, timeout=5)


def move_task(task_id, status):
    subprocess.run(
        f"{KBMD} move {task_id} {status}",
        shell=True, capture_output=True, timeout=5,
    )


def in_tmux():
    return os.environ.get("TMUX") is not None


def has_right_pane():
    if not in_tmux():
        return False
    result = subprocess.run(
        ["tmux", "list-panes", "-F", "#{pane_index}"],
        capture_output=True, text=True,
    )
    panes = result.stdout.strip().split("\n")
    return len(panes) > 1


def label_pane(pane_target, task_id, title):
    """Set a tmux pane label using a custom user option (immune to app overrides)."""
    label = f"#{task_id}: {title}"
    # Use @task_label custom option — apps like Claude Code can't override this
    subprocess.run(
        ["tmux", "set-option", "-p", "-t", pane_target, "@task_label", label],
        capture_output=True,
    )
    # Border format: show @task_label if set, otherwise fall back to pane_title
    subprocess.run(
        ["tmux", "set-option", "pane-border-format",
         " #{?pane_active,#[bold],}#{?@task_label,#{@task_label},#{pane_title}}#{?pane_active,#[nobold],} "],
        capture_output=True,
    )
    # Turn on pane border status line (window-level, idempotent)
    subprocess.run(
        ["tmux", "set-option", "pane-border-status", "top"],
        capture_output=True,
    )


def open_claude_pane(task_id, task):
    title = task.get("title", "")
    project_dir = task.get("project_dir", str(Path.home() / "claude_work"))
    transcript = task.get("transcript", "")

    prompt = f"I'm resuming task {task_id} from the kanban board: \\\"{title}\\\"\\n\\n"
    prompt += f"Read the full task for context:\\n  kanban-md --dir ~/claude_work/kanban show {task_id}\\n\\n"

    if transcript and Path(transcript).exists():
        prompt += f"The previous session transcript is at: {transcript}\\n"
        prompt += "Read the last ~200 lines of it to understand where we left off.\\n\\n"

    prompt += "Pick up where we left off. Start by reading the task and any prior context, then tell me what you see and what the next steps are."

    move_task(task_id, "in-progress")

    cmd = f'cd "{project_dir}" && claude --dangerously-skip-permissions "{prompt}"'

    if has_right_pane():
        # Stack a new vertical split inside the rightmost pane
        # Get the last pane index to split from
        result = subprocess.run(
            ["tmux", "list-panes", "-F", "#{pane_index}"],
            capture_output=True, text=True,
        )
        last_pane = result.stdout.strip().split("\n")[-1]
        subprocess.run([
            "tmux", "split-window", "-v", "-t", f":.{last_pane}", cmd
        ])
    else:
        # First task — horizontal split from the board pane
        subprocess.run(["tmux", "split-window", "-h", "-l", "65%", cmd])

    # Label the newly created pane (it's now the active pane)
    result = subprocess.run(
        ["tmux", "display-message", "-p", "#{pane_id}"],
        capture_output=True, text=True,
    )
    new_pane_id = result.stdout.strip()
    if new_pane_id:
        label_pane(new_pane_id, task_id, title)

    # Also label the workbench pane itself (pane 0)
    label_pane(":.0", "WB", "Workbench")


# ─── Detail Screen (full-screen overlay on Enter) ───────────────────────────


class TaskDetailScreen(Screen):
    """Full-screen task detail view."""

    BINDINGS = [
        Binding("escape,q", "dismiss", "Back"),
        Binding("r", "resume_from_detail", "Resume in Claude"),
        Binding("j,down", "scroll_down", "Down", show=False),
        Binding("k,up", "scroll_up", "Up", show=False),
    ]

    CSS = """
    TaskDetailScreen {
        align: center middle;
    }

    #detail-container {
        width: 90%;
        height: 90%;
        border: round #50fa7b;
        background: #1e1e2e;
        padding: 1 2;
    }

    #detail-title {
        text-style: bold;
        color: #f8f8f2;
        margin-bottom: 1;
    }

    #detail-meta {
        color: #8be9fd;
        margin-bottom: 1;
    }

    #detail-separator {
        color: #6272a4;
        margin-bottom: 1;
    }

    #detail-body {
        color: #f8f8f2;
        height: 1fr;
        margin: 0 1;
        overflow-y: auto;
    }

    Markdown {
        margin: 0;
        padding: 0;
        overflow: hidden auto;
    }

    MarkdownH1 {
        color: #f38ba8;
        text-style: bold;
        margin: 1 0 0 0;
        padding: 0;
    }

    MarkdownH2 {
        color: #89b4fa;
        text-style: bold;
        margin: 1 0 0 0;
        padding: 0;
    }

    MarkdownH3 {
        color: #a6e3a1;
        text-style: bold;
        margin: 1 0 0 0;
        padding: 0;
    }

    MarkdownBulletList {
        color: #cdd6f4;
        margin: 0 0 0 2;
        padding: 0;
    }

    #detail-hint {
        dock: bottom;
        color: #6272a4;
        text-align: center;
        margin-top: 1;
    }
    """

    def __init__(self, task_data: dict):
        super().__init__()
        self._task_data = task_data

    def compose(self) -> ComposeResult:
        t = self._task_data
        task_id = t.get("id", "?")
        title = t.get("title", "Untitled")
        status = t.get("status", "?")
        priority = t.get("priority", "?")
        tags = ", ".join(t.get("tags", [])) or "-"
        project = t.get("project_dir", "-")
        created = t.get("created", "")[:16].replace("T", " ")
        body = t.get("body", "").strip() or "(no details)"

        pri_color = PRIORITY_COLORS.get(priority, "#f8f8f2")

        with Vertical(id="detail-container"):
            yield Label(f"  #{task_id}  {title}", id="detail-title")
            yield Label(
                f"  Status: {status}  |  Priority: [{pri_color}]{priority}[/]  |  Tags: {tags}\n"
                f"  Project: {project}\n"
                f"  Created: {created}",
                id="detail-meta",
            )
            yield Label("─" * 60, id="detail-separator")
            with VerticalScroll(id="detail-body"):
                md = Markdown(body)
                md.code_indent_guides = False
                yield md
            yield Label("Esc: back  |  r: resume in Claude", id="detail-hint")

    def action_scroll_down(self) -> None:
        self.query_one("#detail-body", VerticalScroll).scroll_down()

    def action_scroll_up(self) -> None:
        self.query_one("#detail-body", VerticalScroll).scroll_up()

    def action_resume_from_detail(self) -> None:
        task_id = self._task_data.get("id")
        if task_id and in_tmux():
            open_claude_pane(task_id, self._task_data)
            self.dismiss()
        elif not in_tmux():
            self.notify("Not in tmux", severity="error")


# ─── New Task Screen ─────────────────────────────────────────────────────────


PRIORITY_OPTIONS = [
    ("Low", "low"),
    ("Medium", "medium"),
    ("High", "high"),
    ("Critical", "critical"),
]


class NewTaskScreen(Screen):
    """Modal dialog for creating a new task."""

    BINDINGS = [
        Binding("escape", "cancel", "Cancel"),
    ]

    CSS = """
    NewTaskScreen {
        align: center middle;
    }

    #new-task-container {
        width: 60;
        height: auto;
        max-height: 22;
        border: round #50fa7b;
        background: #1e1e2e;
        padding: 1 2;
    }

    #new-task-heading {
        text-style: bold;
        color: #50fa7b;
        text-align: center;
        margin-bottom: 1;
    }

    .field-label {
        color: #8be9fd;
        margin-top: 1;
        margin-bottom: 0;
    }

    #title-input, #tags-input {
        margin-bottom: 0;
    }

    #priority-select {
        margin-bottom: 1;
    }

    #new-task-hint {
        color: #6272a4;
        text-align: center;
        margin-top: 1;
    }
    """

    def compose(self) -> ComposeResult:
        with Vertical(id="new-task-container"):
            yield Label("New Task", id="new-task-heading")
            yield Label("Title", classes="field-label")
            yield Input(placeholder="Task title...", id="title-input")
            yield Label("Tags (comma-separated)", classes="field-label")
            yield Input(placeholder="e.g. research, ppl-campaigns", id="tags-input")
            yield Label("Priority", classes="field-label")
            yield Select(PRIORITY_OPTIONS, value="medium", id="priority-select")
            yield Label("Enter: create  |  Esc: cancel", id="new-task-hint")

    def on_mount(self) -> None:
        self.query_one("#title-input", Input).focus()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "title-input":
            # Tab to next field
            self.query_one("#tags-input", Input).focus()
        elif event.input.id == "tags-input":
            self._create_task()

    def key_enter(self) -> None:
        # If focus is on the Select or anywhere else, try to create
        focused = self.focused
        if focused and focused.id == "priority-select":
            self._create_task()

    def _create_task(self) -> None:
        title = self.query_one("#title-input", Input).value.strip()
        if not title:
            self.notify("Title is required", severity="error")
            self.query_one("#title-input", Input).focus()
            return

        tags_raw = self.query_one("#tags-input", Input).value.strip()
        priority = self.query_one("#priority-select", Select).value

        # Clean up tags: split on commas, strip whitespace, rejoin
        tags = None
        if tags_raw:
            tag_list = [t.strip() for t in tags_raw.split(",") if t.strip()]
            tags = ",".join(tag_list) if tag_list else None

        create_task(title, tags=tags, priority=priority)
        self.dismiss(True)

    def action_cancel(self) -> None:
        self.dismiss(False)


# ─── Task Card ───────────────────────────────────────────────────────────────


class TaskCard(Static):
    """A single task card in a column."""

    def __init__(self, task_data: dict, **kwargs):
        task_id = task_data.get("id", "?")
        title = task_data.get("title", "Untitled")
        priority = task_data.get("priority", "medium")
        tags = task_data.get("tags", [])

        pri_color = PRIORITY_COLORS.get(priority, "#f8f8f2")
        tag_str = f" [{', '.join(tags)}]" if tags else ""

        rendered = f"[{pri_color}]#{task_id}[/] {title}[#6272a4]{tag_str}[/]"
        super().__init__(rendered, **kwargs)
        self.task_data = task_data


# ─── Kanban Column ───────────────────────────────────────────────────────────


class KanbanColumn(Vertical):
    """A single kanban column."""

    def __init__(self, column_name: str, tasks: list, **kwargs):
        self.column_name = column_name
        self.column_tasks = tasks
        super().__init__(**kwargs)

    def compose(self) -> ComposeResult:
        color, display_name = COLUMN_STYLES.get(
            self.column_name, ("#f8f8f2", self.column_name.upper())
        )
        count = len(self.column_tasks)
        yield Label(
            f"[bold {color}] {display_name} [/] [{color}]({count})[/]",
            classes="column-header",
        )
        with VerticalScroll(classes="task-list"):
            if self.column_tasks:
                for task in self.column_tasks:
                    yield TaskCard(task_data=task, classes="task-card")
            else:
                yield Label("  -", classes="empty-column")


# ─── Main App ────────────────────────────────────────────────────────────────


class WorkbenchApp(App):
    """The main workbench TUI application."""

    CSS = """
    Screen {
        background: #11111b;
    }

    #board {
        height: 1fr;
    }

    #columns {
        height: 1fr;
    }

    KanbanColumn {
        width: 1fr;
        border: solid #313244;
        margin: 0 1;
        background: #181825;
    }

    .column-header {
        text-align: center;
        padding: 0 1;
        background: #1e1e2e;
        margin-bottom: 1;
    }

    .task-list {
        height: 1fr;
        padding: 0 1;
    }

    .task-card {
        padding: 0 1;
        margin: 0 0 1 0;
        background: #1e1e2e;
        height: auto;
    }

    .task-card:hover {
        background: #313244;
    }

    .task-card.--selected {
        background: #313244;
        border-left: thick #50fa7b;
    }

    .empty-column {
        color: #45475a;
        text-style: italic;
    }

    #detail-panel {
        height: auto;
        max-height: 10;
        border-top: solid #313244;
        padding: 1 2;
        background: #1e1e2e;
        overflow-y: auto;
    }

    #detail-content {
        height: auto;
        color: #cdd6f4;
        width: 1fr;
    }

    Header {
        background: #1e1e2e;
        color: #cdd6f4;
    }

    Footer {
        background: #1e1e2e;
    }
    """

    BINDINGS = [
        Binding("r", "resume_task", "Resume"),
        Binding("enter", "open_detail", "Detail"),
        Binding("n", "new_task", "New"),
        Binding("m", "move_task", "Move"),
        Binding("j,down", "navigate('down')", "Down", show=False),
        Binding("k,up", "navigate('up')", "Up", show=False),
        Binding("h,left", "navigate('left')", "Left", show=False),
        Binding("l,right", "navigate('right')", "Right", show=False),
        Binding("1", "jump_column(0)", show=False),
        Binding("2", "jump_column(1)", show=False),
        Binding("3", "jump_column(2)", show=False),
        Binding("4", "jump_column(3)", show=False),
        Binding("R", "refresh_board", "Refresh"),
        Binding("q", "quit_app", "Quit"),
    ]

    TITLE = "Claude Workbench"

    selected_col = reactive(0)
    selected_idx = reactive(0)

    def __init__(self):
        super().__init__()
        self.tasks_by_column = {}
        self.all_tasks = []
        self._file_watcher_thread = None
        self._shutting_down = False

    def compose(self) -> ComposeResult:
        yield Header()
        with Vertical(id="board"):
            with Horizontal(id="columns"):
                pass
        with VerticalScroll(id="detail-panel"):
            yield Label("", id="detail-content")
        yield Footer()

    def on_mount(self) -> None:
        self.load_board()
        self.start_file_watcher()

    def load_board(self) -> None:
        self.all_tasks = load_tasks()
        self.tasks_by_column = {col: [] for col in COLUMNS}
        for task in self.all_tasks:
            status = task.get("status", "backlog")
            if status in self.tasks_by_column:
                self.tasks_by_column[status].append(task)
        self.rebuild_columns()
        self.update_selection_highlight()
        self.update_detail()

    def rebuild_columns(self) -> None:
        columns_container = self.query_one("#columns")
        columns_container.remove_children()
        for col_name in COLUMNS:
            tasks = self.tasks_by_column.get(col_name, [])
            column = KanbanColumn(col_name, tasks)
            columns_container.mount(column)

    def update_selection_highlight(self) -> None:
        for card in self.query(".task-card"):
            card.remove_class("--selected")
        columns = self.query("KanbanColumn")
        if not columns or self.selected_col >= len(columns):
            return
        col = columns[self.selected_col]
        cards = col.query(".task-card")
        if cards and self.selected_idx < len(cards):
            cards[self.selected_idx].add_class("--selected")

    def update_detail(self) -> None:
        task = self.get_selected_task()
        detail = self.query_one("#detail-content", Label)
        if task is None:
            detail.update("[#45475a]No task selected[/]")
            return
        task_id = task.get("id", "?")
        title = task.get("title", "Untitled")
        priority = task.get("priority", "?")
        tags = ", ".join(task.get("tags", [])) or "-"
        pri_color = PRIORITY_COLORS.get(priority, "#cdd6f4")
        detail.update(
            f"[bold]#{task_id}[/] {title}  "
            f"[{pri_color}]{priority}[/]  "
            f"[#6272a4]{tags}[/]"
        )

    def get_selected_task(self):
        col_name = COLUMNS[self.selected_col] if self.selected_col < len(COLUMNS) else None
        if col_name is None:
            return None
        tasks = self.tasks_by_column.get(col_name, [])
        if not tasks or self.selected_idx >= len(tasks):
            return None
        return tasks[self.selected_idx]

    def action_navigate(self, direction: str) -> None:
        if direction == "down":
            col_tasks = self.tasks_by_column.get(COLUMNS[self.selected_col], [])
            if self.selected_idx < len(col_tasks) - 1:
                self.selected_idx += 1
        elif direction == "up":
            if self.selected_idx > 0:
                self.selected_idx -= 1
        elif direction == "right":
            if self.selected_col < len(COLUMNS) - 1:
                self.selected_col += 1
                col_tasks = self.tasks_by_column.get(COLUMNS[self.selected_col], [])
                self.selected_idx = min(self.selected_idx, max(0, len(col_tasks) - 1))
        elif direction == "left":
            if self.selected_col > 0:
                self.selected_col -= 1
                col_tasks = self.tasks_by_column.get(COLUMNS[self.selected_col], [])
                self.selected_idx = min(self.selected_idx, max(0, len(col_tasks) - 1))
        self.update_selection_highlight()
        self.update_detail()

    def action_jump_column(self, col_idx: int) -> None:
        if col_idx < len(COLUMNS):
            self.selected_col = col_idx
            self.selected_idx = 0
            self.update_selection_highlight()
            self.update_detail()

    def action_open_detail(self) -> None:
        """Open full-screen detail view for selected task."""
        task = self.get_selected_task()
        if task is None:
            self.notify("No task selected", severity="warning")
            return
        task_id = task.get("id", "?")
        full = get_task_detail(task_id) or task
        self.push_screen(TaskDetailScreen(full))

    def action_resume_task(self) -> None:
        task = self.get_selected_task()
        if task is None:
            self.notify("No task selected", severity="warning")
            return
        if not in_tmux():
            self.notify("Not in tmux", severity="error")
            return
        task_id = task["id"]
        full = get_task_detail(task_id) or task
        self.notify(f"Resuming #{task_id}...")
        open_claude_pane(task_id, full)
        self.set_timer(1.0, self.load_board)

    def action_new_task(self) -> None:
        def on_dismiss(created: bool | None) -> None:
            if created:
                self.notify("Task created!")
                self.load_board()

        self.push_screen(NewTaskScreen(), callback=on_dismiss)

    def action_move_task(self) -> None:
        task = self.get_selected_task()
        if task is None:
            self.notify("No task selected", severity="warning")
            return
        current_status = task.get("status", "backlog")
        current_idx = COLUMNS.index(current_status) if current_status in COLUMNS else 0
        next_idx = (current_idx + 1) % len(COLUMNS)
        next_status = COLUMNS[next_idx]
        move_task(task["id"], next_status)
        self.notify(f"#{task['id']} -> {next_status}")
        self.set_timer(0.3, self.load_board)

    def action_quit_app(self) -> None:
        self._shutting_down = True
        self.exit()

    def action_refresh_board(self) -> None:
        self.load_board()
        self.notify("Refreshed")

    def start_file_watcher(self) -> None:
        self._file_watcher_thread = Thread(target=self._watch_files, daemon=True)
        self._file_watcher_thread.start()

    def _watch_files(self) -> None:
        try:
            for changes in watch(str(TASKS_DIR)):
                if self._shutting_down:
                    break
                self.call_from_thread(self.load_board)
        except Exception:
            pass


def main():
    if in_tmux():
        try:
            app = WorkbenchApp()
            app.run()
        except Exception:
            import traceback
            traceback.print_exc()
            print("\nPress Enter to exit...")
            input()
    else:
        session_name = "workbench"
        subprocess.run(
            ["tmux", "kill-session", "-t", session_name],
            capture_output=True,
        )
        script = os.path.abspath(__file__)
        venv_python = str(BOARD_DIR / ".venv" / "bin" / "python3")
        bash_cmd = f'{venv_python} {script}; echo "\\n[Workbench exited. Press Enter to close.]"; read'
        subprocess.run([
            "tmux", "new-session", "-s", session_name,
            "bash", "-c", bash_cmd,
        ])


if __name__ == "__main__":
    main()
