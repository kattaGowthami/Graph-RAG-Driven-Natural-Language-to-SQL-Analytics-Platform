# 9. Accounts, roles and approved data changes

Questions are always read-only. This guide covers the other path: logging in, who may ask for a data change, and how a
person approves it before anything is saved.

## Roles

| Role | Ask questions | Request a data change | Approve, edit or reject requests | Manage roles |
|---|---|---|---|---|
| **viewer** (new accounts, unless the employee list says otherwise) | yes | no | no | no |
| **editor** | yes | yes | no | no |
| **admin** | yes | yes | yes, but not their own or ones they edited | yes |

Every change involves two people: an admin cannot approve their own request, or a request whose SQL they edited (another
admin has to). So have at least two admins. For a single-person demo, set
`ALLOW_SELF_APPROVAL=true`.

## Set it up

```bash
bash scripts/setup_data_changes.sh       # creates the sc_writer database role, fills in backend/.env (asks for sudo)
cd backend
uv run uvicorn app.main:app --reload --port 8000
```

Then create your account in the app and make it the first admin from the terminal. The app never makes an admin by
itself, so nobody can become one just by signing up first:

```bash
uv run python scripts/manage_users.py role YOUR_USERNAME admin
uv run python scripts/manage_users.py list
```

## The employee list

An admin adds employees under **People**: name, username and role. This can be done before the person has an account.

```mermaid
flowchart LR
    S["Someone creates an account<br/>with a username and a password"] --> Q{"Is the username on<br/>the employee list?"}
    Q -- yes --> R["Gets the role<br/>from the list"]
    Q -- no --> V["Becomes a viewer"]
    R --> A["An admin can change<br/>any role later"]
    V --> A
```

- The list (`app.employees`) and the account always change together.
- Removing someone from the list keeps their account, as a viewer.
- An admin cannot change or remove their own role, so there is always one admin left.
- With `ALLOW_SIGNUP=false`, only people on the list can create an account.

To add many people at once, make a file with the columns `name,username,role` and run:

```bash
uv run python scripts/manage_users.py import employees.csv
```

**Limit to know:** the app cannot check who is typing a username. Someone who guesses a listed username could sign up first
and get its role. To be safe, list people as viewers and raise the role once you know the account is theirs, or create the
account yourself with a first password: `uv run python scripts/manage_users.py create USERNAME --role admin`.

An account without a password (from before passwords existed) needs one before it can log in:
`uv run python scripts/manage_users.py password USERNAME`.

Without `DOMAIN_WRITE_URL` the app stays fully read-only and refuses every change request.

## What happens to a request

```mermaid
sequenceDiagram
    autonumber
    actor E as Editor
    participant A as App and agents
    participant DB as Business database
    actor M as Admin (another person)
    E->>A: "Set the credit limit of customer 5 to 60000"
    A->>A: Check the role, write one edit, check it is safe
    A->>DB: Try the edit in a transaction
    DB-->>A: Rows before and after
    A->>DB: ROLL BACK (nothing is saved)
    A-->>E: Request created, waiting for approval
    M->>A: Open the request: rows, SQL and who asked
    alt Approve
        A->>DB: Lock the rows and run it again
        Note over A,DB: Saved only if the rows still match the preview
    else Edit the SQL
        A->>DB: Same checks and a new preview
        Note over A,M: A different admin must approve it
    else Reject
        Note over A,M: Closed, nothing changed
    end
```

Before the preview, plain code checks the edit: one table, a `WHERE` is required, known tables only, and every value must
come from the user's own words.

## What protects the data

| Risk | Protection |
|---|---|
| The model writes something dangerous | Only one simple `INSERT`, `UPDATE` or `DELETE` on one known table. `UPDATE` and `DELETE` need a `WHERE`. |
| The model invents a value | Every number and text in the SQL must come from the user's words. If not, the app asks: "What should the credit limit be?" |
| It would change too much | At most `MAX_CHANGE_ROWS` (50) rows per request. |
| The data changed between preview and approval | Rows are locked and compared. If anything differs, nothing is applied and the preview is refreshed. |
| Two admins approve at once, or one clicks twice | The request is locked while it is handled, so it is applied once. |
| Someone approves a version they have not seen | An approval names the version on screen. It is refused if the SQL was edited since. |
| A check has a bug | The `sc_writer` database role can change rows but cannot create, alter or drop tables. Questions use a different, read-only role. |
| "Who changed this?" | `app.change_requests` and `app.change_events` record who asked, edited and approved, when, and with which SQL. |

**Limits to know**

- Data changes work on PostgreSQL only.
- An applied change has no undo button. The old values stay in the request history, so you can ask for them back.
- If the server stops in the middle of applying, the request stays "Being applied". It is never retried by itself: look
  at the row, then make a new request if needed.

## Login

- Passwords are stored as Argon2 hashes, never as text.
- After login the browser gets a signed token that is valid for `AUTH_TOKEN_HOURS` (12). Set `AUTH_SECRET`, or everyone
  has to log in again after each backend restart.
- Roles are read from the database on every request, so a role change works immediately.
- Changing a password logs out all other devices. Eight wrong passwords block that username for 5 minutes.
- Forgotten password: `uv run python scripts/manage_users.py password USERNAME`.

## Asking back when something is unclear

If a message has no clear meaning ("show me the performance"), or a change has no value, the app asks one short question
and combines your answer with the original message. It does not ask twice in a row about a question. Small local models
rarely ask on their own, so the most common vague messages are also caught in code.

## Where it is in the code

| File | Role |
|---|---|
| `backend/app/services/auth.py`, `app/api/routes/auth.py` | passwords, tokens, sign-up, login, roles |
| `backend/app/services/sql_validator.py` | checks for questions (`validate_sql`) and changes (`validate_change`, `values_not_from_user`) |
| `backend/app/graph/nodes.py` | `change_agent`, `preview_change`, clarifying questions |
| `backend/app/datasources/change_writer.py` | the only code that can change business data |
| `backend/app/services/change_requests.py`, `app/api/routes/changes.py` | edit, approve, reject, history |
| `frontend/src/components/ChangeCard.tsx`, `ChangesView.tsx`, `PeopleView.tsx`, `AccountView.tsx` | the screens |
| `backend/app/services/employees.py`, `app/api/routes/employees.py` | the employee list and the role each username gets |
