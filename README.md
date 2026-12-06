<p align="center"><img src="icon.png" width="96" alt="Prompt Queue icon"></p>

<h1 align="center">Prompt Queue</h1>

<p align="center">
A Windows desktop app to prepare, prioritize and send your requests to Claude — manually through claude.ai,
or automatically through the official Anthropic API (queue, loops, scheduling, token budget).
<br><br>
<b>English</b> · <a href="README.fr.md">Français</a>
</p>

> **Unofficial project, not affiliated with or endorsed by Anthropic.** "Claude" is a trademark of Anthropic, PBC.
> Automatic sending uses the official Anthropic API with **your own API key** — it never automates the
> claude.ai website or the Claude Desktop app.

---

## Features

- **Request bank** — title, instructions, priority (high / normal / low), notes, attachments, search and filters,
  manual ordering, duplicate, pause.
- **Two ways to send**
  - **Manual (free, no key)** — *Copy and open claude.ai*: the instructions are copied, claude.ai opens, you paste and send.
  - **Automatic (API key)** — requests are sent one at a time through the Anthropic API, and every reply is saved.
- **Conversation threads** — send a request in a new thread or continue an existing one; read, copy and export
  replies as Markdown.
- **Loop mode** — after each reply, automatically send a follow-up message (e.g. `continue`) in the same thread
  until a **stop phrase** appears (e.g. `[END]`), a maximum count is reached, or the weekly budget is used up.
  A paused loop resumes where it left off.
- **Weekly token budget** — sending stops when the budget is reached; requests stay pending.
- **Weekly schedule** — send the queue automatically on a chosen day and time (with catch-up if the PC was off).
- **Attachments** — images (PNG, JPG, GIF, WebP), PDF, text and code files.
- **Automatic retries** on overload / rate limits (429, 529), clear errors for invalid keys or missing credit.
- **10 languages** — English, 中文, हिन्दी, Español, العربية (right-to-left), Français, বাংলা, Português, Русский,
  Bahasa Indonesia. Chosen automatically from Windows on first launch.
- System tray, start with Windows, JSON export, database backup.
- Your API key is **encrypted with your Windows account** (DPAPI) and only ever sent to `api.anthropic.com`.

## Installation (Windows 10 / 11)

1. Install **Python 3.10 or newer** from [python.org](https://www.python.org/downloads/) and tick
   **"Add python.exe to PATH"** during setup.
   *(The Microsoft Store version also works, but the taskbar may show the Python icon.)*
2. Download this repository: **Code → Download ZIP**, then extract it (for example to `Documents\Prompt Queue`).
3. Double-click **`install.bat`**. It creates a private Python environment, installs the dependencies and
   starts the app. It also creates *Prompt Queue* shortcuts on the Desktop and in the Start menu.
4. Next time, use the Desktop shortcut (or `start.bat`).

On first launch, pick your language and (optionally) paste your API key.

## Getting an API key (for automatic sending)

1. Create an account on the [Anthropic Console](https://console.anthropic.com/) and add credit.
2. Go to **Settings → API keys** and create a key (`sk-ant-…`).
3. In Prompt Queue: **Settings → API key and model**, paste the key, click **Test the key**.
   The list of available models is loaded from your account.

The API is **pay as you go**, billed separately from Claude Pro / Max subscriptions. Set a **weekly token budget**
in Settings to keep costs under control.

## Using loops

Loops are useful when Claude works in batches ("here are the first 10… say *continue* for the next ones").

1. In the request, tick **Loop mode**.
2. Follow-up message: `continue`.
3. Stop phrase: for example `[END]` — and add to your instructions:
   *"When everything is done, write [END]."*
4. Optionally set a maximum number of follow-ups.

Each follow-up resends the conversation history, so long loops use more input tokens over time. Prompt caching is
enabled automatically to reduce this cost.

## Data and privacy

Everything stays in the `data` folder next to the app: the database (requests, threads, replies), attachments,
exports and the log. Nothing is sent anywhere except your requests to `api.anthropic.com` when you use automatic
sending. Delete the `data` folder to reset the app.

## FAQ

**The taskbar shows the Python logo.** Install Python from python.org instead of the Microsoft Store, run
`install.bat` again, unpin the old icon and pin the app again.

**Windows SmartScreen warns me about install.bat.** It is a plain text script — right-click → *Edit* to read it
before running it.

**Can it use my Claude Pro / Max subscription instead of the API?** No. Automated use of the claude.ai website or
the desktop app is not allowed by Anthropic's terms, so this app only automates through the official API. Use the
manual *Copy and open claude.ai* button to work with your subscription.

## Running the tests

```
.venv\Scripts\python.exe tests\test_core.py
```

The tests use a local fake API server — no key and no network needed.

## Uninstall

Delete the app folder, plus the *Prompt Queue* shortcuts on the Desktop and in the Start menu
(and `PromptQueue.bat` in the Startup folder if you enabled *Start with Windows*).

## License

[MIT](LICENSE)
