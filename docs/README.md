# Documentation

Start here. Read the guides in order the first time; later, jump to the one you need.

| # | Guide | Read it when you want to know… |
|---|---|---|
| 1 | [Business overview](01-business-overview.md) | what a supply chain is, who would use this tool, and what every table and business term means |
| 2 | [How it works](02-how-it-works.md) | what happens between typing a question and seeing the chart: agents, streaming, safety, logging |
| 3 | [Codebase guide](03-codebase-guide.md) | what every folder and file is for |
| 4 | [Setup and commands](04-setup-and-commands.md) | how to install, run, test and troubleshoot: every command, plus what `uv`, `uv.lock` and the venv are |
| 5 | [Configuration and models](05-configuration-and-models.md) | every `.env` setting, and exactly what to change to use Gemini, Claude, OpenAI, Groq or another database |

The short version of the project:

> A person types a business question in plain English ("Which carriers deliver late most often?").
> A team of AI agents turns it into SQL, runs it on the company database, draws a chart and explains the result.
> Every question, every agent call and every piece of feedback is stored, so the system can be measured and improved.
> **Graph RAG** makes the SQL agent work on big databases by sending it only the relevant parts of the schema, retrieved from a knowledge graph ([guide 7](07-graph-rag.md)).

