# ClassPulse

Dockerized smart-classroom platform for **5s anti-proxy QR attendance**, **computer-vision headcounting**, **live polls & Q&A**, **AI lecture summaries**, and **comparative vs. final homework grading**.  
See the [Narrated Product Walkthrough Video](demo_walkthrough.mp4) (`1080p`, Lecturer Desktop/Projector/Phone Cam & Student Mobile/Web) and [Live API Reference](docs/api_reference.md).

---

## 1. Quick Start

### Option A — Docker Compose *(Recommended)*
```bash
cp .env.example .env        # Configure SECRET_KEY & optional GEMINI_API_KEY
docker compose up --build   # Or double-click start.bat on Windows
```
- **Lecturer Portal:** `http://localhost:5000` (or the `https://*.trycloudflare.com` URL printed by `classpulse_tunnel`).

### Option B — Local Python 3.12
```bash
pip install -r requirements.txt
cp .env.example .env
python run.py
```

---

## 2. Environment Keys & Where to Get Them

Edit `.env` (copied from [`.env.example`](.env.example)):

| Variable | Required? | Purpose | Where to Get It |
| :--- | :---: | :--- | :--- |
| `SECRET_KEY` | **Yes** | Signs QR tokens & session cookies (`>=32` chars in prod) | Run: `python -c "import secrets; print(secrets.token_hex(32))"` |
| `GEMINI_API_KEY` | Optional | AI lecture audio/video summaries & deep homework review | Free key at [Google AI Studio](https://aistudio.google.com/apikey) *(falls back locally if empty)* |
| `PUBLIC_BASE_URL` | Optional | Override public HTTPS base URL embedded in QR codes | Auto-detected from request / Cloudflare Quick Tunnel if empty |
| `ENABLE_DEMO_SEED` | Optional | Set `true` only if you want sample demo courses on empty DB | Local flag (default `false` for clean slate) |

---

## 3. Features & How to Use

| Feature | Lecturer Flow (`/teacher/login` -> `/teacher`) | Student Flow (`/student` or Scan QR) |
| :--- | :--- | :--- |
| **Courses & Rosters** | Create course + lectures, import `.csv`/`.xlsx` rosters, approve pending students, assign TAs. | Sign in with **Full Name + ID Number**; join via **Course Number** or QR scan. |
| **QR Attendance & CV Headcount** | Open **Projector QR**; snap photo via **Upload / Webcam / Phone Cam QR** (`+1/-1` stepper); export `.xlsx`/`.csv`. | Scan 5s projector QR (`cp_device` cookie auto-checks in on future lectures). |
| **Polls & Classroom Q&A** | Launch Poll Bank or 1-click Quick Polls; get **live Chrome red tab & toast alerts** while presenting slides; answer/pin Q&A & Offline Questions; popout Q&A view. | Vote live on phone (`poll:sync` survives sleep); post live or **Offline Questions**. |
| **AI Lecture Summaries** | Upload `.mp4`/`.mp3`/`.vtt`/`.md` -> review structured **Draft** -> click **Publish** (or **Unpublish** / **Delete**). | View published **Executive Summary / Topics / Actions / Transcript** in sidebar. |
| **Assignments** | Create assignment + rubric; grade **Final Submissions** (standalone AI score + file download). | Test drafts in **Comparative Practice** (private rank `1st Place`) before **Final Submit**. |

---

## 4. Run Tests

```bash
python run_all_tests.py             # Fast suite (Suites 1–10: backend, JS unit tests & diagnostics)
python run_all_tests.py --self-test # Non-destructive in-memory fault-localization demo
python run_all_tests.py --all --e2e # Full suite incl. @slow SCRFD/ffmpeg + Headless Chrome E2E
```

---

## 5. Engineering Documentation Chain

| Stage | Document | Answers |
| :--- | :--- | :--- |
| **1. SOW** | [Scope of Work](docs/scope_of_work_sow.md) | Why, what, priority tiers & boundaries |
| **2. SRS** | [Requirements & Use Cases](docs/software_requirements_specification_srs.md) | Functional/NFR specs (`REQ-01`–`16`, `UC-01`–`10`) |
| **3. SDD** | [Design & Architecture](docs/software_design_and_architecture.md) | System structure, 18-model ERD, security & tech stack |
| **4. EDD** | [Engineering Design](docs/engineering_design_edd.md) | Component internals, algorithms & AI pipelines |
| **5. API** | [API & WebSocket Reference](docs/api_reference.md) | Auth headers, REST endpoints & Socket.IO events |
| **6. STP/STD** | [Test Plan & Diagnostics](docs/software_test_plan_stp.md) | 10-suite test matrix, E2E & Fault Localization |
