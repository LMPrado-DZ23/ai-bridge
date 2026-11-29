# Agent orchestration preview

This optional Python module preserves the existing proxy and desktop app.

```python
from ai_bridge.agents import discover, delegate
print(discover())
# Only after reviewing the destination and repository:
# delegate("codex", "Review the project", "/path/to/repo", consent=True)
```

The runner uses a detached Git worktree at committed HEAD, excluding uncommitted changes. It leaves the worktree for inspection; remove it with git worktree remove after reviewing changes. No automatic merge. Worktrees are not a security sandbox. Agents may access other files or network according to their own permissions. Do not use with untrusted agents or sensitive repositories. Output may contain secrets; do not publish it without review.

CLI arguments are experimental and not yet validated against installed versions. Windows batch wrappers are rejected. Timeout does not guarantee descendant termination. MCP, durable jobs, consensus, desktop integration, native plugins, installation and live provider tests remain pending.
