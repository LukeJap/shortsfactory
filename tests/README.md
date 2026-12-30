# tests

Checks that the code still works. Run them all from the main folder:

```powershell
.\.venv\Scripts\python.exe -m pytest
```

Each file is named after what it checks. `conftest.py` points everything at a
temporary folder, so tests can never touch your saved work, and none of them can
start or stop Ollama.
