# PennyWise: a free money manager for several people

Each person has their own login and sees only their own records. Everything is stored in one file on the
computer that runs it: `data/pennywise.db`. No subscription, no API key, no cloud account.

**Live demo:** https://pennywise-10ht.onrender.com (free plan: the first visit can take about a minute to wake up,
sign-up needs an invite code, and records are wiped on every restart) · [![Deploy to Render](https://render.com/images/deploy-to-render-button.svg)](https://render.com/deploy?repo=https://github.com/supabhinav/pennywise)

## Screenshots

| Dashboard | Transactions |
|---|---|
| ![Dashboard](docs/screenshots/dashboard.jpg) | ![Transactions](docs/screenshots/transactions.jpg) |
| **Budgets** | **Reports** |
| ![Budgets](docs/screenshots/budgets.jpg) | ![Reports](docs/screenshots/reports.jpg) |
| **Insights** | **Notebook** |
| ![Insights](docs/screenshots/insights.jpg) | ![Notebook](docs/screenshots/notebook.jpg) |

_Sample data, not real records._

## Start it

Double-click `start.bat`. The first run installs the packages, then http://127.0.0.1:8765 opens. You need
Python 3.11 or newer. Create an account for each person, and keep the recovery code: it is the only way
back in after a forgotten password.

**Phones and other computers at home:** use `start-wifi.bat` instead. It prints an address that devices on
the same Wi-Fi can open while this computer is on. Windows may ask to allow Python through the firewall:
allow private networks only. The connection is not encrypted, so use it only on a network you trust.

**From anywhere, free:** install [Tailscale](https://tailscale.com/download), sign in, then use
`start-online.bat`. It shows a fixed `https://….ts.net` address and an invite code. Anyone with the address can see
the login page, but only people with the code can create an account. The data stays on this computer, so it must be
on, and closing the window takes PennyWise offline. Use strong passwords, and download backups.

**On a hosting service (Render).** Click **Deploy to Render** above, or create a Blueprint from this repo:
`render.yaml` sets everything up. It runs with `MONEY_CLOUD=1`, listens on `$PORT`, and asks for an invite code at
sign-up (Render generates `MONEY_INVITE`; read it under the service's **Environment** tab). On the free plan the disk
is not kept, so all records are wiped whenever the service restarts or is redeployed: treat it as a demo. For real
use, pick a paid plan with a disk and point `MONEY_DB` at it (see the comments in `render.yaml`). The same mode works
on any host that gives the app an https address: set `MONEY_CLOUD=1`, `MONEY_PUBLIC_HOST` and, ideally, `MONEY_INVITE`.

## What it does

| Area | Features |
|---|---|
| Records | Income and expenses, search and filters, payment methods, GST, foreign currency with an exchange rate, receipts |
| Accounts | Cash, bank, savings, credit cards with limit and due day, transfers |
| Categories | Your own names, icons and colors; suggestions that learn from your corrections |
| Budgets | Weekly, monthly, yearly, per category or total, carry-forward, warnings at 80, 90 and 100% |
| Bills | Reminders, automatic recording, payment history, EMI and loan balance |
| Goals | Target, deadline, progress, monthly amount needed |
| Notebook | Notes written like on paper, one item per line (`Milk 60`, `Rent 12,000`, `1.2k`); an expense log saves its lines as transactions after a review, a budget plan shows planned against spent and becomes monthly budgets |
| Groups | Shared expenses, equal or exact splits, settling up, joining with a code |
| Reports | Week, month, year, April to March financial year, custom; PDF, Excel, CSV |
| Insights | Month-end and next-month forecast, unusual expenses, saving tips |
| Input | Bank and UPI app statements (PDF, Excel, CSV), pasted bank SMS, receipt photos |
| Assistant | Answers common questions and saves expenses, free |
| Safety | PIN lock, backup and restore, dark mode |

It only keeps records. It never moves money and cannot connect to your UPI app or bank: those have no free, open
way in. Import a statement instead, for example once a month. Rows saved before are recognised as duplicates.
Layouts differ between banks, so check the rows before saving.

## How it works

```
React pages ──► Starlette API ──► login check ──► Python modules ──► SQLite file
                     │                                  ▲
                     └─► assistant: free rules ─────────┤
                         or Claude ─► guardrails ─► MCP server (one per user)
```

| File | What it does |
|---|---|
| `money_manager/db.py` | Tables, accounts, categories, transactions, budgets |
| `money_manager/auth.py` | Passwords, sessions, recovery codes, PIN |
| `money_manager/planning.py` | Recurring payments, loans, goals, alerts |
| `money_manager/groups.py` | Shared expenses |
| `money_manager/notebook.py` | Notebook notes, reading amounts from lines, plans to budgets |
| `money_manager/insights.py` | Reports, forecast, unusual spending, category suggestions |
| `money_manager/files.py` | Receipts, exports, backups |
| `money_manager/statements.py` | Statements and bank SMS |
| `money_manager/assistant.py` | The free assistant |
| `money_manager/web.py` | The API and web server |
| `money_manager/server.py` | **MCP server** with 12 tools |
| `money_manager/agent.py`, `guardrails.py` | The optional AI **agent** and its **guardrails** |
| `money_manager/local_model.py` | Runs the agent on a free local model |
| `frontend/` | React source; the built pages are in `money_manager/static` |
| `evals/`, `tests/` | **Evals** for the AI agent, and tests |

**Keeping users apart.** Every query is limited to the logged-in user, and the database itself refuses a record
that points at another user's account, category or receipt. `tests/test_web.py` checks every API route without a
login, and tries to reach one user's data as another. Passwords, PINs and recovery codes are stored as scrypt
hashes. The data file itself is not encrypted, so anyone who can open files on this computer can read it.

**Predictions** are plain statistics on your own records, so each one can be explained. Categories use a small
naive Bayes classifier. They need about a month of records to be useful.

## Tests

```powershell
.venv\Scripts\python -m pytest
```

## Optional: an AI model

The built-in assistant is free and follows rules. An AI agent understands free-form questions. There are two:

**Free, on this computer.** Install [Ollama](https://ollama.com/download), then download the model (2.5 GB):

```powershell
ollama pull qwen3:4b-instruct
```

Copy `.env.example` to `.env`, remove the `#` before `MONEY_AI=local`, and restart PennyWise. No key is needed and
nothing is sent to the internet. It needs about 4 GB of free memory, and without a graphics card an answer can take a
minute or more. It passed 21 of the 22 test prompts
below, but small models make more mistakes, so check what it saves. `MONEY_MODEL` picks another Ollama model that
supports tools.

**Paid: Claude.** More capable. Copy `.env.example` to `.env`, remove the `#` before `MONEY_AI=claude`, and set up
access:

- `ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart`

Whoever owns the key pays for all users, and chat messages plus the records they need are sent to the Claude
API.

For both, guardrails block card numbers, ask before deleting or saving large amounts, and hide any ₹ figure that is
in no tool result. Score the chosen model with 22 test prompts, on temporary data (Claude costs a little):

```powershell
.venv\Scripts\python evals\run_evals.py
```

There is also a terminal chat, `python -m money_manager.cli`. To use the MCP server in Claude Desktop, add
this to its config file. `MONEY_USER` is the user number shown in Settings, and whoever can edit that file can
read that user's data.

```json
{
  "mcpServers": {
    "pennywise": {
      "command": "C:\\path\\to\\project\\.venv\\Scripts\\python.exe",
      "args": ["-m", "money_manager.server"],
      "env": { "PYTHONPATH": "C:\\path\\to\\project", "MONEY_USER": "1" }
    }
  }
}
```

## Changing the pages

```powershell
npm.cmd --prefix frontend install
```

```powershell
npm.cmd --prefix frontend run build
```

The build uses the WebAssembly versions of its tools and Vite 6, and `jiter` is pinned in `requirements.txt`,
because Windows Smart App Control blocks the newest ones. The receipt reader is
[Tesseract](https://github.com/naptha/tesseract.js) (Apache 2.0), served from this app.
