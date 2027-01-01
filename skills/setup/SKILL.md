---
name: setup
description: Configure Codex for the issue-flow loop. Use when the operator says "$issue-flow:setup". By default, prints the one terminal command that sets up the operator's Codex home once per machine. Per-project mode prints `.codex/` changes for operator application, writes accepted files outside `.codex/`, and checks existing setup.
---

# Setup — configure Codex for the issue-flow loop

A Codex plugin cannot ship roles or a permission profile. The script
`scripts/setup_project.py` writes them. This skill runs the read-only commands and
tells the operator which command to run in a terminal.

## Find the plugin root

The skill catalog gives you the absolute path of this `SKILL.md`. The plugin root is the
directory two levels above it. Call it `<pluginRoot>`. The script is
`<pluginRoot>/scripts/setup_project.py`.

## User-level mode (default)

Use this mode unless the operator asks for per-project setup. The operator runs it once
per machine, and again after each plugin update.

1. Run `python3 <pluginRoot>/scripts/setup_project.py plan --user`. The command writes
   nothing. It prints one unified diff for each file that setup changes in the Codex
   home, or the line `no changes`.
2. Show the operator the full diff of each file. Do not summarize a diff.
3. If the plan prints `no changes`, tell the operator that Codex is set up. Go to step 5.
4. Give the operator this command, with `<pluginRoot>` replaced by the absolute path:
   `python3 <pluginRoot>/scripts/setup_project.py apply --user`.
   Tell the operator to run it in a terminal, outside Codex. The Codex sandbox cannot
   write the Codex home. If the command prints a diff and exits 1, a file differs from
   the plugin copy. The last line names the `--accept` arguments that replace it.
5. End with a message that lists the next steps:
   - Run `/hooks` and trust the issue-flow hooks. Codex skips plugin hooks that the operator has not trusted.
   - In each project, start Codex with `codex -p issue-flow -a never`.
   - Then run `$issue-flow:project-planner` or another issue-flow skill.

The command writes `issue-flow.config.toml` and the role files in `agents/` in
`$CODEX_HOME`, or in `~/.codex` when `CODEX_HOME` is not set. It never writes
`config.toml` and never sets `approval_policy`. The profile applies only to a session
that starts with `-p issue-flow`. Setup adds `model = "gpt-6.2-sol"` and
`model_reasoning_effort = "medium"` only when each key is absent.
Keep any explicit PM choice. For one session, the operator can pass `-m` and `-c model_reasoning_effort=...` at launch.

To check the user-level setup, run
`python3 <pluginRoot>/scripts/setup_project.py check --user` and show the output. Each
file is `ok`, `missing`, or `stale`. Exit code 1 means a file is `missing` or `stale`.

## Per-project mode

Use this mode only when the operator asks for setup in one project. It sets the thread
limit and the models from the project's run configuration. The user-level mode uses the
default concurrency of 3, so its thread limit is 7.

1. Take the project directory from the operator. If the operator names none, use the
   current directory. Call it `<project>`.
2. Run `python3 <pluginRoot>/scripts/setup_project.py plan --project <project>`.
   The command writes nothing. It prints one unified diff for each file that setup
   changes, or the line `no changes`.
3. If the plan prints `no changes`, tell the operator that the project is set up. Go to step 8.
4. Show the operator the full diff of each file. Do not summarize a diff. If the output
   starts with a `note:` line, repeat it: it says that the config block keeps its
   `default_permissions` line.
5. Ask the operator about `default_permissions = "issue_flow"` as its own question.
   The line makes `issue_flow` the permission profile of every Codex session in the
   project, not only of the loop. Add `--with-default-permissions` to the `plan` and
   `apply` commands only if the operator says yes. If the operator rejects a line that
   the file already holds, add `--without-default-permissions` instead. With neither
   flag, a line that the file holds stays. If you add a flag, run `plan` again and
   show the new diff of `.codex/config.toml`.
6. Ask about each file, one question per file, in plain text. Name the path as the plan
   shows it, for example `.codex/agents/issue-worker.toml`, `.codex/config.toml`, or
   `.gitignore`, and ask whether the operator will apply the change. Then end your turn
   and wait for the answers. Codex has no question tool in default mode. The operator
   answers in the next message. Accept a file only when the operator accepts its diff.
7. Run `python3 <pluginRoot>/scripts/setup_project.py apply --project <project> --accept <file>...`
   for accepted files outside `.codex/` only. Keep the default-permissions flag from
   step 5. The operator applies accepted `.codex/` changes outside Codex because the
   session keeps `.codex/` read-only. Skip the command when no other file is accepted.
8. End with a message that lists the next steps:
   - Apply accepted `.codex/` changes outside Codex.
   - Start a new `codex` session after applying `.codex/config.toml`. Codex reads the
     profile at session start.
   - Run `/hooks` and trust the issue-flow hooks. Codex skips plugin hooks that the operator has not trusted.
   - Start another `codex` session to load the trusted plugin hooks.

### Per-project check

When the operator asks to check the project setup, run
`python3 <pluginRoot>/scripts/setup_project.py check --project <project>` and show the
output. The command writes nothing. Each item is `ok`, `missing`, or `stale`. A role
file is `stale` when it differs from the plugin copy with the configured model and effort. The `hooks` item is always
`unknown`: tell the operator to run `/hooks` to see the trust state. Exit code 1 means
an item is `missing` or `stale`. Offer to run the setup procedure to repair it.

## Rules

- The block in `.codex/config.toml` sits between the lines `# issue-flow:begin` and
  `# issue-flow:end`. The script changes no text outside those lines.
- The thread limit is the run concurrency plus 4. The script reads the concurrency from
  `<project>/.issue-flow.json` and uses 3 when the file has none.
- Setup reads `.issue-flow.codex.json` in the Codex home for user setup or the project root for project setup.
  Use `workerModel` and `workerEffort` for workers. Use `escalationModel` and `escalationEffort` for escalations.
  Use `helperModel` for helper roles. A missing key keeps the role default.
  For planning explorers, the skills read `explorerModel` and `explorerEffort` from the project file at spawn time.
- If the operator changes concurrency, rerun `plan` and show its full diff. Ask about
  `.codex/config.toml` only, then apply only that file with `--accept .codex/config.toml`.
- A rerun of `apply` keeps a `default_permissions` line that the block holds, unless
  the operator rejects it.
- If the script exits with an error, show the operator the message. Do not edit the files by hand.
