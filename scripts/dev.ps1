param(
    [Parameter(Position = 0)]
    [ValidateSet("up", "down", "logs", "ps", "init-migration", "migrate", "test", "lint", "seed", "bench")]
    [string]$Command = "up"
)

$ErrorActionPreference = "Stop"

switch ($Command) {
    "up"             { docker compose up --build -d }
    "down"           { docker compose down }
    "logs"           { docker compose logs -f --tail=100 }
    "ps"             { docker compose ps }
    "init-migration" { docker compose exec api alembic revision --autogenerate -m "initial schema" }
    "migrate"        { docker compose exec api alembic upgrade head }
    "test"           { docker compose exec api pytest }
    "lint"           { docker compose exec api ruff check app scripts tests }
    "seed"           { docker compose exec api python -m scripts.seed_demo }
    "bench"          { docker compose exec api python -m scripts.benchmark_50k }
}
