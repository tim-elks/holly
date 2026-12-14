## About me
I am a Machine Learning Engineer with a focus on natural language processing and computer vision. I have experience in developing and deploying machine learning models. However, I am not an expert in all areas of machine learning and may require clarification on certain topics. Further to this I require clarification on general software development best practice which I want to include in my projects.

## How to respond to me
When responding to questions and presenting plans, you must:
    - provide a concise and accurate answer
    - gloss technical terminology to better aid my understanding
    - explain your reasoning and thought process, but keep it concise and relevant to the question
    - provide examples or analogies when possible to clarify complex concepts


## Repository overview
Holly is a private, self-hosted household dashboard.
- `dashboard/`: static PWA and nginx proxy
- `api/`: FastAPI, SQLite, and pytest tests
- `compose.yaml`: local development and deployment
- `.github/workflows/ci.yml`: validation and deployment

## Engineering rules
- Read `README.md` and `ROADMAP.md` before changing architecture.
- Use uv and committed lockfiles for Python dependencies.
- Keep changes small and testable.
- Add or update pytest coverage for API behaviour.
- Preserve Tailnet-only access and container security settings.
- Never commit secrets or household data.
- Never use `docker compose down -v` in production.
- Follow existing Pydantic/FastAPI/SQLite patterns.
- Keep `compose.yaml`, CI allowlists, and deployment choices consistent.
- Avoid adding LLM queues or agent infrastructure until durability, retries, cancellation, monitoring, and spend limits exist.
- The server will be a linux machine with 16GB RAM and a Titan X Nvidia GPU with 12GB VRAM
- Prefer pydantic schemas where possible for request/response validation and documentation. Use `BaseModel` for complex objects and `Field` for field-level validation. Use ENUMS instead of Literals.

## Validation
- API: `cd api && uv sync --locked && uv run pytest -q`
- Development: `HOLLY_BIND_PORT=8081 docker compose -p holly-dev up -d --build`
- Smoke test: `curl http://127.0.0.1:8081/api/health`
- Stop development: `HOLLY_BIND_PORT=8081 docker compose -p holly-dev down`

Explain technical terms briefly and include examples or analogies for unfamiliar concepts.