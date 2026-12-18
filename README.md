# LUMORA AI

**Your Knowledge. Your Questions. One AI.**

LUMORA AI is a React + Vite frontend with a Flask backend. It includes a searchable 104-question Knowledge Base (8 categories, 13 questions each), a conversational Ask Anything interface, optional PDF knowledge uploads, analytics, voice input/output, and light/dark themes.

## What answers questions?

- **Saved Knowledge Base:** The bundled FAQs can be searched and viewed without an AI provider. The same 104 entries are included in `backend/data/faqs.json` and `frontend/public/faqs.json`.
- **Ask Anything:** Questions outside the saved FAQs are sent to a configured generative AI provider. The backend supports local Ollama first and an optional OpenAI-compatible API provider second. The app cannot generate new answers when neither provider is available.
- **Local AI:** Install Ollama and download `qwen2.5:3b` once. After the model is downloaded, inference can run locally.
- **Hosted AI:** Set `OPENAI_API_KEY` (and optionally `OPENAI_MODEL` / `OPENAI_BASE_URL`) in `backend/.env`. Never put API keys in frontend files or commit `.env`.

## Run on Ubuntu/Linux

Requirements: Python 3, `python3-venv`, Node.js and npm. First-time dependency installation requires internet.

1. Extract the ZIP. Open the extracted `lumora-ai` folder in VS Code.
2. Terminal 1 (backend):

```bash
./run_backend.sh
```

3. Terminal 2 (frontend):

```bash
./run_frontend.sh
```

4. Open **http://localhost:5174**. Backend API: **http://localhost:5001/api**.

The launch scripts create local `.env` files from the examples. The frontend calls the Flask API at `http://localhost:5001/api`. Vite starts on port 5174 and automatically selects the next available port if needed. Keep the backend on port 5001 unless you also update `frontend/.env`. If port 5001 is already occupied, stop the old backend process before starting this one.

If the page looks blank after replacing an older build, hard-refresh with `Ctrl+Shift+R`. This version removes the old service-worker cache and displays a recovery screen instead of failing silently if React encounters a render error. If `npm` or `pip` reports DNS/network errors, fix the computer's internet connection and rerun the launcher; first-time dependencies must be downloaded.

## Enable local Ask Anything with Ollama

```bash
curl -fsSL https://ollama.com/install.sh | sh
ollama pull qwen2.5:3b
```

Keep Ollama running, then restart the LUMORA backend. The first model download requires internet; subsequent local inference can work offline. Model speed and quality depend on your computer's memory and hardware.

## Enable hosted AI instead

Edit `backend/.env` and set `OPENAI_API_KEY` to your provider key. The backend keeps this key private. Restart the backend after changing it. A hosted provider generally requires an internet connection and may incur usage charges.

## GitHub safety

Commit the source code, JSON Knowledge Base, scripts and `.env.example` files. Do **not** commit `backend/.env`, `frontend/.env`, API keys, `backend/lumora.db`, uploaded private documents, `.venv`, `node_modules` or `frontend/dist`. These are covered by `.gitignore`.

## Important deployment note

This package is configured for local development. Publishing the source to GitHub does not itself host the website or AI model. For public multi-user use, deploy the frontend and Flask backend to hosting, configure a server-side AI provider, use HTTPS, set strong secrets, and add proper per-user authentication, rate limiting and data isolation before storing personal conversations. The current app is login-free and is not a secure multi-user production service.
