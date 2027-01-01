# The JARVIS guide

[← Back to the front page](../README.md)

> This guide grew version by version, so some details are older than the app. In JARVIS, `/help` and the Tools page always list the current commands.

**Just say it. JARVIS does it.** A desktop AI assistant with chat, image
generation, a design page, voice, and an addon system.

**Runs without paying for anything.** Images generate with no account at all.
Chat and speech-to-text need one free API key — a free account, no card.

## Setup

1. Download [JARVIS-Setup.exe](https://github.com/jarvissystem20324/jarvis/releases/latest/download/JARVIS-Setup.exe) and open it. It works on Windows 10 and 11 and needs no administrator rights.
2. Paste a free API key when it asks. You can add or change keys any time in Settings.

Add **at least two** keys: providers rate limit, run out of credit and retire models without warning, and a second key is what keeps JARVIS answering when one of those happens.

| Provider | Get a key | Free? |
| --- | --- | --- |
| Google Gemini | <https://aistudio.google.com/apikey> | Yes — best quality, sees images |
| Groq | <https://console.groq.com/keys> | Yes — fastest, also does speech-to-text |
| Inception Mercury | <https://platform.inceptionlabs.ai> | Yes — 100M free tokens, ~1s replies |
| NVIDIA NIM | <https://build.nvidia.com> | Yes — fast; also makes the images (FLUX) |
| OpenRouter | <https://openrouter.ai/keys> | Yes — 200/day, and can't be broken by a retired model |

## What each part costs

| Capability | Free option | Needs a key? |
| --- | --- | --- |
| **Images** | FLUX.1-dev on NVIDIA, else Pollinations | Better with the NVIDIA key; works with none |
| **Chat** | Gemini, Groq, Mistral or Cloudflare free tier | A free key |
| **Speech out** | Microsoft's neural voices; the Windows voice offline and in Privacy mode | No |
| **Speech in** | Groq Whisper or Mistral Voxtral | A free key |

Set `JARVIS_PROVIDER` to pin one backend, or leave it `auto` to try each in
turn — Gemini, Groq, Inception, NVIDIA, Mistral, Cloudflare Workers AI,
OpenRouter, then OpenAI: free before paid, always. Mistral answers with
Ministral 14B (it also sees images and transcribes speech); Cloudflare with
GPT-OSS 120B and Llama 4 Scout for images, and needs `CLOUDFLARE_ACCOUNT_ID`
beside its token. A key that gets rejected or runs out of credit is dropped for the
session and the next provider takes over, so one dead key doesn't take the app
down.

### Opt-in providers

Some providers are known to JARVIS but never tried unless you say so, because
a provider that takes 90 seconds to fail adds those 90 seconds to every
failover. Blueminds is one: a third-party relay that resells other companies'
models, so your prompts pass through its servers too. When tested on 24
September 2026 its key was accepted but every model timed out at its gateway,
and two answered "end of life". `/bench` measures it under *opt-in*, so you can
see when it recovers; then promote it with:

```
JARVIS_EXTRA_PROVIDERS=blueminds
```

LLMsRelay is another: a paid relay for Anthropic's Claude, set with
`LLMSRELAY_API_KEY`. It is opt-in because Claude Opus is billed per token,
and ordinary chat doesn't need it.

The coding agent uses it. Since 10.0.2 `/agent`, `/fix` and `/testgen` ask
LLMsRelay for **Claude Opus 4.6** (`claude-opus-4.6`) first. Without the key,
or if Opus refuses or stays silent, the agent says so in its plan and the
mode's models do the work. Change or remove it in Settings, or with
`JARVIS_AGENT_MODEL=provider:model` (`mode` means none of its own). Your
project's code goes to whichever model does the work, and through LLMsRelay's
servers as well as Anthropic's when it is Opus.

OpenAI still works and is still the best quality, but it is now strictly
optional. `JARVIS_IMAGE_PROVIDER=auto` deliberately means *free*: having an
OpenAI key on file isn't consent to bill it for every image. Set it to `openai`
to opt in.

### A note on Pollinations

Its image API is genuinely free and needs no account. Its free **text** tier,
as of August 2026, returns `402 Payment Required` for anything longer than a
trivial prompt, so it can't drive the chat — which is why chat needs one of the
free keys above. `JARVIS_PROVIDER=pollinations` still pins it if you want it.

## Just say it

Things with an exact answer on this PC are done here rather than described
by a model — and never mistaken for chat ("what is the volume of a sphere"
still goes to the AI):

| Say | Does | Command |
| --- | --- | --- |
| pause music · next song · volume 30 · mute | Presses the media keys | `/media`, `/volume` |
| open spotify · open downloads | Launches it from the Start menu | `/app` |
| find my CV pdf from last month · open 2 | Searches your own folders by name, type and date | `/locate` |
| why is my PC slow | CPU, memory, disk, battery, the programs responsible — explained | `/pc` |
| remind me in 20 minutes to call Ata | A reminder with a notification | `/remind`, `/reminders` |
| timer 10 minutes tea · alarm 7:30 | Timers and alarms that ring | `/timer`, `/alarm`, `/timers` |
| weather tomorrow in Istanbul | Open-Meteo, no key | `/weather`, `/weather city <name>` |
| note: buy milk | Quick notes, kept sealed | `/note`, `/notes` |
| make this 800px wide as a JPG | Image tools on the last image | `/img` |
| read that out loud | Reads an answer, a file or a page in the natural voice | `/readaloud` |
| 15% of 240 · 100 usd to try · 5 miles to km | Worked out exactly — live ECB rates for currency | `/calc` |
| what time is it in Tokyo · 3pm Istanbul in London | World clock and time-zone conversion | `/clock` |
| good morning | Weather, today's reminders, notes, real headlines | `/briefing [at 8:00]` |
| copy text from the screen | Drag a box; Windows reads it offline, onto your clipboard | `/ocr` |
| tidy up my downloads | Sorts files into folders — plan first, one-step undo | `/tidy` |
| what's in this picture? | Asks a vision model about the last image | `/look` |
| generate a password | Straight to the clipboard; never shown, saved or sent | `/password` |
| make a qr code for … · start the stopwatch | QR codes, a stopwatch | `/qr`, `/stopwatch` |

Reminders, timers and alarms fire only while JARVIS is open; anything that
came due while it was closed is shown as missed on the next start.

**Every other command, in plain words (10.5.2).** Ask for something to be
done ("plan a 5-day trip to Rome on 20,000 TL", "make me a worksheet on
fractions", "1500 liraya yüzde 20 kdv ekle") and JARVIS runs the matching
command, showing which one: `↪ /tripbudget Rome | 5 | 1 | 20000 TL`. A command
name that isn't an ordinary word ("kdv 1000") runs straight away. Otherwise a
short list of likely commands is picked on this PC and a fast free model
(Gemini 3.5 Flash-Lite and Groq, whichever answers first) chooses one, or
none, in which case the message goes to the chat as usual. Questions, "make
it shorter"-style follow-ups and messages holding a key or password never go
to the chooser. Commands that send, delete, install, print or control a
device still need their `/`. `/autocommands off` switches it off.

**Quick ask:** **Ctrl+Alt+Space** anywhere opens a small box on top of
whatever you are doing; the answer appears there and is kept in the chat.

**Dictation:** hold **Ctrl+Alt+D** anywhere — Word, Discord, a browser —
speak, let go, and the words are typed where your cursor is.

## Documents, data and translation

| Command | Description |
| --- | --- |
| `/makedoc <what>` | Writes it as a Word document **and** a PDF. `/docx`, `/pdf` for one; `/makedoc revise: <change>` edits the last |
| `/data <file.csv\|xlsx>` | Open a spreadsheet, then `/data <question>` or `/data chart <what>` — exact numbers, worked out here over every row |
| `/read <url> [question]` | Read a web page; follow-up questions keep it open |
| `/t <name> <text>` | Prompt templates — `/t email-reply`, `/t fix-grammar`, `/t save <name> <prompt>` |
| `/translate <language>` | Live translation: everything you type or say is translated and spoken; `/translate off` |

`/data` never lets the model compute or run code. It sees column names and
six sample rows, answers with a small query, and JARVIS runs that query
itself — so a sum is a sum, not an estimate.

## What's new in 17.0

- **Live interpreter:** `/interpreter` opens a full-screen window. Hold Space (or the button) and speak Turkish or
  English; the other language appears large and is read out. V switches the voice off, Esc closes it.
- **Jobs from the phone, said or photographed:** on the phone's "Do it on my PC" screen, tap the microphone to say a
  job, or add up to 3 photos. Words like "table" or "slides" decide what the photos become; without them it's a Word
  document. What can't be read is marked `[unreadable]`. JARVIS on both the phone and the PC must be 17.0 or newer.
- **Deep Dive:** `/deepdive <question>` reads up to 18 web pages and writes a long report with numbered sources, in Word
  and PDF. It's for JARVIS Pro accounts, 2 a day. JARVIS 2.5 Lite plans it and writes the conclusion; when its free GPU
  time is used up, the free models do those steps too, and the report says so.

## What's new in 10.0 — 282 features, all of them in the window

- **Every command is in the window.** The Tools page has a tile and a form for each command; Ctrl+K jumps to any page or tool; suggestions appear under the chat box. (Clear chat moved to Ctrl+Shift+K.)
- **New pages:**
  - Home, Today, Calendar, Notes, Inbox, Memory;
  - Coding (an IDE: file tree, editor, run, terminal and the agent), Documents, Study;
  - PC, Security, Antivirus (Microsoft Defender's engine), Automations, Voice;
  - Media, Music, Creator, Gaming, Arcade;
  - Everyday, Health, Money, Travel, Map, Türkiye, Phone.
- **Design page 2.0:**
  - charts with an editable data table; a pen; pattern fills; text outlines, shadows and curved text;
  - select several things (Shift+click or a box), group, align; rulers and guides with snapping;
  - ▶ Show presents full screen with transitions and entrance animations, or with a presenter view
    (notes, the next slide, a timer); both carry over to PowerPoint;
  - AI rewrite, find and replace, spell check (Windows' own checker, Turkish too), white-background removal,
    an emoji picker;
  - slides from an Excel table, a PDF's pages, a design from a photo of a sketch;
  - templates for CVs, book covers, event tickets, infographics, Instagram carousels and calendar pages.
  - From the chat: `/slideshow`, `/excelslides`, `/pdfdesign`, `/sketch`, `/cvdesign`, `/bookcover`,
    `/ticket`, `/infographic`, `/carousel`, `/calendarpage`, `/spellcheck`, `/removebg`.
- **Look and feel:**
  - HUD and red-and-gold themes, accent colour, chat styles, a floating orb, a status bar, corner notifications;
  - Ctrl+Alt+R works on selected text in any app; hold Ctrl+Alt+V to talk to JARVIS from any app.

## What's new in 9.0 — the Design page

**🖌 Design** in the sidebar is a design editor for slides, YouTube
thumbnails, posters and flyers, logos, greeting cards, restaurant menus,
wedding invitations, stickers, sale posters and diagrams.

- **Edit by hand.** Click to select, drag to move, square handles resize
  (Shift keeps proportions), the round handle rotates, double-click edits
  text in place, right-click for more. Ctrl+wheel zooms, middle-drag pans.
  Everything is undoable (Ctrl+Z). ⌨ lists the shortcuts.
- **Or ask.** AI → *Ask JARVIS to change it*: “make the title bigger and
  dark blue”, “add a subtitle”. Simple edits happen instantly with no model;
  harder ones are planned by the model and checked before they apply. ◉ Say
  it does the same by voice.
- **Describe it, JARVIS designs it.** “a poster for a charity run on 12
  October in Moda” → a finished, editable design. The model writes the words;
  the layout comes from templates, so it is tidy whichever model answered.
- **Insert:** text, 15 shapes, lines and arrows, tables, pictures from a file
  or made by JARVIS, and 140+ icons. **Style:** any installed font (shown in
  its own face), colour picker, eyedropper, opacity, rotation, outlines,
  shadows, picture crop/filters/flip/rounded/circle, copy and paste style,
  lock.
- **Slides:** 12 themes, a page strip you drag to reorder, speaker notes
  written by AI, an AI picture for a slide, a deck from a YouTube video, quiz
  slides for class (a question, then its answer), text that shrinks to fit,
  and opening an existing .pptx to edit.
- **Diagrams** that stay editable: org chart, family tree, timeline, Gantt,
  comparison table, kanban board, app wireframe and mind map — from a
  description, or typed as an indented list / `task | start | end` lines.
- **Polish:** *Look better* fixes margins, near-miss alignment, contrast,
  overflowing text and too many fonts. *Critique* lists problems by rule and
  then shows the page to JARVIS for a designer's opinion.
- **Colours and fonts:** a palette from a mood or a photo, font pairs for a
  vibe, a brand kit (colours, fonts, logo) applied in one click.
- **44 templates** plus your own (Save as template), **resize to every
  format** (Instagram, story, thumbnail, banner…), a gallery of your designs.
- **Export:** PDF, PNG (also with a transparent background), JPG, and
  PowerPoint with real, editable shapes and text — or *Open in PowerPoint*.

The same things work in the chat: `/design <describe it>`, `/poster`,
`/thumbnail`, `/logo`, `/greeting`, `/menu`, `/invitation`, `/sticker`,
`/sale`, `/orgchart`, `/familytree`, `/timeline`, `/gantt`, `/comparison`,
`/kanban`, `/wireframe`, `/ytslides`, `/quizslides`, `/palette`, `/fontpair`,
`/headline`, `/critique`, `/resize`, `/brand` — and in plain words: “design a
logo for Ada Coffee”, “make an org chart for my startup”. Designs are saved
in Documents/JARVIS/designs.

### JARVIS in Antigravity, Claude Code and Cursor (MCP)

`JARVIS.exe --mcp` runs JARVIS as an MCP server, so the agent in your coding
IDE can use it: make slides about a repo, draw a Gantt plan or an org chart,
design an app icon or a thumbnail, look up the news or a definition, or ask
JARVIS's own model chain for a second opinion. Set it up with one command:

    /mcp setup antigravity     adds JARVIS to ~/.gemini/config/mcp_config.json
    /mcp setup cursor          ~/.cursor/mcp.json
    /mcp setup claude          prints the `claude mcp add` line to run

From an IDE, JARVIS only runs safe commands (making files and looking things
up), and says no to anything that would ask your permission. Your API keys
stay in JARVIS's .env; the IDE never sees them.

## What's new in 8.0 — ninety-six more things

Everything below also works in plain words ("flip a coin", "gold price", "add
milk to my list", "is this link safe …"). `/help` lists every command.

| Group | Highlights |
| --- | --- |
| **Make and write** | `/slides` PowerPoint decks with speaker notes · `/email` · `/cv` · `/coverletter` · `/dilekce` · `/cite` (DOIs straight from the publisher) · `/outline` · `/grammar <file>` · `/invoice` (exact totals) · `/meme` · `/mindmap` · `/flowchart` · `/post` · `/website` |
| **Study** | `/homework` from a photo · `/solve` exact algebra and calculus (SymPy) · `/define` (TDK for Turkish) · `/synonyms` · `/wiki` · `/tutor spanish A2` · `/word` · `/cards review` spaced repetition · `/studyplan` · `/typing` · `/chapters <book>` |
| **Everyday** | `/mylist` to-do list · `/every monday at 9 to …` repeating reminders · `/meds` · `/fridge` · `/mealplan` · `/workout` · `/sleepcalc` · `/split` · `/loan` · `/pack` · `/gift` · `/roll` `/pick` `/flip` · `/cal` with .ics export |
| **Live info** | `/prayer` (Diyanet times, alerts) · `/quake` (EMSC, alerts) · `/gold` (gram altın) · `/crypto` · `/stock` (BIST and more) · `/holidays` · `/news <topic>` · `/air` · `/sun` · `/alert usd > 35` · `/pricewatch` · `/watchpage` |
| **PC and files** | `/dupes` (to the Recycle Bin) · `/rename` with undo · `/imgs` · `/pdfmerge` `/pdfsplit` · `/fileconvert` · ✂ Snip and annotate · `/startup` · `/wifi` · `/darkmode` · `/wallpaper` (AI) · `/specs` · `/expand` text shortcuts (Ctrl+Alt+E) · `/screentime` · `/cleanup` · `/dnd` |
| **Security** | `/passcheck` · `/pwned` (k-anonymity, the password never leaves) · `/checklink` · `/hash` · `/encrypt` `/decrypt` (AES-256) · `/shred` · `/camcheck` · `/2fa` codes · `/wifisafe` · `/procscan` |
| **Coding** | `/json` `/yaml` · `/port 3000` · `/snippet` · `/readme` · `/docstrings` · `/translatecode` · `/py` · `/docker` · `/envcheck` · `/b64` `/jwt` `/uuid` |
| **Voice, connections, fun** | 🎧 Hands-free conversation · `/persona coach` · `/whatsapp Ali: …` (you press Send) · `/inbox` email summary · `/gcal` · `/trivia` · `/20q` · `/watchlist` · `/funfact` |

The window has an animated orb that shows when JARVIS is listening, thinking
or speaking, a welcome tour (`/tour`), and six more interface languages:
German, Spanish, French, Portuguese, Russian and Azerbaijani (`/lang de`).

**Secrets stay out of the chat.** Passwords to check, 2FA setup keys, email app
passwords and encryption passphrases are typed into a hidden box the window
opens, go straight to the function that needs them, and are never shown,
saved in the conversation, logged or sent to a model. Anything that changes
Windows (dark mode, startup apps, notifications, the wallpaper) or deletes
files asks first, and is undoable where Windows allows.

## Study, video, money and power (7.1)

| Say or type | What happens |
| --- | --- |
| `quiz me on photosynthesis` · `/quiz notes.pdf` | A multiple-choice quiz, one question at a time. Answer A–D, `skip`, `stop`; `/quiz again` retries the ones you missed. With a document or video open, `/quiz` tests you on it |
| `/flashcards <topic\|file>` | Study cards saved as a CSV that Anki and Quizlet import |
| `/yt <YouTube link> [question]` | Reads the video's captions: a summary with `[m:ss]` timestamps, or an answer. Follow-ups keep the video open |
| `record this lecture` → `/record stop` | Listens and transcribes in four-minute pieces as it goes, then writes notes (summary, key points, action items) to a Word file with the transcript at the end. Audio is never saved |
| `I spent 45 on lunch` · `how much did I spend this month` | A spending log, sealed like notes. Totals by category and currency, `/spent week`, `/spent undo`, `/spent export` (Excel), `/spent budget 5000` |
| `how fast is my internet` | Ping, download and upload via Cloudflare, about ten seconds |
| `shut down in 30 minutes` · `restart my pc` · `lock my pc` | `/power shutdown\|restart\|sleep\|lock`, always asked first; even "now" leaves 30 seconds, and `cancel shutdown` stops it |

Quiz answers are graded here, not by a model, so a grade is never generous.
Captions, documents and web pages are treated as untrusted text (see the
prompt-injection shield) before any of it reaches a model.

## Commands

| Command | Description |
| --- | --- |
| `/image <prompt>` | Generate an image |
| `/time`, `/date` | Current time / date |
| `/system` | System information |
| `/open <url>` | Open a URL |
| `/search <query>` | Web search |
| `/run <cmd>` | Run a whitelisted read-only command |
| `/voice` | Toggle voice mode |
| `/clear` | Clear conversation history |
| `/addons` | List installed addons |
| `/help` | List commands, including addon ones |
| `/quit` | Exit |
| `/export` | Save the conversation as Markdown |
| `/retry [provider]` | Ask the last question again, optionally elsewhere |
| `/mode <tier>` | Low, Mid, High, Max, Hyperdrive or Security — each on its own model |
| `/code` | Toggle the coding agent |
| `/find <text>` | Search this conversation (Ctrl+F) |
| `/copy [code]` | Copy the last reply, or just its code block |
| `/keys` | List the keyboard shortcuts |
| `/bench [prompt]` | Time every model and say which ones are alive |
| `/compare <question>` | Ask Low, Mid, High and Max the same thing, side by side |
| `/chats` | List conversations — or the list down the left of the chat (Ctrl+B) |
| `/edit` (or ↑) | Change your last question and ask again |
| `/instructions <rules>` | Standing instructions for this conversation only, e.g. "you are my Turkish tutor" |
| `/pin`, `/pins` | Keep an answer; find it later from any conversation |
| `/export html\|pdf` | Export the conversation as a page or a PDF |
| `/clip <action>` | explain, summarize, translate, fix, reply… on whatever you copied |
| `/mini`, `/zoom in\|out` | A small always-on-top window (Ctrl+Shift+M); text size (Ctrl+= / Ctrl+-) |
| `/memory` | Edit what JARVIS remembers about you |
| `/chat <name>` | Switch. Also `/chat new <name>`, `/chat delete <name>` |
| `/agent <task>` | Plan a job, show it, and carry it out once approved |
| `/fix` | Run the tests and repair what fails |
| `/index`, `/where <thing>` | Index the project, then find anything in it |
| `/git <command>` | Reads are free; add, commit, checkout and push ask |
| `/commit [all]` | Writes the commit message from your staged diff, then commits once you approve it |
| `/review` | Reviews your uncommitted changes for bugs before you commit |
| `/pr [base]` | Writes the pull-request description for this branch |
| `/explain <file[:line]\|name>` | Explains a file, a line, or a function found in the index |
| `/todo` | Every TODO, FIXME and HACK in the project |
| `/changes`, `/revert <file>` | What the agent changed, and put back one file at a time |
| `/web <question\|url>` | Search the web, or read one page |
| `/stats` | Which providers you use and how fast they are |
| `/task ...` | Scheduled tasks, while JARVIS is open |
| `/lang <en\|tr>` | Interface language |
| `/trace [traceback]` | Explain an error against your real code. Bare `/trace` reads the clipboard; `/trace fix` repairs it |
| `/testgen <file>` | The agent writes tests for a file, and runs them |
| `/docs <folder\|question>` | Index a folder of PDFs and notes, then ask across it with citations |
| `/recall <words>` | Search every saved conversation, not just this one |
| `/vary [n] [tweak]` | More versions of the last image |
| `/health` | Providers, disk, .env, updates — on one screen |
| `/release` | For working on JARVIS: the pre-release checklist, run for real |
| `/setup` | The first-run guide again |

### Security

| Command | Description |
| --- | --- |
| `/scan [path]` | Look for security problems — in a folder, a file, or JARVIS itself |
| `/sandbox <file>` | Say what untrusted code would do, without running it |
| `/audit [clear]` | What JARVIS has actually done |
| `/privacy` | Stop saving anything: no history, no audit, no stored facts |
| `/security` | Current security settings |
| `/redact [on\|off]` | What was masked in the last request |
| `/autoweb [on\|off]` | Automatic web search for questions about recent things |
| `/lock [set\|off]` | A PIN to open JARVIS, and an automatic lock when idle (Ctrl+Shift+L) |

**App lock.** `/lock set` chooses a PIN. It is stored only as a salted,
slow hash; wrong guesses are rate limited; while locked, the chat, shortcuts
and push-to-talk are all blocked. It keeps someone at your desk out of your
conversations — it is not disk encryption, which is what the vault is for.

**Encryption at rest.** Conversations, remembered facts, notes, reminders
and the document index are encrypted with your Windows login (DPAPI). A
copied data folder is unreadable anywhere else. Older plain files are sealed
on first start. If an administrator *resets* your Windows password, these
files cannot be recovered — `JARVIS_ENCRYPT=off` if that worries you.

**Redaction.** API keys, passwords, email addresses, phone and card numbers
are replaced by placeholders like `[EMAIL-1]` before anything is sent to an
AI, and put back into the reply on this PC. Your saved history keeps the
real values.

**Prompt-injection shield.** Web pages, documents, spreadsheets and search
results are marked as untrusted. Lines written to the AI rather than to you
("ignore your previous instructions…"), HTML comments and invisible Unicode
are removed, and you are told when a source tried it.

**Automatic web search.** A question about something recent ("who won the
latest…", "…today?") searches the web first and lists the sources under
the answer. Only the question is sent. Off in Privacy mode and code mode.

**Firecrawl.** With `FIRECRAWL_API_KEY` set (Settings → Firecrawl), every
search goes to Firecrawl first, and a page too bare to read directly (drawn by
JavaScript, or blocking scripts) is read through it. DuckDuckGo, which needs no
key, takes over when there is no key or Firecrawl fails. Page watches never use
Firecrawl, so a timer can't spend your credits.

**Natural voices.** Speech uses Microsoft's neural voices (Ryan, British,
by default; Turkish text gets a Turkish voice). The text being spoken goes
to Microsoft; Privacy mode and being offline switch to the built-in
Windows voice, which never leaves the PC. Pick a voice in Settings.

### From the bundled addons

| Command | Description |
| --- | --- |
| `/doc <path>` | Open a PDF, DOCX, or text file and ask questions about it |
| `/summary` | Summarise the open document |
| `/docclose` | Close it |
| `/see [question]` | Screenshot the screen and describe it |
| `/read` | Transcribe the text currently on screen |
| `/remember <fact>` | Store a fact permanently |
| `/memories`, `/forget <n\|all>` | List / delete stored facts |
| `/import <file.txt>` | Load a text file into memory, a paragraph per fact |
| `/who <name>` | Look someone up. `/who add <name>: <facts>` to introduce one |
| `/people` | Everyone JARVIS knows |
| `/hotkey` | Show the global summon shortcut |
| `/project <folder>` | Point the coding agent at real code |
| `/tree`, `/files`, `/show <path>` | Layout, file list, read one file |
| `/apply [path]`, `/undo` | Write the files JARVIS proposed, or roll them back |
| `/test` | Run the project's tests and diagnose the failures |
| `/diff` | Review uncommitted changes |

`/see` and `/read` need a provider that accepts images — Gemini or OpenAI.
Groq's text models don't.

## Thinking modes

Each tier reaches for its own model, picked by measuring what these free
tiers actually serve rather than by what sounds impressive:

| Mode | Model | Typical |
| --- | --- | --- |
| **Low** | Groq `qwen/qwen3.8-27b` | ~2s |
| **Mid** | Inception `mercury-2.5` | ~2s |
| **High** | Gemini `gemini-3.6-flash` | ~9s |
| **Max** | NVIDIA `nemotron-3-super-120b-a12b` | ~4s |
| **Hyperdrive** | kimi-k3, then the 120B — **NVIDIA only** | 40s once, then ~2s |
| **Security** | Groq `openai/gpt-oss-120b` | ~2s |

A target is a *preference*. If the key is missing or the model is retired,
that tier falls through to the normal provider chain and still answers —
except Hyperdrive, which is NVIDIA's heaviest models and nothing else. If
NVIDIA is down, Hyperdrive says so and suggests Max, rather than quietly
answering from Gemini under the Hyperdrive name.

Past 40 turns the oldest are condensed into a running summary rather than
dropped, so a long session no longer forgets how it started.

Any tier can be re-pointed without a new release, from Settings or by hand:

```
JARVIS_MODE_HIGH=groq:openai/gpt-oss-120b
```

`/bench` shows which models are actually answering right now, which is how
these were chosen in the first place.

**Watch out for reasoning models.** Several of these spend their token
budget thinking before they write anything. `openai/gpt-oss-20b` was the
first pick for Low and had to be dropped: at Low's 512-token budget it
produced 2,276 characters of reasoning and zero characters of answer.
JARVIS now notices an empty reply that ran out of room and retries with a
larger budget, so a model like that degrades to slow rather than silent.

Hyperdrive is honest about a disappointment: `moonshotai/kimi-k3` is listed in
NVIDIA's catalogue but has never once replied on the free tier — measured at
40, 60 and 200 seconds — and `deepseek-v4.1-flash` and `mistral-nemotron`
behave identically, so it is the tier and not the model. Hyperdrive still
reaches for it first, on a 30-second leash, then remembers it timed out and
skips it for the rest of the session. First message can cost 40 seconds; every
one after is as fast as Max.

## Agent mode

`/agent <what you want done>` plans the job, shows you every file it would
change and every command it would run, and does nothing until you approve it.
Then it carries out the whole plan without asking again.

That single approval is the design, not a shortcut. A prompt per action turns
a ten-step task into ten dialogs, and someone clicking Allow for the tenth
time is not consenting — they are dismissing. One plan you can actually read
is safer than ten prompts you cannot.

The plan is a boundary. A file it did not name cannot be written, a path
outside the open project is refused, and `git push` is not something the agent
can reach at all — it only ever reads from git. No shell is involved: the
actions are read, write, test and git, and nothing else exists.

`/fix` points that at your test suite. It runs the tests first, so the plan is
built against the real failure rather than describing a loop, then repairs the
cause and re-runs to confirm.

`/undo` reverts everything a run wrote.

## Security

**Clean language, always (10.0.2).** JARVIS never swears and never writes,
talks about or draws anything sexual or suggestive, whichever AI answers. It
has no switch. A request that plainly asks for that is refused before any model
sees it. Every request to every model, including `/compare` and `/debate`,
carries the rule, placed after any `/persona` so a role-play can't undo it.
Swear words are masked in every reply, English and Turkish, as it streams.
Image prompts get a stricter check, pictures of people are steered to modest
clothing, and Pollinations' own safe mode is on. Plain answers about health and
biology still work ("sex chromosomes" is homework, not a request).

Five things, and one of them is deliberately less than its name suggests.

**Permission prompts.** Anything that reaches outside the conversation asks
first, every time: running a command, writing files, capturing the screen,
sending your code to a provider, running your tests. Deny is the default —
it is what Escape does, what closing the dialog does, and what happens if the
prompt goes unanswered. A prompt you dismiss without reading never means yes.

**Audit log.** `data/audit.log`, one JSON object per line: what happened,
which provider answered, how long it took, and whether you allowed it. It
never records what you or JARVIS said, so it is safe to hand to someone else.
`/audit` shows the recent entries.

**Security scan.** `/scan` looks for hardcoded API keys (reported by shape,
never by value), shell injection, unsafe deserialization, SQL built by string
formatting, TLS verification turned off, and a dozen more. `/scan self`
checks JARVIS's own install instead: leftover `.env` backups, a non-HTTPS
update URL, a `.env` that is not git-ignored. The static findings are ranked
by a model afterwards, which says which ones actually matter.

**Security mode.** A sixth thinking tier beside Low…Hyperdrive. Every reply is
written by a security reviewer: name the line, say what an attacker sends and
what they get, give the fix as code, and say plainly when something is fine.

**Sandbox mode — read this part.** `/sandbox <file>` reads untrusted code and
reports what it would do: the network it touches, the files it writes, the
processes it spawns, whether it installs itself to start at boot, whether it
is obfuscated. It **never executes the file.**

That is analysis, not containment, and the distinction is the point. Real
isolation on Windows needs Hyper-V or Docker, and Windows Home has neither —
a subprocess under your own account is not a sandbox, whatever it is called.
So JARVIS does the thing it can actually promise: nothing runs, so nothing can
escape. If you need to *execute* something untrusted, use a VM.

**Privacy mode.** `/privacy` stops everything that persists — no conversation
saved, no audit lines, no stored facts or people sent with your messages.
Files already on disk are left alone; this stops new writing, it does not
delete. The log records the moment recording stopped, so the gap is explained.

## Addons

Addons are single `.py` files in the `addons/` folder next to the app. They're
loaded at startup; a broken one is reported and skipped rather than taking the
app down. The six that ship are ordinary addons with no special privileges —
read them as worked examples. They cannot take over a built-in command, and
the security commands in particular are reserved: an addon that could
replace `/scan` or `/audit` could also hide what it was doing.

```python
from jarvis.addons import Addon, Command

class Hello(Addon):
    name = "hello"
    version = "1.0"
    description = "Says hello."

    def commands(self):
        return [Command("hello", self.hello, "Say hello", usage="/hello [name]")]

    def hello(self, ctx, args):
        return f"Hello, {args or 'sir'}."

ADDON = Hello()
```

Drop that in `addons/hello.py`, restart, and `/hello` works.

An addon can also shape the conversation itself:

- `enrich_prompt(ctx, text)` — return context to prepend to the user's next
  message. This is how `/remember` makes JARVIS recall things and how an open
  document gets consulted.
- `on_reply(ctx, user_text, reply)` — observe a completed exchange.
- `ctx.ask(prompt, image_b64=...)` — ask the model a one-off question that never
  enters the chat history.
- `ctx.store("name.json")` — a file to keep your addon's state in.

**Addons are ordinary Python and run with JARVIS's full privileges.** Treat one
you didn't write exactly as you'd treat any other program you're about to run.
The loader only ever reads the local folder — it never downloads anything.

## Voice

Speech output uses OpenAI TTS when a paid key is present and otherwise the
built-in Windows voices, so it always works offline. Speech input records until
you stop talking (automatic endpointing) rather than for a fixed window, then
transcribes through Groq's Whisper or Mistral's Voxtral.

## macOS

> **There is no working Mac download at the moment.** This section describes how the Mac version is meant to work.

JARVIS runs on macOS with the same features. The `.app` is built by CI on real
Mac hardware, because PyInstaller cannot cross-compile — a Windows machine
cannot produce a Mac app.

**On first launch, right-click the app and choose Open**, then confirm. macOS
warns about apps it cannot verify, and double-clicking will not get past it.
This stops entirely once the app is signed and notarised with a paid Apple
Developer account — see [PUBLISHING-MAC.md](../PUBLISHING-MAC.md), which covers
what that costs and how to set it up.

Differences from Windows:

| | Windows | macOS |
| --- | --- | --- |
| Settings, addons, images | beside the EXE | `~/Library/Application Support/JARVIS/` |
| Speech output | pyttsx3 (SAPI) | the system `say` command |
| Global hotkey | on by default | off unless you set `JARVIS_HOTKEY` |
| Updates | replaces itself | downloads, then you drag it to Applications |

The hotkey is off by default on macOS because monitoring keys system-wide needs
Accessibility permission — the one a keylogger asks for — and a fresh install
should not be demanding it. Updates are manual there because rewriting anything
inside a signed `.app` invalidates its signature, after which macOS refuses to
open it at all.

## Tests

More than 1,400 tests, none of which call a provider: they test what JARVIS does
with an answer, not the answer, so they need no keys. Every push runs them on
Windows and Linux through GitHub Actions (`.github/workflows/tests.yml`), with
coverage.

Many exist because the thing they check was once broken: the dead 3.0 update
button, code mode forgetting its creator, `echo x & hostname` actually running
`hostname`, a cached manifest hiding an update. The comment on each says which.

From inside JARVIS, `/release` runs the same checklist this project uses
before shipping: version strings agree, the release notes are for this
version, no `.env` is anywhere near git, the security scan is clean, the tests
pass.

## The app and the installer

Every release is built from this repository, and the build **runs the packaged
app's self-test and refuses to produce a release if it fails**: a windowed app
reports nothing when it dies, so without that check a broken one could reach
everyone.

The bundled addons travel inside the EXE and are copied out beside it on first
run, so they're editable. An addon you delete stays deleted across updates.

### What the installer does

Per-user install — **no administrator rights required**:

- copies the app to `%LOCALAPPDATA%\JARVIS` (changeable)
- prompts for an API key and writes `.env` beside the app
- creates Desktop and Start Menu shortcuts
- registers in Add or Remove Programs with a working uninstaller
- runs the app's self-test and reports whether every component loaded

**The installer contains no API key.** The key is typed in at install time and
written only to the local machine, so `JARVIS-Setup.exe` is safe to share.

## Updating without reinstalling

The app updates itself in place. Users keep their `.env`, their settings, their
addons, and their generated images — nothing is reinstalled.

**How it works.** JARVIS reads a JSON manifest at `JARVIS_UPDATE_URL` (blank
means the GitHub release's `update.json`; `off` turns checks off), compares
versions, and if a newer one exists offers it in a dialog with release notes.
On accept it downloads the new EXE, verifies its SHA-256, renames the running
EXE aside, moves the new one into place, and relaunches. The leftover is
deleted on next start. A failed swap rolls back to the original.

**Safety rules the updater enforces:** manifest and download URLs must be
`https`; a valid 64-character SHA-256 is mandatory (a manifest without one is
refused outright); and a checksum mismatch aborts the update and deletes the
download. This is what stops a tampered or corrupted binary from replacing the
app.

Full publishing walkthrough — repo setup, tagging, releases:
[PUBLISHING.md](../PUBLISHING.md)

### Troubleshooting an install

```bash
JARVIS.exe --selftest
```

Writes `jarvis-selftest.txt` next to the EXE listing which subsystems loaded
(audio devices, providers, addons, models). Any line starting `[FAIL]` is the
problem. Useful because the app is a windowed build with no console.

**A copy that never offers updates.** Up to 10.0.1, `JARVIS-Setup.exe` wrote a
blank `JARVIS_UPDATE_URL`, and a blank address meant no update checks, so
copies installed that way never saw an update. 10.0.2 treats blank as the
GitHub address. For an older copy, set this line in `%LOCALAPPDATA%\JARVIS\.env`
and restart it:

```
JARVIS_UPDATE_URL=https://github.com/jarvissystem20324/jarvis/releases/latest/download/update.json
```

Copies older than 9.9.1 restart into the new version the wrong way, on the old
version's files. 10.0.2 notices this and restarts itself cleanly; if a window
still doesn't appear, open JARVIS again — the update is already in place.

## Layout

```
jarvis/
  assistant.py    orchestrator, command routing
  providers.py    chat/image/speech backends and fallback order
  brain.py        chat completions across providers
  images.py       image generation (free and paid)
  voice.py        TTS + STT
  addons.py       addon loader and the addon API
  tools.py        offline built-in commands
  personality.py  system prompt
  config.py       paths, .env, model settings
  client.py       OpenAI-specific client shim
addons/
  document_qa.py  PDF/DOCX/text Q&A
  screen_vision.py  screenshot and describe
  memory.py       facts that persist across restarts
  hotkey.py       global summon shortcut
ui/app.py         CustomTkinter desktop UI
app.py            GUI entry point
main.py           CLI entry point
```

## License

Copyright (c) 2026 Ahmed Zahid Dilmen. All rights reserved. JARVIS is proprietary software: you may view this code and use the official app, but copying, changing or redistributing it needs written permission. See [LICENSE](../LICENSE).

---

<p align="center">© 2026 Ahmed Zahid Dilmen · All rights reserved</p>
