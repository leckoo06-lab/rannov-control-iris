Set-Location C:\RannovControl
& .\.venv\Scripts\python.exe -m uvicorn server.main:app --host 0.0.0.0 --port 8765 *> C:\RannovControl\logs\servidor.log