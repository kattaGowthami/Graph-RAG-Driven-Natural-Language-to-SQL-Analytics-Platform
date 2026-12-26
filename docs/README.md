# Documentation

![How Sift answers a question](images/architecture.svg)

Start here. Read the guides in order the first time; later, jump to the one you need.

| # | Guide | Read it when you want to know… |
|---|---|---|
| 1 | [Business overview](01-business-overview.md) | who would use this tool, and what every table and business term means |
| 2 | [How it works](02-how-it-works.md) | what happens between typing a question and seeing the chart: agents, streaming, safety, logging |
| 3 | [Codebase guide](03-codebase-guide.md) | what every folder and file is for |
| 4 | [Setup and commands](04-setup-and-commands.md) | how to install, run, test and troubleshoot: every command, plus what `uv`, `uv.lock` and the venv are |
| 5 | [Configuration and models](05-configuration-and-models.md) | every `.env` setting, which free local model to use, and exactly what to change to use Gemini, Claude, OpenAI, Groq or another database |
| 6 | [Docker and deployment](06-deployment.md) | how to run it in containers and put it online for free |
| 7 | [Graph RAG](07-graph-rag.md) | how the knowledge graph picks only the tables and columns each question needs, and the measured results |
| 8 | [Explanations you can trust](08-explanations.md) | how every number in an answer is computed, checked and explained |
| 9 | [Accounts and approvals](09-accounts-and-approvals.md) | login, roles, and how a person approves every data change before it is saved |

New here? The [feature list](features.md) shows everything the platform does on one page.

**What is Sift?** To *sift* means to go through a big pile and keep only what you need. Sift does that with data:

> Most company data sits in databases that only people who know SQL can use. With Sift, anyone can ask in plain English.
> A team of AI agents turns the question into SQL, runs it on the company database, draws a chart and explains the result.
> Every question, every agent call and every piece of feedback is stored, so the system can be measured and improved.
> **Graph RAG** makes the SQL agent work on big databases by sending it only the relevant parts of the schema, retrieved from a knowledge graph ([guide 7](07-graph-rag.md)).

