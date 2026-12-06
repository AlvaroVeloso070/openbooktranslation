# ADR 0015: The web UI in English, Portuguese and Spanish

- **Status:** Accepted
- **Date:** 2026-12-06

## Context

Until now every string of the web UI was English, written inline in the components ("UI i18n comes later" in E06, E13 and E15). Many of the people who translate books into Portuguese or Spanish read those languages more comfortably than English, and the user asked for the interface in Portuguese and Spanish, chosen on the first start and changeable in the settings.

The UI is a static React app (ADR 0009) that ships inside the Python package and works offline. It has about a thousand strings, some with numbers or names in them, and some built outside React (toasts, stores, formatting helpers, exported label tables).

## Decision

1. **Three languages: English, Portuguese (Brazil) and Spanish.** Portuguese uses Brazilian spelling and "você"; Spanish is neutral and uses "tú". English is the reference language.
2. **Typed message catalogs, no i18n library.** `web/src/i18n/messages/` has one namespace per screen or area (`common`, `shell`, `lib`, `settings`, `onboarding`, `library`, `book`, `export`, `translate`, `review`, `preview`). Each file is `defineMessages({ en, pt, es })`: `pt` and `es` must have the same keys and value types as `en`, so a missing or misspelt translation fails `tsc`. Values are strings, or functions for text with numbers or names (plurals are written in the function). A unit test also checks that the three trees have the same shape and no empty text.
3. **Reading the text.** Components call `useT()`, which returns the whole tree for the current language and re-renders them when it changes. Code outside React calls `getT()` when it runs (never at module load). Exported lookup tables other modules index (`BOOK_FORMAT_LABEL`, `CHECK_LABELS`, `HEALTH_TEXT`…) keep their names and types through `localized(...)`, a proxy that reads the current language on each access. Dates, numbers and language names (`Intl.DisplayNames`) are formatted in the interface language (`intlLocale()`: `en`, `pt-BR`, `es`), and `<html lang>` follows it.
4. **The language is kept in the browser** (`localStorage`, key `obt.locale`), like the appearance: it is a preference of the person at this browser, not of the library, and the server never needs it. Until the user picks one it follows the browser's languages (`pt-*` → Portuguese, `es-*` → Spanish, else English).
5. **Where it is chosen:** on the setup assistant's welcome step (the first start, E15-6), which changes the whole UI at once, and in **Settings → Appearance → Interface language**. Each language is named in itself (English, Português, Español).
6. **What stays English:** the CLI, the logs, and text the server writes (API error messages and hints, engine statuses and messages). The prompts and the books' languages are unrelated to the interface language.

## Consequences

- New UI text goes into a catalog in all three languages in the same change (`CLAUDE.md`). Component tests keep reading English (the test helpers reset the language to English); each screen has a test that renders it in Portuguese or Spanish.
- Adding a language is adding a key to `LOCALES` and one block per namespace; `tsc` lists every missing string.
- Server messages appear in English inside a Portuguese or Spanish UI until the API can return translated messages (a later change: error codes are already stable, so the UI could map them).

## Alternatives considered

- **react-i18next / FormatJS (ICU messages).** Mature, with ICU plurals and lazy-loaded JSON catalogs. Rejected for now: string keys are not checked by `tsc` without code generation, and three bundled languages do not need lazy loading. The catalogs are plain objects, so moving to a library later is mechanical.
- **Storing the language in `settings.yaml`.** It would follow the library across browsers, but it would need an API change and a round trip before the first paint; the appearance already sets the precedent of browser-local preferences.
