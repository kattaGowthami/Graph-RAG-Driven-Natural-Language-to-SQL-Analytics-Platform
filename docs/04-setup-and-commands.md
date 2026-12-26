# 4. Setup and commands

All commands are for the Ubuntu terminal in WSL (VS Code: *Terminal → New Terminal*). `REPO` means the project
folder: `~/RAG_project/Graph-RAG-Driven-Natural-Language-to-SQL-Analytics-Platform`.

## Tools you need (and why)

| Tool | What it is | Why we need it |
|---|---|---|
| **uv** | Fast Python package and project manager | installs Python packages into the project's own environment and runs commands in it |
| **Node.js + npm** | JavaScript runtime + package manager | runs the React frontend's dev server and builds it |
| **PostgreSQL** | Database server | stores the supply chain data and the app's logs |
| **Ollama** *(optional)* | Runs open-source LLMs on your own computer | free local models; not needed if you use Gemini / OpenAI / Claude / Groq |
| **git** | Version control | saves the history of the code |

---

## First-time setup

Do these once, in order.

### 1. Postgres (needs your sudo password)
```bash
cd REPO
sudo bash scripts/setup_postgres.sh
```

### 2. Backend environment + data
```bash
cd REPO/backend
cp .env.example .env                          # then edit .env if needed (see guide 5)
uv sync                                       # creates .venv and installs every Python package
uv run python scripts/generate_data.py        # writes data/*.csv
uv run python scripts/load_domain_data.py     # creates the 8 tables and loads the CSVs
uv run python scripts/init_app_db.py          # creates the app tables (users, chats, logs)
```

### 3. Frontend packages
```bash
cd REPO/frontend
npm install                                   # creates node_modules/ from package.json
```

### 4. An LLM: choose A or B

**A. Local with Ollama (free, slow on a laptop CPU):**
```bash
sudo apt-get install -y zstd                  # the Ollama installer needs it
curl -fsSL https://ollama.com/install.sh | sh
ollama pull qwen2.5:3b                        # ~1.9 GB
```
On an 8 GB machine, set **the same model for all 4 agents** in `.env`. Two different models loaded at the same time
can use up all the memory and crash things.

**B. A hosted model (fast, better answers):** put an API key in `.env`; see [guide 5](05-configuration-and-models.md).

---

## Starting the app (every day)

Use two terminals.

| Terminal | Commands | Then open |
|---|---|---|
| 1 – backend | `cd REPO/backend` then `uv run uvicorn app.main:app --reload --port 8000` | http://localhost:8000/docs (API docs) |
| 2 – frontend | `cd REPO/frontend` then `npm run dev` | **http://localhost:3000** (the app) |

- It's `npm run dev`, **not** `npm start`: this project has no `start` script.
- Run `npm` inside `frontend/`. From any other folder you'll get `ENOENT: no such file or directory, open '…/package.json'`.
- `--reload` restarts the backend automatically when a `.py` file changes. **Changes to `.env` need a manual
  restart**: press `Ctrl+C`, then run the command again.
- Stop either server with `Ctrl+C`.
- After a computer or WSL restart, if Postgres isn't running: `sudo service postgresql start`. If Ollama isn't
  running: `ollama serve`.

To check everything at once, open http://localhost:8000/api/health, or look at the two dots in the top
bar (Database, Model). Hover over the Model dot to see each agent's model and any problem.

---

## uv and `uv.lock`

**What is a virtual environment (venv)?** A private folder of Python packages for one project (`backend/.venv/`),
so this project's packages never clash with other projects or the system Python.

**What does uv do?**
- `uv sync` creates `.venv` (if needed) and installs exactly what `uv.lock` lists.
- `uv run <command>` runs a command **inside** `.venv`, without activating it. That's why every backend command starts with `uv run`.
- `uv add <package>` adds a dependency to `pyproject.toml` and updates `uv.lock`. `uv remove <package>` removes one.

**What is `uv.lock`?** `pyproject.toml` says what we need, for example `fastapi>=0.115`. `uv.lock` records exactly
which version was installed, such as `fastapi 0.12x.y`, for every package and every dependency of a dependency.
With it, your laptop, your sister's laptop and a server all get **identical** environments. uv writes it. Never edit it by hand, and always commit it.

`package-lock.json` in `frontend/` is the same idea, for npm.

**Do I have to activate the venv?** No. `uv run …` uses it automatically. If you prefer to activate it:
```bash
cd REPO/backend
source .venv/bin/activate      # prompt now starts with (backend)
uvicorn app.main:app --reload --port 8000
deactivate                     # leave the venv
```
In VS Code: `Ctrl+Shift+P` → **Python: Select Interpreter** → `backend/.venv/bin/python`. This gives you
autocomplete and error highlighting.

---

## Notebook

`notebooks/explore_postgres.ipynb` explores both databases. Postgres must be running.

**In VS Code (easiest):**
1. Install the **Jupyter** extension (from Microsoft) if VS Code asks.
2. Open the notebook and click **Select Kernel** (top right).
3. Choose **Python Environments…** → **`backend/.venv/bin/python`**. If it isn't listed, choose *Enter
   interpreter path* and paste `REPO/backend/.venv/bin/python`.
4. Click **Run All**.

**In the browser with JupyterLab:**
```bash
cd REPO/backend
uv run jupyter lab ../notebooks
```

A **kernel** is the Python process that runs the notebook's cells. Picking `backend/.venv` means the notebook has
pandas, SQLAlchemy and the project's own code (`app.config`), and reads the same `.env`.

---

## All commands

### Backend (run inside `REPO/backend`)

| Command | What it does |
|---|---|
| `uv sync` | install / update packages to match `uv.lock` (includes test and notebook tools) |
| `uv run uvicorn app.main:app --reload --port 8000` | start the API |
| `uv run pytest` | run all tests (no database or LLM needed) |
| `uv run pytest tests/test_graph.py -v` | run one test file, showing each test |
| `uv run ruff check app scripts tests` | lint: find bugs and style problems |
| `uv run ruff check --fix app scripts tests` | lint and fix automatically |
| `uv run python scripts/generate_data.py` | regenerate the CSVs (`--seed 7` gives different data) |
| `uv run python scripts/load_domain_data.py` | reload the supply chain tables (**deletes and recreates** them) |
| `uv run python scripts/init_app_db.py` | create any missing app tables and columns (the backend also does this at every start) |
| `uv run python scripts/manage_users.py list` | show accounts; also `import employees.csv`, `create NAME`, `role NAME admin`, `password NAME` |
| `bash scripts/setup_data_changes.sh` (from the repo root) | turn on data changes with approval ([guide 9](09-accounts-and-approvals.md)) |
| `uv run jupyter lab ../notebooks` | open the notebook in the browser |
| `uv add <pkg>` / `uv remove <pkg>` | add / remove a dependency |

### Frontend (run inside `REPO/frontend`)

| Command | What it does |
|---|---|
| `npm install` | install packages into `node_modules/` |
| `npm run dev` | start the dev server on http://localhost:3000, with live reload |
| `npm run build` | type-check + build the production files into `frontend/dist/` |
| `npm run preview` | serve the production build locally to test it |

### Database

| Command | What it does |
|---|---|
| `sudo service postgresql start` / `stop` / `status` | control the Postgres server |
| `psql -h localhost -U sc_reader -d supply_chain` | SQL prompt on the business data (password `sc_reader_pass`) |
| `psql -h localhost -U app_user -d analytics_app` | SQL prompt on the app logs (password `app_pass`) |
| `sudo -u postgres psql` | admin SQL prompt |

Inside `psql`: `\dt supply_chain.*` lists tables, `\d supply_chain.invoices` describes a table, `\q` quits.
GUI tools (DBeaver, pgAdmin, the VS Code PostgreSQL extension) use host `localhost`, port `5432`, and the same
users and passwords.

**Database credentials** (local development defaults, set in `scripts/setup_postgres.sh`):

| Database | User | Password | Purpose |
|---|---|---|---|
| `supply_chain` | `sc_admin` | `sc_admin_pass` | owner; used by the loader script |
| `supply_chain` | `sc_reader` | `sc_reader_pass` | read-only; used by the SQL agent |
| `supply_chain` | `sc_writer` | random, in `backend/.env` | applies approved data changes; made by `scripts/setup_data_changes.sh` |
| `analytics_app` | `app_user` | `app_pass` | the app's chats, logs, feedback |

### Ollama

| Command | What it does |
|---|---|
| `ollama list` | downloaded models |
| `ollama pull <model>` | download a model |
| `ollama ps` | models currently loaded in memory |
| `ollama stop <model>` | unload a model to free memory |
| `ollama serve` | start the Ollama server if it isn't running |
| `ollama run qwen2.5:3b "hi"` | quick test |

---

## Troubleshooting

| Symptom | Cause → fix |
|---|---|
| `npm error enoent … package.json` | You're not in `frontend/` → `cd frontend` first |
| Answer says *"model '…' not found"* / *"not downloaded"* | The model in `.env` isn't pulled → `ollama pull <model>`, or change `.env`, then restart the backend |
| Answer says *"API key missing"* | Set the provider's key in `backend/.env` and restart the backend |
| *"Cannot reach Ollama"* | `ollama serve` in another terminal |
| Login fails / *connection refused* on port 5432 | Postgres is stopped → `sudo service postgresql start` |
| Servers suddenly die, or the terminal shows `Killed` / exit code 137 | Out of memory (usually two local models loaded at once) → use one model for every agent, `ollama stop <model>`, or use a hosted model |
| `.env` change has no effect | Restart the backend (`--reload` only watches `.py` files) |
| Notebook asks for a kernel | Pick `backend/.venv/bin/python` (see [Notebook](#notebook)) |
| Port 8000 or 3000 already in use | Another copy is running → stop it with `Ctrl+C` in its terminal, or find it with `ss -ltnp \| grep 8000` |
| Answers are slow (30–90 s) | Normal for local models on CPU → use a hosted model for speed |
| Wrong answers | Check the SQL tab and the agent trace; improve `metadata/*.yaml` or `graph/prompts.py`; use a stronger model |
