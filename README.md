# Agent Studio
 
A web app for creating fashion and lifestyle images with AI. Users describe the image they want, optionally add reference images (location, model, pose, lighting, clothing, things to avoid), and the app:
 
1. refines the text into a clean image prompt with a local LLM (Qwen via Ollama)
2. sends the prompt plus the reference images to Gemini to generate the image
3. saves everything to a local SQLite database
Each user has their own history, and an admin account can see every user's prompts and outputs.
 
 
## Features
 
- Email and password login (PBKDF2-hashed passwords, HttpOnly session cookies)
- Prompt with optional creative direction: location, model, mood, pose, lighting, clothing, aspect ratio, things to avoid
- Each field accepts text or reference images
- Local prompt refinement with Qwen; if Ollama is down, the fields are combined into a prompt the user can edit
- Image generation with Gemini, with the reference images labelled by field
- History page: every brief, reference image, refined prompt and generated image, searchable
- Admin page: usage stats, account list, and all users' prompts and outputs, filterable by user
- Runs on Windows or Linux; includes systemd and nginx configs for a server
## Tech stack
 
- Backend: Python, FastAPI, Uvicorn
- Frontend: plain HTML, CSS and JavaScript (no build step)
- Database: SQLite
- AI: Ollama (qwen3:4b) for prompt refinement, Google Gemini for image generation
## Project structure
 
```
server.py          web server and API routes
db.py              SQLite schema and queries
ai.py              Qwen refinement, Gemini generation, image upload checks
setup_admin.py     creates the admin account
static/            index.html, style.css, app.js
deploy/            systemd service and nginx config
.env.example       settings template
```
 
## Getting started
 
### Requirements
 
- Python 3.11 or newer
- [Ollama](https://ollama.com) with the model pulled: `ollama pull qwen3:4b`
- A Gemini API key
### Install
 
```bash
git clone https://github.com/<your-username>/<repo-name>.git
cd <repo-name>
 
conda create -n studio python=3.11 -y
conda activate studio
python -m pip install -r requirements.txt
```
 
(or use `python -m venv .venv` instead of conda)
 
### Configure
 
```bash
cp .env.example .env        # Windows: copy .env.example .env
```
 
Open `.env` and set `GEMINI_API_KEY`.
 
### Create the admin account
 
```bash
python setup_admin.py
```
 
### Run
 
```bash
python -m uvicorn server:app --host 0.0.0.0 --port 8000
```
 
Open http://localhost:8000. Make sure Ollama is running.
 
On Linux you can also use `./run.sh`, and on Windows `run.bat`.
 
## Settings
 
All settings are in `.env`:
 
| Key | Default | Description |
|---|---|---|
| GEMINI_API_KEY | | required for image generation |
| GEMINI_IMAGE_MODEL | gemini-3.1-flash-image | Gemini model used |
| OLLAMA_URL | http://127.0.0.1:11434/api/chat | Ollama endpoint |
| OLLAMA_MODEL | qwen3:4b | model used to refine prompts |
| STUDIO_ALLOW_SIGNUP | true | set false so only the admin can create accounts |
| STUDIO_COOKIE_SECURE | false | set true when served over HTTPS |
| STUDIO_SESSION_DAYS | 7 | how long logins last |
| STUDIO_MAX_REFERENCES | 10 | max reference images per brief |
| STUDIO_MAX_PER_FIELD | 3 | max images per creative-direction field |
| STUDIO_MAX_UPLOAD_MB | 10 | max size per image |
| STUDIO_DATA_DIR | ./data | where the database and images are stored |
 
## Deploying on Linux
 
1. Copy the project to `/opt/studio`, create a venv and install the requirements.
2. Copy `deploy/studio.service` to `/etc/systemd/system/`, edit the paths, then run `sudo systemctl enable --now studio`.
3. Copy `deploy/nginx.conf` to `/etc/nginx/sites-available/`, set your domain, enable it and reload nginx.
4. Add HTTPS with `sudo certbot --nginx -d your-domain.com`, then set `STUDIO_COOKIE_SECURE=true`.
If the site is public, set `STUDIO_ALLOW_SIGNUP=false` so strangers can't create accounts and use up your Gemini quota.
 
## Data
 
- Database: `data/studio.sqlite3` (tables: users, sessions, briefs, reference_images, generations)
- Reference images: `data/references/`
- Generated images: `data/images/`
You can open the database with [DB Browser for SQLite](https://sqlitebrowser.org). To back up, copy the `data` folder.
 
## Notes
 
- Generating images uses the Gemini API and may cost money depending on your plan.
- `.env` and `data/` are in `.gitignore`. Don't commit your API key or user data.
 
