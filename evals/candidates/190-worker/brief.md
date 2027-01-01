# Shared worker brief

Send the same fields to the normal and escalation worker roles:

```text
issue:        #<number> — <title>
branch:       issue/<number>-<slug>
worktree:     <absolute worktree path>
base:         <remote>/<integration branch or dev>
ci:           skip | run
batch:        epic #<n> | batch #<n> | standalone
members:      <count>
crossCheck:   <comment URL> | n/a
remote:       <remote>
forge:        {type, host, owner, repo, interface}
plan:         <issue plan>
conventions:  <test command, lint command, merge style, repository rules>
practices:    <tdd, ddd, e2e, coverage, commit style, docs>
steRule:      <project STE rule path>
qualityRule:  <project quality rule path>
pluginRoot:   <absolute plugin path>
```

Only the escalation role receives escalation details. Add this field only for an
escalation:

```text
escalation: <trigger, reason and checker evidence, or the earlier worker's blocker>
```

Keep `crossCheck` present for every brief. Use `n/a` only for a standalone issue or a
single-member batch. The escalation field is absent from a normal worker brief.
