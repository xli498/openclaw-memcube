#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WS="$ROOT/fixtures/demo-workspace"
run() { OPENCLAW_WORKSPACE="$WS" python3 "$ROOT/scripts/memctl.py" "$@"; }
run search "代理" | grep -q "受控代理配置"
run check "受控代理配置" | grep -q "相似度"
run list | grep -q "受控代理配置"
run stats | grep -q "总记忆条目"
run evolve-dry-run | grep -q "daily notes"
run evolve | grep -Eq "重复出现|未发现"

# Formal L3 entries must be listed independently rather than being consumed
# by the preceding L2 body.
TMP_WS="$(mktemp -d)"
trap 'rm -rf "$TMP_WS"' EXIT
mkdir -p "$TMP_WS/memory"
cat > "$TMP_WS/MEMORY.md" <<'EOF'
## Parent
Parent body
### [tag] Child One
Child body one
### [tag] Child Two
Child body two
EOF
OPENCLAW_WORKSPACE="$TMP_WS" python3 "$ROOT/scripts/memctl.py" list | grep -q "Child One"
OPENCLAW_WORKSPACE="$TMP_WS" python3 "$ROOT/scripts/memctl.py" list | grep -q "Child Two"
OPENCLAW_WORKSPACE="$TMP_WS" python3 "$ROOT/scripts/memctl.py" stats | grep -q "总记忆条目:     3"
# A ## parent entry's body must stop at the following ### child entry;
# otherwise the child's body is swallowed and search over-matches.
OPENCLAW_WORKSPACE="$TMP_WS" python3 "$ROOT/scripts/memctl.py" search "Child body one" | grep -q "找到 1 条匹配"
# Empty / whitespace-only search and check arguments must be rejected instead
# of reporting false matches for every entry.
! OPENCLAW_WORKSPACE="$TMP_WS" python3 "$ROOT/scripts/memctl.py" search "" > /dev/null 2>&1
MSG="$(OPENCLAW_WORKSPACE="$TMP_WS" python3 "$ROOT/scripts/memctl.py" check "" 2>&1 || true)"
echo "$MSG" | grep -q "非空参数"
# A non-UTF-8 MEMORY.md must degrade gracefully instead of crashing.
printf '## Bad\n\xff\xfe\n' > "$TMP_WS/MEMORY.md"
OPENCLAW_WORKSPACE="$TMP_WS" python3 "$ROOT/scripts/memctl.py" list 2>/dev/null | grep -q "暂无"
# Exact titles must reach the documented duplicate threshold; archived entries
# must not inflate active counts, and metadata values may contain @ characters.
cat > "$TMP_WS/MEMORY.md" <<'EOF'
### [tag] Exact title <!-- @status archived @source user@example.com -->
Archived body
EOF
OPENCLAW_WORKSPACE="$TMP_WS" python3 "$ROOT/scripts/memctl.py" check "Exact title" | grep -q "高度相似（>70%）"
OPENCLAW_WORKSPACE="$TMP_WS" python3 "$ROOT/scripts/memctl.py" list | grep -q "活跃: 0"
OPENCLAW_WORKSPACE="$TMP_WS" python3 "$ROOT/scripts/memctl.py" list | grep -q "归档: 1"
# Code examples are searchable body text, never standalone memories.
cat > "$TMP_WS/MEMORY.md" <<'EOF'
## Real
````markdown
### Fake
```
## Still code
````
  ~~~
# Example
## Another fake
  ~~~
After sample
# Section
Outside memory
### [tag] Next <!-- @status archived -->
Last body
EOF
WS="$TMP_WS"
run stats | grep -q "总记忆条目:     2"
run search "Still code" | grep -q "Real"
run search "After sample" | grep -q "Real"
run list | grep -q "归档: 1"
run search "Outside memory" | grep -q "未找到"
# Audit must return line numbers, without leaking titles, bodies, tags or sources.
cat > "$TMP_WS/MEMORY.md" <<'EOF'
# Notes
## Private-title <!-- @source private@example.org @created 2026-02-01 @confidence verified -->
Private-body
### PRIVATE-TITLE <!-- @updated 2026-02-29 -->
## Old <!-- @status archived -->
## Healthy <!-- @source user @confidence verified @updated 2026-03-02 -->
Content
EOF
cp "$TMP_WS/MEMORY.md" "$TMP_WS/original"
run audit --as-of 2026-03-03 --days 30 --json > "$TMP_WS/report"
python3 - "$TMP_WS/report" <<'CHECK'
import json
import sys
from pathlib import Path

output = Path(sys.argv[1]).read_text()
assert "private" not in output.lower()
report = json.loads(output)
assert (report["checked"], report["excluded"]) == (3, 1)
first, second = report["findings"]
assert first == {"line": 2, "issues": ["duplicate_title", "review_due"]}
assert second["line"] == 4 and "invalid_date" in second["issues"]
CHECK
rc=0
run audit --strict > /dev/null || rc=$?
test "$rc" -eq 1
cmp "$TMP_WS/MEMORY.md" "$TMP_WS/original"
WS="$TMP_WS/no-such-dir"
rc=0
run audit --json > "$TMP_WS/error" || rc=$?
test "$rc" -eq 2
grep -q memory_unreadable "$TMP_WS/error"
echo "memctl fixture tests passed"

# External candidate handoff must be read-only, including on failure.
printf '## NEVER_ECHO_ME\nprivate body\n' > "$TMP_WS/MEMORY.md"
cp "$TMP_WS/MEMORY.md" "$TMP_WS/before.md"
review() { OPENCLAW_WORKSPACE="$TMP_WS" python3 "$ROOT/scripts/memctl.py" review "$TMP_WS/input.json"; }
cat > "$TMP_WS/input.json" <<'EOF'
{"source":"task:example001","level":"L1","status":"pending_review","roles":["plan","review"],"completed_at":"2025-01-01T00:00:00.000Z","summary":"","confidence":null,"expires_at":null}
EOF
status=0
report="$(review)" || status=$?
test "$status" -eq 1
grep -q 'missing_summary' <<<"$report"
sed -i 's/"summary":""/"summary":"NEVER_ECHO_ME"/;s/"confidence":null/"confidence":0.8/;s/"expires_at":null/"expires_at":"2099-01-01"/' "$TMP_WS/input.json"
status=0
report="$(review)" || status=$?
test "$status" -eq 1
grep -q 'possible_duplicate' <<<"$report"
! grep -q 'NEVER_ECHO_ME\|private body\|example001' <<<"$report"
sed -i 's/NEVER_ECHO_ME/全新示例/' "$TMP_WS/input.json"
review | grep -q '"requires_human_review": true'
sed -i 's/0.8/true/' "$TMP_WS/input.json"
status=0
review 2>/dev/null || status=$?
test "$status" -eq 2
cmp "$TMP_WS/MEMORY.md" "$TMP_WS/before.md"

# Explicit semantics, legacy compatibility and distinct task evidence.
WS="$TMP_WS"
cat > "$WS/MEMORY.md" <<'EOF'
# Section
### old-style
Example
## topic <!-- @level L1 @scope project:a @source_task task:a @confidence verified -->
Example
### topic <!-- @level L1 @scope project:a @source_task task:a @confidence verified -->
Example
### topic <!-- @level L1 @scope project:b @source_task task:b @confidence verified -->
Example
### topic <!-- @level L1 @scope project:a @source_task task:c @confidence verified -->
Example
## skill <!-- @level L3 -->
Example
EOF
run search skill | grep -Fq '[L3] skill'
run list | grep -Fq '[L2]'
run stats | grep -Fq 'L1 条目: 4'
run audit --json | python3 -c 'import json,sys;assert json.load(sys.stdin)["levels"]=={"L1":4,"L2":1,"L3":1,"unknown":0}'
run evolve --tasks | python3 -c 'import json,sys; assert json.load(sys.stdin)["candidates"]==[{"level":"L1","tasks":2,"lines":[4,10]}]'
sed -i 's/"confidence":true/"confidence":"verified"/' "$TMP_WS/input.json"
review | grep -q 'requires_human_review'
mkdir -p "$WS/memory"
echo "repeated repeated" > "$WS/memory/2099-01-01.md"
! run evolve | grep -q "'repeated'"
echo repeated > "$WS/memory/2099-01-02.md"
run evolve | grep -q "'repeated'"
