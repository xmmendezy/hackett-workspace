# Fidelity audit — a changed skill vs its previous version (reusable brief)

Run it with an independent sub-agent (fresh context, read-only) every time a skill's behaviour is changed, and hand it
ONLY the two versions (e.g. `git show <ref>:.claude/skills/<skill>/SKILL.md` saved to a temp file, and the current file)
and this text (never your own conclusions). Replace `<PAIRS>`.

> READ-ONLY audit. Do NOT edit, create or delete files; run only read commands.
>
> A skill (`.claude/skills/<skill>/SKILL.md`) was changed. Requirement: **it must keep doing everything the previous
> version did, with the same automatic actions, the same confirmation gates and the same rules**, except for the
> intended change described below.
> Acceptable differences (do NOT report): the intended change; `AskUserQuestion` for questions; ticket documents live
> in a database (`kdb.py get|put|rev|ls|browse|sync-run`) instead of files; heavy commands go through `safe-run.py`;
> the ticket comes from the session; project lists come from `workspace.py list --present`.
>
> PAIRS: <PAIRS>
> INTENDED CHANGE: <CHANGE>
>
> Read each pair COMPLETELY, then list every place where the new version does LESS, something DIFFERENT or something
> EXTRA, concentrating on: (1) AUTOMATIC ACTIONS (ClickUp status writes, file/doc writes, retries, loops with max
> attempts); (2) CONFIRMATION GATES (same points, no more, no fewer); (3) PROHIBITIONS, GUARDS, LIMITS (git, "never run
> X", serial execution, test scope, language); (4) STEPS (every numbered step and sub-step, IMPORTANT sections,
> pre-existing-errors policies); (5) OUTPUTS (reports, naming); (6) ARGUMENTS/MODES and failure behaviour ("report but
> continue" vs "stop"). Give old file:line and new file:line with the few words that matter, classify each as
> REGRESSION / EXTRA / OK-ADAPTED, and for each REGRESSION or EXTRA the exact text change that restores the old
> behaviour. ≤ 1800 words; finish with the 5 most important REGRESSIONs.

Then VERIFY every finding yourself against the files before changing anything (an auditor can be wrong), fix the
confirmed ones, and tell the user what changed. Standing decisions live in `.agents/docs/design.md`.
