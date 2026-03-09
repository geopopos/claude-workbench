# Claude Workbench

A kanban board system for managing Claude Code work across sessions. No task context gets lost — sessions auto-pause, transcripts are linked, and resuming a task picks up right where you left off.

Built on [kanban-md](https://github.com/mhoc/kanban-md) (flat-file kanban CLI) with a [Textual](https://textual.textualize.io/) TUI and tmux integration.

## How It Works

```
┌─────────────────────────────────────────────────────────────────┐
│ tmux session                                                    │
│ ┌──────────────┐  ┌──────────────────────────────────────────┐  │
│ │  Workbench   │  │  Claude Code (task #4)                   │  │
│ │  TUI (35%)   │  │  Working on kanban board system...       │  │
│ │              │  │                                          │  │
│ │  BACKLOG     │  ├──────────────────────────────────────────┤  │
│ │  #5 PPL...   │  │  Claude Code (task #7)                   │  │
│ │              │  │  Testing context-mode plugin...          │  │
│ │  IN PROGRESS │  │                                          │  │
│ │ >#4 Kanban.. │  │                                          │  │
│ │  #7 Context. │  │                                          │  │
│ │              │  │                                          │  │
│ │  PAUSED      │  │                                          │  │
│ │  #6 Video..  │  │                                          │  │
│ └──────────────┘  └──────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────┘
```

The workbench runs in a tmux left pane. Press `r` on any task to open Claude Code in a right pane, pre-loaded with that task's context. Multiple Claude sessions can stack vertically.

## Components

### 1. Workbench TUI (`workbench.py`)

A Textual app with a 4-column kanban layout (Backlog, In Progress, Paused, Done).

**Keybindings:**
| Key | Action |
|-----|--------|
| `h/j/k/l` or arrows | Navigate tasks |
| `1-4` | Jump to column |
| `Enter` | Full-screen task detail (scrollable with j/k) |
| `r` | Resume task in Claude Code (opens tmux pane) |
| `m` | Cycle task to next column |
| `n` | New task (shows CLI command) |
| `R` | Refresh board |
| `q` | Quit |

**Auto-refresh:** A file watcher monitors the `tasks/` directory and reloads the board when hooks or CLI commands modify task files.

### 2. Launcher (`workbench.sh`)

Shell script entry point. If already in tmux, runs the TUI directly. If not, creates a new tmux session called `workbench`.

**Install:** Symlink to `~/.local/bin/workbench`:
```bash
ln -sf ~/claude_work/kanban/workbench.sh ~/.local/bin/workbench
chmod +x ~/.local/bin/workbench
```

### 3. Session Hooks

Claude Code hooks (configured in `~/.claude/settings.json`) that automate task lifecycle management.

#### `hooks/session-start.sh`
On every Claude Code session start:
- Finds the first `in-progress` task
- Stamps `session_id`, `transcript` path, and `project_dir` into the task's YAML frontmatter
- This links the session to the task for later resumption

#### `hooks/session-end.sh`
On every Claude Code session end:
- Finds the task matching the current `session_id`
- Moves it from `in-progress` → `paused`
- Appends a timestamped breadcrumb with the transcript path to the task body
- Deduplicates if Claude already saved progress explicitly

### 4. Resume Function (bash)

A `resume` shell function (in `~/.bashrc`) for quick task resumption from the terminal:

```bash
resume 4   # Resumes task #4
```

This:
1. Reads task metadata (title, project dir, transcript path)
2. Moves the task to `in-progress`
3. `cd`s to the task's project directory
4. Launches Claude Code with a pre-built prompt that instructs it to read the task and prior transcript

### 5. Tmux Pane Labels

When resuming via the TUI, each tmux pane gets labeled with the task ID and title using a custom tmux user option (`@task_label`). This survives Claude Code overriding `pane_title`.

The `pane-border-format` is set to display `@task_label` if present, falling back to the default `pane_title`.

## Session Lifecycle

```
Start Session → hook stamps session_id + transcript on in-progress task
     ↓
Work on Task → Claude reads task body, prior transcript, picks up where left off
     ↓
End Session → hook moves task to paused, appends breadcrumb with transcript path
     ↓
Resume Later → `resume <id>` or press `r` in workbench → full context reload
```

## Setup

### Prerequisites
- [kanban-md](https://github.com/mhoc/kanban-md) (`npm i -g kanban-md`)
- Python 3.10+
- tmux
- [Claude Code](https://docs.anthropic.com/en/docs/claude-code)

### Install

```bash
# Clone and set up the venv
cd ~/claude_work/kanban
python3 -m venv .venv
.venv/bin/pip install textual watchfiles pyyaml

# Initialize the board
kanban-md --dir ~/claude_work/kanban init

# Symlink the launcher
ln -sf ~/claude_work/kanban/workbench.sh ~/.local/bin/workbench
chmod +x ~/.local/bin/workbench

# Add to ~/.bashrc
alias board='workbench'
alias kbmd='kanban-md --dir ~/claude_work/kanban'
# + paste the resume() function from this repo
```

### Configure Claude Code Hooks

Add to `~/.claude/settings.json`:

```json
{
  "hooks": {
    "SessionStart": [
      {
        "matcher": "",
        "hooks": [
          {
            "type": "command",
            "command": "/path/to/kanban/hooks/session-start.sh"
          }
        ]
      }
    ],
    "SessionEnd": [
      {
        "matcher": "",
        "hooks": [
          {
            "type": "command",
            "command": "/path/to/kanban/hooks/session-end.sh"
          }
        ]
      }
    ]
  }
}
```

### CLAUDE.md Integration

Add instructions to your project's `CLAUDE.md` so Claude knows how to interact with the board. See the `## Kanban Board` section in the project `CLAUDE.md` for the full template — it covers detecting project tags from `cwd`, listing/resuming tasks, and updating task bodies before finishing work.

## File Structure

```
kanban/
├── workbench.py         # Textual TUI application
├── workbench.sh         # Shell launcher (tmux-aware)
├── hooks/
│   ├── session-start.sh # Stamps session metadata on task
│   └── session-end.sh   # Auto-pauses task, appends breadcrumb
├── config.yml           # kanban-md board configuration
├── tasks/               # Task markdown files (gitignored)
└── .venv/               # Python virtualenv (gitignored)
```
