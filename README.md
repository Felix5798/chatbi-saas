# chatbi demo server

## Run

```powershell
cd d:\DevelopProject\chatbi\chatbi
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r .\requirements.txt
uvicorn main:app --host 127.0.0.1 --port 8000 --reload
```

## Project layout

- `api/testapi.py`: FastAPI app (demo endpoints)
- `main.py`: entrypoint that re-exports `app`

## Test

- Open Swagger UI: `http://127.0.0.1:8000/docs`

```powershell
# health check
curl http://127.0.0.1:8000/health

# echo
curl -X POST http://127.0.0.1:8000/echo -H "Content-Type: application/json" -d "{\"msg\":\"hi\"}"
```

