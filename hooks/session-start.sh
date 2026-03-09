#!/bin/bash
# Hook: SessionStart — stamps session ID + transcript path on the current in-progress task
# Receives JSON payload on stdin from Claude Code

BOARD_DIR="$HOME/claude_work/kanban"
KBMD="kanban-md --dir $BOARD_DIR"

# Read the hook payload
PAYLOAD=$(cat)
SESSION_ID=$(echo "$PAYLOAD" | python3 -c "import sys,json; print(json.load(sys.stdin).get('session_id',''))" 2>/dev/null)
TRANSCRIPT=$(echo "$PAYLOAD" | python3 -c "import sys,json; print(json.load(sys.stdin).get('transcript_path',''))" 2>/dev/null)
CWD=$(echo "$PAYLOAD" | python3 -c "import sys,json; print(json.load(sys.stdin).get('cwd',''))" 2>/dev/null)

# Find first in-progress task
IN_PROGRESS=$($KBMD list --status in-progress --json 2>/dev/null | python3 -c "
import sys,json
tasks = json.load(sys.stdin)
if tasks:
    print(tasks[0]['id'])
" 2>/dev/null)

if [ -n "$IN_PROGRESS" ]; then
    # Find the task file and stamp session metadata into frontmatter
    TASK_FILE=$($KBMD show "$IN_PROGRESS" --json 2>/dev/null | python3 -c "import sys,json; print(json.load(sys.stdin).get('file',''))" 2>/dev/null)

    if [ -n "$TASK_FILE" ] && [ -f "$TASK_FILE" ]; then
        python3 - "$TASK_FILE" "$SESSION_ID" "$TRANSCRIPT" "$CWD" << 'PYEOF'
import re, sys

task_file = sys.argv[1]
session_id = sys.argv[2]
transcript = sys.argv[3]
cwd = sys.argv[4]

with open(task_file, 'r') as f:
    content = f.read()

parts = content.split('---', 2)
if len(parts) >= 3:
    fm = parts[1]
    body = parts[2]

    # Remove old session fields
    fm = re.sub(r'\nsession_id:.*', '', fm)
    fm = re.sub(r'\ntranscript:.*', '', fm)
    fm = re.sub(r'\nproject_dir:.*', '', fm)

    # Add new session fields
    fm = fm.rstrip() + '\n'
    if session_id:
        fm += f'session_id: "{session_id}"\n'
    if transcript:
        fm += f'transcript: "{transcript}"\n'
    if cwd:
        fm += f'project_dir: "{cwd}"\n'

    with open(task_file, 'w') as f:
        f.write('---' + fm + '---' + body)
PYEOF
    fi
fi

exit 0
