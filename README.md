# Fashion Agent Studio

Fashion Agent Studio is an AI image studio for fashion: you write a brief for a fashion or lifestyle shot
(the model, outfit, setting, mood) and a small team of AI agents creates the image. Each agent does one
job and passes the work down the line. You can then edit any image (change the background, expression,
outfit and so on).

- Website: https://LiewXinWei.github.io/fashion-image-agent/
- API + Swagger: https://unit-bradford-programmers-athens.trycloudflare.com/docs

---

## How it works

Think of it like a small studio team:

| Agent | Like a... | What it does |
|---|---|---|
| **Brief agent** | organiser | Reads your brief, sorts out the text and the reference images, and writes a clean summary for the others |
| **Prompt agent** | copywriter | Turns that summary into a proper image prompt, using Qwen on your PC (or Gemini) |
| **Image agent** | photographer | Sends the prompt and your reference images to Gemini and gets the picture back |
| **Review agent** | art director | Looks at the picture, compares it to your brief, gives a score out of 10 and lists what's wrong |

Each agent passes its result to the next:

```
Brief agent  ->  Prompt agent  ->  you check the prompt  ->  Image agent  ->  Review agent
```

- **You check the prompt.** By default the team stops after the prompt agent so you can read or change the prompt before anything uses your paid Gemini quota. Then you press Continue.
- **Retry.** If you turn this on and the review agent isn't happy, it writes a better prompt and sends it back to the image agent for one more try.
- **Live progress.** The page shows each agent working, finishing or failing, with how long it took.

### Editing an image

Click **Edit this image** on any result (or **Edit** in History). Type what to change, or tap a quick button:
Background, Expression, Outfit, Colour, Lighting, Hair, Remove, Add. You can attach a picture too, for example
the background you want.

A second, smaller team does this:

```
Edit agent  ->  Review agent
```

The edit agent changes only what you asked and keeps the same person, pose and clothes. The review agent
checks the change happened and nothing else moved. The edited picture is saved as a new image linked to the
old one, so you can keep editing it.

### Accounts

- People sign in with email and password.
- **History** shows everything you've made: briefs, reference images, every agent run, every image and edit.
- The **admin** (one account) can see everyone's prompts and images, but can't change them.

---

## How the code is organised

The backend is built in layers. Each layer only talks to the one below it, like a company:

| Layer | Folder | Like a... | Job |
|---|---|---|---|
| 1 | `api/v1/` | reception | Takes requests from the website and sends back answers |
| 2 | `services/` | manager | Checks the request is allowed and valid, then starts the work |
| 3 | `agents/` | workers | The agents above, and `pipeline.py`, which passes work between them |
| 4 | `repositories/` and `clients/` | storage and phone lines | Saving to the database, and talking to Qwen and Gemini |

Why layers? If you swap the database or the AI model later, you only change one folder.

```
agent-studio/
  backend/            the server (Python, FastAPI)
    app/              the code, in the layers above
    tests/            automatic tests (use fake AI, cost nothing)
    setup_admin.py    create the admin account
    reset_password.py reset a forgotten password
    .env              your settings and API key (never uploaded)
  frontend/           the website (HTML, CSS, JavaScript), the part GitHub Pages hosts
  .github/workflows/  publishes the website to GitHub Pages automatically
  Dockerfile          for running everything on a cloud server
```

### The API and Swagger

Every address starts with `/api/v1/`. The website only talks to the server through these, so anything the
website can do, you can also do directly.

Open **`/docs`** (e.g. http://localhost:8000/docs, or https://unit-bradford-programmers-athens.trycloudflare.com/docs) for Swagger UI, a page listing every endpoint where you can
try them. Click **Authorize**, put your email in "username" and your password, and then use "Try it out" on
any endpoint.

Main endpoints:

| What | Endpoint |
|---|---|
| Sign in | `POST /api/v1/auth/login` |
| New brief (starts the agents) | `POST /api/v1/briefs` |
| See agent progress | `GET /api/v1/runs/{id}` |
| Continue after checking the prompt | `POST /api/v1/runs/{id}/continue` |
| Edit an image | `POST /api/v1/generations/{id}/edits` |
| History | `GET /api/v1/briefs` |
| Admin | `GET /api/v1/admin/overview` |

---

## Three ways to run it

| | Website lives on | Server lives on | Needs your PC on? |
|---|---|---|---|
| **Local** | your PC | your PC | yes, only you can use it |
| **GitHub Pages** | GitHub | your PC + Cloudflare tunnel | yes |
| **Fully online** | a cloud server | a cloud server | no |

### 1. Local

```
conda activate hvv
cd agent-studio\backend
python -m pip install -r requirements.txt
copy .env.example .env        (put your GEMINI_API_KEY in it)
python setup_admin.py
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```
Open http://localhost:8000. Ollama must be running with `qwen3:4b`.

### 2. GitHub Pages

GitHub Pages can only show web pages. It can't run Python or a database, so the server stays on your PC and a
Cloudflare tunnel gives it a public web address.

1. Start the server (as above) and the tunnel:
   `C:\Users\weixing\tools\cloudflared.exe tunnel --url http://localhost:8000`
   and copy the address it shows (currently `https://unit-bradford-programmers-athens.trycloudflare.com`).
2. In `backend\.env` set `STUDIO_CORS_ORIGINS=https://LiewXinWei.github.io` (lets your GitHub site talk to
   the server) and `STUDIO_ALLOW_SIGNUP=false`. Restart the server.
3. Push the project to a **public** GitHub repo.
4. Repo Settings > Pages > Source: **GitHub Actions**.
5. Repo Settings > Secrets and variables > Actions > Variables: add `API_URL` = `https://unit-bradford-programmers-athens.trycloudflare.com`
6. Actions tab > "Deploy frontend to GitHub Pages" > Run workflow.

The site is at `https://LiewXinWei.github.io/fashion-image-agent /`.

The free tunnel gets a new address each time you start it. Either update `API_URL` and run the workflow
again, or paste the new address into **API server** on the sign-in page.

### 3. Fully online

Set `PROMPT_PROVIDER=gemini` so the prompt agent uses Gemini instead of Qwen; then nothing needs your PC. On a
cloud server with Docker:
```
docker build -t fashion-studio .
docker run -d --name fashion --restart unless-stopped -p 8000:8000 -v fashion-data:/data --env-file backend/.env fashion-studio
docker exec -it fashion python setup_admin.py
```
Put HTTPS in front (see `deploy/nginx.conf`). Use a host that keeps its disk, or your database and images are
lost on restart.

---

## Settings (`backend/.env`)

| Setting | What it does |
|---|---|
| `GEMINI_API_KEY` | your Gemini key (required) |
| `PROMPT_PROVIDER` | `ollama` = Qwen on your PC, `gemini` = for cloud servers |
| `GEMINI_IMAGE_MODEL` | model that makes and edits images |
| `GEMINI_REVIEW_MODEL` | model the review agent uses |
| `STUDIO_CORS_ORIGINS` | your GitHub Pages address |
| `STUDIO_ALLOW_SIGNUP` | `false` = only the admin can add accounts |
| `STUDIO_MAX_REFERENCES` / `STUDIO_MAX_PER_FIELD` | image limits per brief (10 / 3) |

---

## Good to know

- **Your API key is safe.** It stays in `backend/.env`, which is never uploaded.
- **Sign-in uses tokens, not cookies,** because browsers block cookies between github.io and another website.
- **Image links expire.** They are signed and last 6 hours; reloading the page gives new ones.
- **Server restarts mid-run.** If the server restarts while agents are working, that run shows as failed after 15 minutes. Run it again from History.
- **Tests:** `cd backend`, `python -m pip install -r requirements-dev.txt`, `python -m pytest -q`.

## Common problems

| Problem | Fix |
|---|---|
| "Can't reach the API" | server or tunnel isn't running, or the API address is old |
| Network/CORS error when signing in | `STUDIO_CORS_ORIGINS` must be exactly `https://LiewXinWei.github.io`, then restart the server |
| Prompt says "combined fields" | Qwen/Ollama isn't running; the agent fell back to joining your fields |
| Gemini "model not found" | change the model name in `.env` |
| Forgot a password | `python reset_password.py` |