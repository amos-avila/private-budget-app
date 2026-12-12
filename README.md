> 🐳 Available on [GHCR](https://ghcr.io/amos-avila/private-budget-app) — one-liner install, no build required.

# Budget App

A lightweight, self-hosted personal budget tracker built with Flask and SQLite.

## Features

- **Budget** — Monthly budgets by category (Fixed, Variable, Savings, Income) with actuals and balance
- **Expenses** — Log and edit transactions, filter by month or quarter
- **Categories** — Manage spending categories and toggle them active/inactive
- **Autopay** — Track recurring charges with upcoming/overdue notifications
- **Annual / Monthly** — Read-only yearly summaries
- **Sanity Check** — Verify your bank balance against logged transactions
- **Notes** — Personal scratchpad

## Requirements

- Docker (or Python 3.11+ with Flask)
- A SQLite database file (`Budget.db`)

## Quick Install (Docker)

```bash
mkdir -p data
docker pull ghcr.io/amos-avila/private-budget-app
docker run -d --name budget-app --restart unless-stopped \
  -p 8765:5000 -v $(pwd)/data:/data \
  ghcr.io/myname/private-budget-app
```
Open http://localhost:8765.


Or clone & build method:
```bash
# Create your database (blank is fine — sample data auto-seeds on first run)
mkdir -p data && touch data/Budget.db

# Build and run
docker build -t budget-app .
docker run -d \
  --name budget-app \
  --restart unless-stopped \
  -p 8765:5000 \
  -v $(pwd)/data:/data \
  budget-app
```
Open http://localhost:8765.
