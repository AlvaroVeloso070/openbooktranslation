# Case study: language, libraries and engine strategy

*Written December 2026, before any code existed. It records why the project looks the way it does. The decisions themselves live in [ADRs](adr/).*

## Goal

We want a personal, open-source, **local-first** tool that offers **pipelines for translating books**. The engines are **LLMs the user already subscribes to**, starting with Claude. A friendly **web interface** lets the user:
- select a book
- preview it
- change the pipeline settings

The open question was **Python or Go**.

## 1. The key constraint: using a Claude subscription legitimately

The most important finding was not about languages. It was about **how an app may use a Claude subscription**.

From Anthropic's [Legal and compliance](https://code.claude.com/docs/en/legal-and-compliance) page and the [Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview):

- **Not allowed:**
  - third-party developers offering claude.ai login in their own apps
  - routing requests through Free, Pro, Max or Ultra credentials *on behalf of their users*
  - collecting, storing or intermediating claude.ai credentials or session tokens
- **Allowed:** an end user signing in to the **unmodified Claude Code binary** with their own subscription. The advertised plan limits "assume ordinary, individual usage of Claude Code and the Agent SDK".
- The **Claude Agent SDK** is officially available for **Python and TypeScript**. It drives the Claude Code binary. For other languages, the docs say to run the CLI as a subprocess with `claude -p --output-format json` or `stream-json`.
- The policy has moved during 2026. Agent SDK credits were announced, then paused, then replaced by API credits on some plans.

**Consequences for the design** (see [ADR 0002](adr/0002-llm-engines-via-user-owned-cli-no-credentials.md)):
1. The app **never handles credentials**. The user installs `claude` and runs `/login` themselves; the app only invokes the official SDK or CLI and checks that it is available.
2. An **Anthropic API key engine** is a first-class alternative, in case the policy changes or the user prefers metered billing.
3. No "Claude Code" branding. "Powered by Claude" is fine.
4. The same pattern, "a subscription CLI as the engine", extends to other vendors later:
   - OpenAI Codex: `codex exec --json`
   - Gemini CLI: `gemini -p --output-format stream-json`

   So engines are **adapters behind one interface**.

## 2. Python vs Go: what each ecosystem gives us

| Need | Python | Go |
|---|---|---|
| Claude engine (subscription) | **Official `claude-agent-sdk`** (streaming, sessions, hooks, tool control) | No official SDK. Community wrappers only (e.g. ProjAnvil, next-bin, panbanda), or a hand-rolled subprocess |
| Claude engine (API key) | Official `anthropic` | Official `anthropic-sdk-go` |
| Read and write EPUB | `ebooklib` (AGPL), or **`zipfile` + `lxml` directly** | Fragmented: most libraries either read (e.g. simp-lee/epub) or write (go-epub); none mature at edit-and-repack |
| Segment XHTML | `lxml`, `BeautifulSoup`, `selectolax` | `golang.org/x/net/html`, goquery (good) |
| PDF to structured text | `pymupdf4llm` (AGPL, fast), **`docling`** (MIT, rich structure), `marker` (needs a GPU) | Weak: pdfcpu and ledongthuc/pdf extract text without layout |
| DOCX, Markdown, TXT | `python-docx`, `markdown-it-py` | Available, less complete |
| Token counting, language detection | `anthropic` count_tokens, `lingua-py` | Fewer options |
| Local web server | FastAPI + SSE/WebSocket, Uvicorn | `net/http` + `embed` (excellent) |
| Distribution | `uvx openbooktranslation` (needs uv) or PyInstaller | **Single static binary** (Go's strongest point) |
| Prior art | [bilingual_book_maker](https://github.com/yihong0618/bilingual_book_maker), [oomol-lab/epub-translator](https://github.com/oomol-lab/epub-translator), [book-translator](https://github.com/KazKozDev/book-translator): all Python | [HelixTranslate](https://github.com/HelixDevelopment/HelixTranslate) |

### Recommendation: Python 3.12+ with uv

- Python is the only option with an **official Agent SDK**, which is exactly the MVP engine.
- The **document ecosystem** (EPUB, PDF, DOCX) is far stronger in Python. Preserving a book's formatting is where most of the real complexity lives.
- Prior art, including prompts, chunking strategies and bilingual output, is in Python and easy to learn from.
- Go's advantages matter less here:
  - its single binary is largely matched by `uvx`, which installs and runs in one command
  - its concurrency is not the bottleneck, because the LLM's usage limits are

Recorded in [ADR 0001](adr/0001-python-and-uv.md).

## 3. Licensing note

`ebooklib` and `PyMuPDF`/`pymupdf4llm` are **AGPL**. To keep the project under a permissive license (Apache-2.0, [ADR 0006](adr/0006-license-apache-2.md)), we:
- handle EPUB with `zipfile` + `lxml` ([ADR 0003](adr/0003-epub-in-place-xhtml-rewrite-zip-lxml.md)). EPUB is a zip of XHTML files, and rewriting text in place preserves CSS, fonts and images better than rebuilding the book.
- use **`docling`** (MIT) for PDF, as an optional extra.

## 4. Web interface

A local web UI is feasible and preferred. FastAPI serves a statically built SvelteKit app on `127.0.0.1`, and [foliate-js](https://github.com/johnfactotum/foliate-js) renders EPUBs in the browser for preview. See [ADR 0004](adr/0004-frontend-sveltekit-static-foliate-js.md).

## 5. Resulting architecture

See [architecture.md](architecture.md). Execution is planned in [epics](epics/README.md).

## Sources

- Anthropic: [Legal and compliance (Claude Code docs)](https://code.claude.com/docs/en/legal-and-compliance)
- Anthropic: [Agent SDK overview](https://code.claude.com/docs/en/agent-sdk/overview)
- Anthropic: [Run Claude Code headless (`claude -p`)](https://code.claude.com/docs/en/headless)
- OpenAI: [Codex non-interactive mode](https://developers.openai.com/codex/noninteractive)
- Gemini CLI: [Headless mode reference](https://geminicli.com/docs/cli/headless/)
- Community Go wrappers: [ProjAnvil/claude-agent-sdk-golang](https://pkg.go.dev/github.com/ProjAnvil/claude-agent-sdk-golang), [next-bin/claude-agent-sdk-golang](https://github.com/next-bin/claude-agent-sdk-golang), [panbanda/claude-agent-sdk-go](https://github.com/panbanda/claude-agent-sdk-go)
- Go EPUB libraries: [simp-lee/epub](https://pkg.go.dev/github.com/simp-lee/epub), [go-epub](https://pkg.go.dev/github.com/boomhut/go-epub), [raitucarp/epub](https://pkg.go.dev/github.com/raitucarp/epub)
- Python EPUB: [aerkalov/ebooklib](https://github.com/aerkalov/ebooklib) (AGPL)
- PDF tools: [Which PDF tool should you use? (CUHK, 2026)](https://scrp.econ.cuhk.edu.hk/blog/analysis/2026/07/31/pdf-processing), [Docling alternatives (Nutrient)](https://www.nutrient.io/blog/docling-alternatives/)
- Agent SDK plan credits timeline (secondary): [aicatchup.com](https://aicatchup.com/news/claude-agent-sdk-monthly-credit-paid-plans), [digitalapplied.com](https://www.digitalapplied.com/blog/anthropic-claude-credit-overhaul-june-15-2026)
