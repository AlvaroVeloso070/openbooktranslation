# ADR 0020: The review answers with checked span edits, and the analysis and the review can each use their own engine

- **Status:** Accepted
- **Date:** 2026-12-14

## Context

Two evaluations on six sample books (about 25,000 characters each) found the same thing: the LLM review corrected almost nothing. Only 2 of the 42 QA findings were real errors, so a review that read only the flagged paragraphs had little to correct.

A review of every paragraph was tried next. It asked the model to return each paragraph rewritten. With a small local model, that version made 24 paragraphs better and 15 worse:

- rewording without a reason;
- words of the source language brought back into the translation;
- glossary forms forced where they do not agree with the sentence;
- thoughts turned into speech.

The glossary and the review decide much of the quality of a translation, yet they are a small share of the tokens of a job. A stronger model for those two stages is therefore cheap, while the translation itself may run on a local model.

## Decision

1. **The LLM review answers with span edits, and each edit is checked before it is applied.**
   - For each paragraph the reviewer returns edits `{quote, fix, category, severity, reason}`, and false alarms `{check, reason}` for QA findings it considers fine. It does not return a rewritten paragraph.
   - An edit applies only when `quote` occurs exactly once in the current translation. Otherwise it is refused (`no_quote`, `not_found` or `ambiguous`).
   - A guard refuses an edit that breaks the placeholders, that brings back a word of the source paragraph the translation did not have (glossary renderings excepted), or that adds a deterministic QA finding the paragraph did not have. An edit that changes nothing is refused too.
   - A paragraph reported with an omission or left untranslated, and whose edits of those categories could not be applied, is translated again on its own, with the reviewer's reason as a note. The new translation replaces the old one only when it adds no deterministic finding. A failed retranslation leaves the paragraph as it was.
   - The paragraph stays `done` throughout. Only a paragraph still `done` with the text that was sent can be changed.
   - Each revision records its category, severity and reason.
   - The `quality` preset reviews every paragraph (`llm_scope: all`).

2. **Each stage can name its own engine and model.** `stages.analyze.engine` and `stages.review.engine` take `{id, model, effort}`. Both are optional: when unset, the translation engine is used. The analysis engine also writes the title suggestion. The repair by retranslation always uses the translation engine.

## Consequences

- Rewording without a reason cannot happen: every change is an edit with a category, a severity and a reason, and the guards refuse changes that bring back source words or break placeholders.
- The reviewer's answers are short, since it returns only the parts that are wrong.
- A reviewer that mistypes its quotes changes nothing. The refused edits are counted in `edits_rejected`, and the paragraph keeps its text.
- Reviewing every paragraph costs about one more read of the book in input tokens.
- A job may now hold up to three engines (translation, analysis, review). A rate limit or a sign-in problem of any of them pauses the job, as for the translation engine.
- Each engine still authenticates on its own. The rules of [ADR 0002](0002-llm-engines-via-user-owned-cli-no-credentials.md) are unchanged: no credential is read, copied or stored by the app.

## Alternatives considered

- **Full rewrites with more guards**: the rewrites themselves were the problem (rewording, glossary forms forced against agreement), and each new guard would only refuse part of them.
- **Review only the paragraphs flagged by QA**: this was the first evaluation's result. Only 2 of 42 findings were real errors, so it corrected almost nothing.
- **A dictionary check for words left in the original**: postponed. It needs dictionaries, and their licences need an ADR of their own. The review now reads every paragraph, and the evaluation harness measures how many of these words it catches (see [E18](../epics/E18-quality-pipeline-v2.md)).
