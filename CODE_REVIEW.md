# Code review

Notes from reviewing the stacks: code to clean up, with where it is and what to do. One section per item; remove an item when its fix lands.

## `ProjectTriggerRepository.create_triggers` is hard to read

Where: `nexus/api/app/models/project_trigger_repository.py` (from #809, line ~127).

What it does: for one project's watched repository, finds merged pull requests after the project's starting point (merged later, or same second and higher number) that have no trigger for this project yet; skips the ones whose files don't match the watched folder (logs why); creates a trigger for each of the rest, and a race with another writer is settled by the unique constraint (savepoint per trigger). Returns how many it created.

What to change:
- "No trigger yet": use the relationship, `~PullRequest.triggers.any(project_trigger_repository_id=self.id)`, not raw `__table__.c` columns.
- "After the cursor": `sa.tuple_(PullRequest.merged_at, PullRequest.number) > (cursor_at, cursor_number)` instead of the hand-built or/and.
- Move the query into `_pending_pull_requests()`; `create_triggers` keeps only the loop.
