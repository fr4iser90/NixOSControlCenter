# Round Log — Autonomous Build Loop

Append-only, newest entry first. One entry per round.

Format:

```
## YYYY-MM-DD HH:MM UTC — `<item-id>`
- Change: what was done (files, scope)
- Gate: tests/run-gates.sh → exit 0 / finding (red from unrelated state → staged, not committed)
- Manual test (owner): checklist of things only a human can judge
- Follow-up: new items discovered / deferred with question
```

(no rounds yet — the loop starts after this setup commit)