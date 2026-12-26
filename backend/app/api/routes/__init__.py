"""HTTP routes, one module per topic. `all_routers` is what the app mounts."""

from app.api.routes import analytics, auth, changes, chat, employees, health, memory, runs, sessions

all_routers = [m.router for m in (auth, employees, sessions, memory, chat, runs, changes, analytics, health)]
