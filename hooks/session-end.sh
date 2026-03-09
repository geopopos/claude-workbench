#!/bin/bash
# Hook: SessionEnd — auto-pauses the current in-progress task and saves transcript path
# Receives JSON payload on stdin from Claude Code

BOARD_DIR="$HOME/claude_work/kanban"
KBMD="kanban-md --dir $BOARD_DIR"

# Read the hook payload
PAYLOAD=$(cat)
SESSION_ID=$(echo "$PAYLOAD" | python3 -c "import sys,json; print(json.load(sys.stdin).get('session_id',''))" 2>/dev/null)
TRANSCRIPT=$(echo "$PAYLOAD" | python3 -c "import sys,json; print(json.load(sys.stdin).get('transcript_path',''))" 2>/dev/null)

# Find task that has this session_id in its frontmatter
TASK_ID=""
TASK_FILE=""
for f in "$BOARD_DIR"/tasks/*.md; do
    [ -f "$f" ] || continue
    if grep -q "session_id: \"$SESSION_ID\"" "$f" 2>/dev/null; then
        TASK_ID=$(python3 -c "
import re, sys
with open(sys.argv[1]) as fh:
    content = fh.read()
m = re.search(r'^id:\s*(\d+)', content, re.MULTILINE)
if m: print(m.group(1))
" "$f" 2>/dev/null)
        TASK_FILE="$f"
        break
    fi
done

# If we found a matching task that's in-progress, move it to paused
if [ -n "$TASK_ID" ]; then
    CURRENT_STATUS=$($KBMD show "$TASK_ID" --json 2>/dev/null | python3 -c "import sys,json; print(json.load(sys.stdin).get('status',''))" 2>/dev/null)
    if [ "$CURRENT_STATUS" = "in-progress" ]; then
        $KBMD move "$TASK_ID" paused 2>/dev/null

        # Update transcript path and append session breadcrumb to body
        if [ -n "$TASK_FILE" ] && [ -n "$TRANSCRIPT" ]; then
            python3 - "$TASK_FILE" "$TRANSCRIPT" << 'PYEOF'
import re, sys
from datetime import datetime

task_file = sys.argv[1]
transcript = sys.argv[2]

with open(task_file, 'r') as f:
    content = f.read()

parts = content.split('---', 2)
if len(parts) >= 3:
    fm = parts[1]
    body = parts[2]
    fm = re.sub(r'\ntranscript:.*', f'\ntranscript: "{transcript}"', fm)

    # Append a session breadcrumb if Claude didn't explicitly save progress
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    breadcrumb = f"\n\n---\n_Last session: {timestamp} | Transcript: `{transcript}`_"

    # Only append if body doesn't already end with this transcript path
    if transcript not in body[-300:]:
        body = body.rstrip() + breadcrumb + "\n"

    with open(task_file, 'w') as f:
        f.write('---' + fm + '---' + body)
PYEOF
        fi
    fi
fi

exit 0
