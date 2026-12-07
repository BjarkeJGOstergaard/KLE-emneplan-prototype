# ADR 0001: Monorepo Architecture

## Status
Accepted

## Context
The KLE case requires a micro web application with Vue.js (frontend) and FastAPI (backend), runnable via `docker compose up`. The decision is whether to use a single repository (monorepo) or separate repositories for frontend and backend.

## Decision
Use a **monorepo** with a single `docker-compose.yml` at the root orchestrating both services.

## Consequences

### Positive
- Single `docker compose up` starts everything — matches the case requirement exactly
- Simpler dependency management for an 8-hour prototype
- Shared TypeScript types possible via a `shared/` package if needed
- Easier to refactor across the boundary during rapid prototyping
- Single Git history, single PR, simpler CI/CD

### Negative
- Frontend and backend are coupled in deployment (but acceptable for a prototype)
- Larger clone size (negligible for this scope)
- If the prototype grows into a product, extraction to separate repos will be needed

## Alternatives Considered
- **Separate repos**: Each with own Dockerfile, composed via a third repo or docker-compose override. Rejected: adds complexity, violates "docker compose up" simplicity requirement.

## Notes
This decision is specific to the prototype phase. If the solution evolves beyond the case, re-evaluate.