# Short STE reference

Use the project rule named by `steRule` when it exists. Use this card when the project
has no STE rule. The `## Terms` table in `docs/specs/spec.md` controls project words.
Never use a rejected synonym. Keep exact quotes, evidence, code, paths and identifiers.

For routine prose:

- Write one fact per sentence. Use active voice and present tense.
- Use 20 words or fewer for a procedure sentence. Use 25 words or fewer for a description.
- Put a condition before its action. Use one topic per paragraph.
- Use a list for more than two conditions, parameters or choices.
- Use one project word for each concept. Keep noun groups to three words.
- State why in comments. Do not repeat the code.
- Start a docstring with one sentence that states its result. Then name parameters and failures.
- Name one behavior in a test name.

Before a documentation change, read the full applicable STE standard. Use `steRule` when
it points to the project standard. Otherwise read `references/ste.md`. The full standard
and the Terms table take precedence over this card.
