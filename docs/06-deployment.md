# 6. Docker and deployment

This guide takes the platform from "runs on my laptop" to "anyone can open a link". It covers:

1. [What gets deployed](#what-gets-deployed): the two Docker images
2. [Install Docker](#install-docker)
3. [Run everything locally with Docker Compose](#run-everything-locally-with-docker-compose)
4. [Accounts to create](#accounts-to-create) (all free)
5. [Deploy for free: Neon + Render + Gemini](#deploy-for-free-neon-render-gemini)
6. [Updating, costs and troubleshooting](#updating-the-live-app)

## What gets deployed

The app is shipped as **two Docker images**, built separately:

| Image | Built from | What is inside | Port |
|---|---|---|---|
| **backend** | `backend/Dockerfile` | Python 3.13, the FastAPI app, the LangGraph agents, the metadata YAML files and the data-loading scripts. No test or notebook packages. | 8000 (or `$PORT`) |
| **frontend** | `frontend/Dockerfile` | The React app built into static files, served by **nginx**. nginx also forwards every `/api/...` request to the backend. | 8080 (or `$PORT`) |

```mermaid
flowchart LR
    B(["Browser"]):::done --> N["<b>Frontend container</b><br/>nginx + React files"]:::code
    N -- "/api/..." --> P["<b>Backend container</b><br/>FastAPI + agents"]:::code
    P --> D[("Postgres")]:::store
    P --> L["LLM<br/>Ollama, Gemini, ..."]:::llm
    classDef llm fill:#ede9fe,stroke:#7c3aed,color:#0f172a
    classDef code fill:#f1f5f9,stroke:#64748b,color:#0f172a
    classDef human fill:#fef3c7,stroke:#d97706,color:#0f172a
    classDef store fill:#e0f2fe,stroke:#0284c7,color:#0f172a
    classDef done fill:#dcfce7,stroke:#16a34a,color:#0f172a
```

**Words you will meet:**

- **Image**: a packaged, read-only copy of an app and everything it needs (like an installer).
- **Container**: a running copy of an image.
- **Dockerfile**: the recipe that builds an image.
- **Docker Compose**: runs several containers together from one file (`docker-compose.yml`).
- **Kubernetes**: runs containers across many machines; not needed for a project this size. The same images would work there unchanged.

**Settings never go inside the images.** Both images read their settings from environment variables at start-up, so the same image runs on your laptop and in the cloud. Your `backend/.env` is excluded by `backend/.dockerignore`.

### Files involved

| File | Purpose |
|---|---|
| `backend/Dockerfile` | Backend image recipe. Installs locked dependencies with uv (`--no-default-groups` skips dev and notebook packages), copies the code, runs as a non-root user. |
| `backend/.dockerignore` | Keeps `.env`, `.venv` and tests out of the image. |
| `frontend/Dockerfile` | Two stages: (1) Node builds the React app, (2) nginx serves the result. |
| `frontend/nginx/default.conf.template` | nginx settings. `${PORT}` and `${BACKEND_URL}` are filled in when the container starts. Streaming (SSE) works because buffering is off for `/api/`. |
| `docker-compose.yml` | Postgres + backend + frontend for running everything locally. |
| `docker/postgres/init-db.sh` | Creates the roles and databases the first time the Postgres container starts (same as `scripts/setup_postgres.sh`). |
| `.github/workflows/ci.yml` (`docker` job) | Builds both images on every push and checks they start, so a broken Dockerfile shows up as a red CI run. |

## Install Docker

You only need Docker to build and run the images **on your own computer**. For the free cloud deployment below, Render builds the images for you, so Docker on your laptop is optional.

**Option A (recommended): Docker Desktop on Windows**

1. Download and install Docker Desktop from <https://www.docker.com/products/docker-desktop/>.
2. Open Docker Desktop → **Settings → Resources → WSL integration** → turn on **Ubuntu** → **Apply & restart**.
3. In your Ubuntu terminal, check:
   ```bash
   docker --version
   docker compose version
   ```

**Option B: Docker Engine inside WSL** (no Windows app; needs your sudo password)

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER     # lets you run docker without sudo
# close and reopen the Ubuntu terminal (or run: wsl --shutdown in PowerShell), then:
sudo service docker start
docker run --rm hello-world
```

## Build each image separately

From the repository root:

```bash
docker build -t nl2sql-backend ./backend
docker build -t nl2sql-frontend ./frontend
docker images | grep nl2sql          # both should be listed
```

Run them on their own (useful for testing one image):

```bash
# backend, using your .env for settings. --network host lets it reach your local Postgres and Ollama.
docker run --rm --network host --env-file backend/.env nl2sql-backend

# frontend, forwarding /api to the backend above
docker run --rm --network host -e PORT=3000 -e BACKEND_URL=http://localhost:8000 nl2sql-frontend
```

Then open <http://localhost:3000>. Stop your `uvicorn` and `npm run dev` first: they use the same ports.

## Run everything locally with Docker Compose

Compose starts **its own Postgres** (separate from the one you installed), the backend and the frontend.

```bash
# 1. Stop the dev servers (uvicorn, npm run dev) so ports 8000 and 3000 are free.

# 2. Build and start all three containers in the background
docker compose up --build -d

# 3. First time only: load the data into the Compose Postgres
docker compose run --rm backend python scripts/load_domain_data.py --data /data
docker compose run --rm backend python scripts/init_app_db.py

# 4. Open the app
#    http://localhost:3000          UI
#    http://localhost:8000/docs     API docs
```

| Command | What it does |
|---|---|
| `docker compose ps` | List the containers and their status |
| `docker compose logs -f backend` | Follow the backend logs (Ctrl+C to stop following) |
| `docker compose restart backend` | Restart one container (e.g. after editing `backend/.env`) |
| `docker compose up --build -d` | Rebuild after code changes |
| `docker compose down` | Stop and remove the containers (data is kept) |
| `docker compose down -v` | Also delete the Compose database (starts fresh next time) |

**Which LLM does Compose use?** The backend reads `backend/.env`, so the same provider and model settings apply.

- **Gemini / OpenAI / other API**: works as-is.
- **Ollama on your computer**: by default Ollama only accepts connections from your computer itself, not from containers. Start it with `OLLAMA_HOST=0.0.0.0 ollama serve` (stop the running one first with `sudo systemctl stop ollama` or by closing it).

The Compose Postgres is on port **5433** of your computer (your own Postgres stays on 5432), with the same users and passwords as the local setup.

## Accounts to create

All are free, and none need a credit card at the time of writing. Free-tier limits change, so check each site.

| # | Service | What it is for | Sign up |
|---|---|---|---|
| 1 | **GitHub** | Your code; Render deploys from it | you already have this |
| 2 | **Google AI Studio** | Gemini API key (the deployed LLM; Ollama can't run on free hosting) | <https://aistudio.google.com> → **Get API key** |
| 3 | **Neon** | Hosted Postgres for the domain data and the app data | <https://neon.tech> (sign in with GitHub) |
| 4 | **Render** | Runs the backend and frontend from your GitHub repo | <https://render.com> (sign in with GitHub) |
| optional | **Groq** | Backup LLM key with a free tier | <https://console.groq.com> |
| optional | **Docker Hub** | Only if you want to publish images yourself; Render does not need it | <https://hub.docker.com> |

## Deploy for free: Neon + Render + Gemini

```mermaid
flowchart LR
    F["<b>Render</b><br/>frontend"]:::code --> B["<b>Render</b><br/>backend (Docker)"]:::code
    B --> N[("<b>Neon</b><br/>Postgres")]:::store
    B --> G["<b>Gemini</b> API"]:::llm
    classDef llm fill:#ede9fe,stroke:#7c3aed,color:#0f172a
    classDef code fill:#f1f5f9,stroke:#64748b,color:#0f172a
    classDef human fill:#fef3c7,stroke:#d97706,color:#0f172a
    classDef store fill:#e0f2fe,stroke:#0284c7,color:#0f172a
    classDef done fill:#dcfce7,stroke:#16a34a,color:#0f172a
```

### Step 1: Gemini key

In Google AI Studio, create an API key. Keep it private: it goes only into Render's settings (and your local `.env`), never into code or chat.

### Step 2: Neon database

1. Create a Neon **project** (choose a region near you, e.g. Singapore for India).
2. In **Databases**, create two databases: `supply_chain` and `analytics_app`.
3. Open **SQL Editor**, select the `supply_chain` database, and create the read-only role the SQL agent uses. Use a long random password (Neon rejects weak ones):
   ```sql
   CREATE ROLE sc_reader WITH LOGIN PASSWORD 'replace-with-a-long-random-password';
   ALTER ROLE sc_reader SET default_transaction_read_only = on;
   ALTER ROLE sc_reader SET statement_timeout = '30s';
   GRANT CONNECT ON DATABASE supply_chain TO sc_reader;
   ```
   Only if you want [data changes with approval](09-accounts-and-approvals.md), also create the role that applies them:
   ```sql
   CREATE ROLE sc_writer WITH LOGIN PASSWORD 'another-long-random-password';
   GRANT CONNECT ON DATABASE supply_chain TO sc_writer;
   ```
4. Click **Connect** to see the connection string of the owner role. It looks like:
   `postgresql://neondb_owner:PASSWORD@ep-xxxx.ap-southeast-1.aws.neon.tech/neondb?sslmode=require`

   For this app, add `+psycopg` after `postgresql` and change the database name at the end:

   | Setting | Value |
   |---|---|
   | `DOMAIN_ADMIN_URL` | `postgresql+psycopg://neondb_owner:PASSWORD@ep-xxxx…neon.tech/supply_chain?sslmode=require` |
   | `DOMAIN_READONLY_URL` | `postgresql+psycopg://sc_reader:READER_PASSWORD@ep-xxxx…neon.tech/supply_chain?sslmode=require` |
   | `APP_DATABASE_URL` | `postgresql+psycopg://neondb_owner:PASSWORD@ep-xxxx…neon.tech/analytics_app?sslmode=require` |

5. Load the data **from your computer** into Neon. Environment variables on the command line override `backend/.env` for that one command:
   ```bash
   cd ~/RAG_project/Graph-RAG-Driven-Natural-Language-to-SQL-Analytics-Platform/backend
   export DOMAIN_ADMIN_URL='postgresql+psycopg://neondb_owner:...@.../supply_chain?sslmode=require'
   export DOMAIN_READONLY_URL='postgresql+psycopg://sc_reader:...@.../supply_chain?sslmode=require'
   export APP_DATABASE_URL='postgresql+psycopg://neondb_owner:...@.../analytics_app?sslmode=require'
   # only with data changes: export DOMAIN_WRITE_URL='postgresql+psycopg://sc_writer:...@.../supply_chain?sslmode=require'
   uv run python scripts/load_domain_data.py
   uv run python scripts/init_app_db.py
   uv run python scripts/manage_users.py create YOUR_NAME --role admin    # your admin account
   unset DOMAIN_ADMIN_URL DOMAIN_READONLY_URL DOMAIN_WRITE_URL APP_DATABASE_URL   # back to your local databases
   ```

### Step 3: backend on Render (Docker)

1. Render dashboard → **New → Web Service** → connect your GitHub repo.
2. Settings:
   - **Language / Runtime**: Docker
   - **Root Directory**: `backend`
   - **Dockerfile Path**: `./Dockerfile`
   - **Instance type**: Free
3. **Environment variables** (Render → Environment):

   | Key | Value |
   |---|---|
   | `APP_DATABASE_URL` | Neon URL for `analytics_app` (from step 2) |
   | `DOMAIN_ADMIN_URL` | Neon URL for `supply_chain`, owner role |
   | `DOMAIN_READONLY_URL` | Neon URL for `supply_chain`, `sc_reader` role |
   | `DOMAIN_SCHEMA` | `supply_chain` |
   | `LLM_PROVIDER` | `gemini` |
   | `GEMINI_API_KEY` | your key |
   | `ROUTER_MODEL`, `SQL_MODEL`, `CHART_MODEL`, `INSIGHT_MODEL` | `gemini-2.5-flash` (or a newer model from [guide 5](05-configuration-and-models.md)) |
   | `AUTH_SECRET` | a long random text: `python3 -c "import secrets; print(secrets.token_urlsafe(48))"` |
   | `ALLOW_SIGNUP` | `false` if only people you add may use it |
   | `DOMAIN_WRITE_URL` | optional: Neon URL for `supply_chain`, `sc_writer` role |
   | `SCHEMA_CONTEXT_MODE` | `graph_rag` (without this the app sends the full schema and Graph RAG is off) |
   | `NEO4J_URI`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`, `NEO4J_DATABASE` | from your Neo4j Aura credentials |
   | `EMBEDDING_PROVIDER`, `EMBEDDING_MODEL` | `gemini`, `gemini-embedding-001` (Ollama is not available on Render) |
   | `CORS_ORIGINS` | `["https://YOUR-FRONTEND.onrender.com"]` (fill in after step 4; only needed for the static-site option) |

4. **Create Web Service**. When the log says the app started, open `https://YOUR-BACKEND.onrender.com/docs`.

5. **Rebuild the graph with the same embedding model**, once, from your computer. Vectors from different models cannot be
   compared, so a graph built with Ollama does not work with Gemini embeddings. Put `GEMINI_API_KEY` in `backend/.env`,
   then:
   ```bash
   cd backend
   EMBEDDING_PROVIDER=gemini EMBEDDING_MODEL=gemini-embedding-001 uv run python scripts/build_knowledge_graph.py
   ```
   Your laptop uses the same Aura graph, so set the same two values in your local `backend/.env`.

### Step 4: frontend on Render

Choose one.

**Option A: Static Site (recommended: free, served from a CDN, never sleeps)**

1. **New → Static Site** → same repo.
2. **Root Directory**: `frontend` · **Build Command**: `npm ci && npm run build` · **Publish Directory**: `dist`
3. Environment variable: `VITE_API_BASE` = `https://YOUR-BACKEND.onrender.com` (no trailing slash). The UI then calls the backend directly.
4. **Redirects/Rewrites** → add: Source `/*`, Destination `/index.html`, Action **Rewrite** (so page reloads work).
5. Back on the **backend** service, set `CORS_ORIGINS` to `["https://YOUR-FRONTEND.onrender.com"]` so the browser is allowed to call it.

**Option B: the frontend Docker image (nginx)**

1. **New → Web Service** → same repo → Runtime **Docker**, Root Directory `frontend`, Free instance.
2. Environment variable: `BACKEND_URL` = `https://YOUR-BACKEND.onrender.com`. nginx forwards `/api` there, so no CORS setting is needed.

Open the frontend URL, log in, and ask one of the example questions.

## Updating the live app

Render redeploys automatically on every `git push` to `main`. Nothing else to do.

## Costs and limits to know

- **Render free web services sleep** after about 15 minutes without visitors. The first visit afterwards takes up to a minute while the backend wakes up. The static site (option A) does not sleep.
- **Neon free tier** is far larger than this dataset (~80k rows).
- **Gemini free tier** has per-minute and per-day request limits. Each question uses about 3–4 model calls.
- **Anyone with the link can create an account** and use up your Gemini quota. Set `ALLOW_SIGNUP=false` so only people on the [employee list](09-accounts-and-approvals.md#the-employee-list) can join.

## Troubleshooting

| Problem | Likely cause and fix |
|---|---|
| Backend log: `connection refused` / `could not translate host name` | A database URL is wrong. Check it has `postgresql+psycopg://` and `?sslmode=require`. |
| UI loads but every request fails with a CORS error (browser console) | Static-site option: `CORS_ORIGINS` on the backend must exactly match the frontend URL, written as a JSON list `["https://..."]`. |
| UI shows "LLM unavailable" | Missing or wrong `GEMINI_API_KEY`, or a model name the provider doesn't have. Hover the Model dot in the top bar for details. |
| First request takes ~1 minute | The free backend was asleep. Normal on the free tier. |
| `docker compose` backend can't reach Ollama | Start Ollama with `OLLAMA_HOST=0.0.0.0 ollama serve`, or use an API provider. |
| `port is already allocated` | Your dev servers (uvicorn / `npm run dev`) or local Postgres are using the port. Stop them, or change the left-hand port in `docker-compose.yml`. |
