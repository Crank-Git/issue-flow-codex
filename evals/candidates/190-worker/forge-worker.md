# Worker forge lookup

Use the `forge` block in the brief. It names `github` or `gitea` and its owner,
repository, host and interface. Run CLI calls from the worktree. `gh` and `tea` infer the
repository from the checkout. Use the full [forge reference](../../../references/forge.md)
when this page does not name an operation. Stop that action until you read it.

## Read tracker text

Use the trusted reader for issue, PR, comment and review text:

```bash
python3 <pluginRoot>/scripts/trusted_text.py <n> --repo <owner/name> --forge <github|gitea>
```

Copy the forge value from the run configuration. The reader checks the text author and
editors for write access. It returns accepted text only when those checks pass. If it
fails or returns no accepted text, stop the read. Do not use `gh`, `tea`, an API, an MCP
tool or a web page as a fallback. Use `--raw` only before an edit to a maintained body.
It returns the original body only when its author and editors have write access.

## Write bodies

Write each PR body or comment to a file in the worker's scratch directory. Do not put
body text in a command. Backticks can run as shell commands. GitHub accepts
`--body-file <path>`. For Gitea, pass JSON made with `jq --rawfile` to `tea api`.

## Open a draft PR

For `ci: skip`, create a draft targeting the brief's base. For `ci: run`, create a normal
PR. GitHub commands:

```bash
gh pr create --draft --base <base> --head <branch> --title "<title>" --body-file <path>
gh pr create --base <base> --head <branch> --title "<title>" --body-file <path>
```

Use the first command for a draft and the second for a normal PR. On Gitea, write the
request JSON to a file:

```bash
jq -n --rawfile body <path> '{title: "WIP: <title>", head: "<branch>", base: "<base>", body: $body}' > <json>
tea api -X POST /repos/{owner}/{repo}/pulls --data @<json>
```

Remove `WIP: ` for a normal PR. Do not write `Closes #<n>` for a batch member.

## Find an open PR by branch

Check for an open PR before creating one. GitHub:

```bash
gh pr list --head "issue/<n>-<slug>" --state open --json number --jq '.[].number'
```

An empty result means no match. Run the lookup a second time before creating a PR. A
nonzero exit means the lookup failed. Retry once, then stop if it fails again. More than
one result means stop and report every number.

Gitea has no head filter. Request one page at a time, with a literal page number:

```bash
tea api '/repos/{owner}/{repo}/pulls?state=open&limit=50&page=1' | jq -er --arg b 'issue/<n>-<slug>' 'if type == "array" then (length, (.[] | select(.head.ref == $b) | .number)) else error("not a PR list") end'
```

Repeat with `page=2`, `page=3`, and later numbers until a page reports length `0`. The
first line is the page length. Later lines are matching PR numbers. A short page does not
prove that no later page exists. Run the full lookup a second time when no match appears.
Retry a failed call once. Stop if the response is not an array, the retry fails, or more
than one match appears. Do not use `gh pr view <branch>`; it can return a closed PR.

## Keep batch commits out of CI

For `ci: skip`, end every commit message with `[skip ci]` and keep the PR as a draft.
For `ci: run`, use a normal PR and do not add `[skip ci]`. The full forge reference lists
the required commit-message tokens for each forge. Read it before a merge or before a
check depends on a skip token.

## Other routine operations

Use the full forge reference for an operation that this page does not name. In
particular, read it before a status-label change, merge, branch deletion, CI query,
deployment query, or any raw API call.
