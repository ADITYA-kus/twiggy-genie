set -eu
python -m alembic upgrade head
if [ "${LOCAL_COMMERCE_ROLE:-}" = "true" ]; then
    python -m scripts.local_role
fi
if [ -n "${SEED_FILE:-}" ]; then
    python -m scripts.seed "$SEED_FILE" --dataset "${DATASET:-demo}"
fi
exec python -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
