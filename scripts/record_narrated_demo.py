#!/usr/bin/env python3
"""
ClassPulse Comprehensive Narrated Product Walkthrough (1920x1080 @ 24fps H.264 + AAC).

Produces `demo_walkthrough.mp4` in the project root with calm, natural English
voiceover (`edge-tts` `en-US-AndrewNeural` at -4% rate + SAPI fallback), explicit
device/role labels (`Lecturer Desktop`, `Classroom Projector`, `Lecturer Phone Camera`,
`Student Mobile App`, `Student Desktop Home`), realistic Chrome tab bar showing the live
red favicon alert while presenting slides, smooth animated typing & spotlight callouts,
and isolated temporary seed data leaving workspace `data/` untouched.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont
from werkzeug.serving import make_server

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app import create_app
from app.config import Config
from app.models import AttendanceRecord, ClassSession
from app.services.attendance_service import AttendanceService
from app.services.chat_service import ChatService
from app.services.course_service import CourseService
from app.services.homework_pipeline import HomeworkReviewService
from app.services.lecture_pipeline import LectureSummarizerService
from app.services.llm_client import GeminiStudioClient
from app.services.poll_service import PollService
from scripts.e2e_ui_verify import CDPDriver


# ---------------------------------------------------------------------------
# Video, Audio & Palette Constants
# ---------------------------------------------------------------------------

OUT_W = 1920
OUT_H = 1080
FPS = 24
DESKTOP_W = 1440
DESKTOP_H = 856
MOBILE_W = 390
MOBILE_H = 824

VOICE_NAME = "en-US-AndrewNeural"
VOICE_RATE = "-4%"
PAUSE_BETWEEN_BEATS_S = 0.35
MIN_TOTAL_S = 135.0
MAX_TOTAL_S = 245.0

BG_DARK = (11, 17, 32)
CARD_DARK = (19, 28, 49)
CHROME_BAR_BG = (30, 41, 59)
CHROME_TAB_ACTIVE = (248, 250, 252)
CHROME_TAB_IDLE = (51, 65, 85)
BORDER_SLATE = (51, 65, 85)
TEXT_WHITE = (248, 250, 252)
TEXT_DARK = (15, 23, 42)
TEXT_MUTED = (148, 163, 184)
ACCENT_INDIGO = (99, 102, 241)
ACCENT_PURPLE = (139, 92, 246)
ACCENT_EMERALD = (16, 185, 129)
ACCENT_SKY = (14, 165, 233)
ACCENT_AMBER = (245, 158, 11)
ACCENT_CORAL = (244, 63, 94)
ACCENT_RED = (220, 38, 38)


def _load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            "C:/Windows/Fonts/segoeuib.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ]
        if bold
        else [
            "C:/Windows/Fonts/segoeui.ttf",
            "C:/Windows/Fonts/arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ]
    )
    for path in candidates:
        if os.path.exists(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
    return ImageFont.load_default()


FONT_BRAND = _load_font(22, bold=True)
FONT_BADGE = _load_font(16, bold=True)
FONT_SMALL = _load_font(14, bold=True)
FONT_TAB = _load_font(14, bold=False)
FONT_TAB_BOLD = _load_font(14, bold=True)
FONT_CALLOUT = _load_font(16, bold=True)
FONT_CAPTION = _load_font(22, bold=True)
FONT_TITLE_XL = _load_font(54, bold=True)
FONT_TITLE_SUB = _load_font(25, bold=False)
FONT_CARD_H = _load_font(25, bold=True)
FONT_CARD_B = _load_font(21, bold=False)
FONT_SLIDE_H = _load_font(38, bold=True)
FONT_SLIDE_B = _load_font(22, bold=False)
FONT_SLIDE_CODE = _load_font(19, bold=False)


# ---------------------------------------------------------------------------
# Comprehensive 14-Beat Narration Script (Calm, Unhurried English)
# ---------------------------------------------------------------------------

NARRATION_BEATS: list[dict[str, str]] = [
    {
        "id": "01_intro_login",
        "chapter": "01 · LECTURER SIGN-IN & WORKSPACE",
        "caption": "Dr. Daniel Cohen signs in to an organized, full-viewport Lecturer Workspace.",
        "text": (
            "Welcome to ClassPulse, a complete platform for university classrooms and remote learning. "
            "Dr. Daniel Cohen begins on the Lecturer Desktop Web app, signing in to a clean full-viewport "
            "overview with all courses, lecture tools, and controls neatly organized in the sidebar."
        ),
    },
    {
        "id": "02_course_number_and_staff",
        "chapter": "01 · EXACT COURSE NUMBER, CSV ROSTER & STAFF",
        "caption": "Exact Course Number 'CS305' preserved; CSV roster import & TA access in CS101.",
        "text": (
            "When creating a new course, ClassPulse saves the exact course number you enter, such as CS305, "
            "with copyable codes right inside Course Details. Returning to CS101, Dr. Cohen can import a CSV "
            "or Excel roster and grant course-level Teaching Assistant access in seconds."
        ),
    },
    {
        "id": "03_student_join_approval",
        "chapter": "01 · COURSE NUMBER JOIN & ROSTER APPROVAL",
        "caption": "Student Yael requests join by Course Number -> Red Roster Alert -> Instant Approval.",
        "text": (
            "On her mobile phone, student Yael Mizrahi signs in and requests to join CS101 using the "
            "course number. A red alert counter lights up the Lecturer's Roster tab right away, letting "
            "Dr. Cohen review and approve her request with one click."
        ),
    },
    {
        "id": "04_projector_and_qr_checkin",
        "chapter": "02 · CLASSROOM PROJECTOR & 5s ANTI-PROXY QR",
        "caption": "Classroom Projector shows 5s rotating QR; Student Noa scans Name + ID to check in.",
        "text": (
            "During class, Dr. Cohen opens the Classroom Projector screen, displaying an anti-proxy QR code "
            "that rotates every five seconds. Student Noa Levi scans it on her phone, enters only her "
            "name and ID, and checks straight into Lecture Two while Excel and CSV exports stay one click away."
        ),
    },
    {
        "id": "05_phone_cam_headcount",
        "chapter": "02 · PHONE CAMERA PAIRING & SCRFD HEAD-COUNTING",
        "caption": "Phone Camera pairs via QR, runs SCRFD face detection (34 faces) & syncs +1/-1 adjustments.",
        "text": (
            "To verify classroom attendance, Dr. Cohen pairs his phone via the Headcount Camera QR code. "
            "Snapping a photo runs tiled face detection, identifying thirty-four students with green "
            "bounding boxes, plus quick plus-one or minus-one adjustments synced live to the desktop."
        ),
    },
    {
        "id": "06_discrepancy_alert",
        "chapter": "02 · ATTENDANCE DISCREPANCY & ROSTER ALERT",
        "caption": "38 QR check-ins exceed 34 detected heads -> Red Discrepancy Alert & Roster Approval.",
        "text": (
            "Because thirty-eight QR check-ins exceed the thirty-four detected faces, ClassPulse flashes "
            "red warning indicators and an approval banner inside both Attendance and the Course Roster, "
            "so the lecturer can audit and resolve the discrepancy immediately."
        ),
    },
    {
        "id": "07_live_polls",
        "chapter": "03 · LIVE LECTURE POLLS & QUICK CHECKS",
        "caption": "One-click Pulse Check & Poll Bank launch directly to Student Mobile phones.",
        "text": (
            "In the Polls tab, Dr. Cohen can launch saved questions or one-click pulse checks. "
            "Noa receives the live poll on her phone, submits her answer, and the desktop bar chart "
            "updates instantaneously until the lecturer reveals the final results."
        ),
    },
    {
        "id": "08_browser_tab_alert_presenting",
        "chapter": "03 · LIVE CHROME TAB ALERT WHILE PRESENTING",
        "caption": "Even while projecting slides in another Chrome tab, a red tab badge & count alert the lecturer!",
        "text": (
            "What happens when the lecturer is projecting slides in another Google Chrome tab? "
            "The moment a student sends a live question or comment from her phone, the ClassPulse browser tab "
            "lights up at the top with a bright red badge and unread count, plus an instant alert toast inside the app."
        ),
    },
    {
        "id": "09_qa_pin_reply_popout",
        "chapter": "03 · LIVE Q&A PINNING, FILTERING & POP-OUT",
        "caption": "Pin questions, filter Live vs. Offline threads, upvote on mobile & open Q&A Pop-Out.",
        "text": (
            "Inside Q and A, the lecturer filters live or offline threads, pins important questions to the top, "
            "and sends a reply that students see and upvote right away, or opens a dedicated Q and A pop-out "
            "window with one-click timeline export."
        ),
    },
    {
        "id": "10_lecture_summary_draft_publish",
        "chapter": "04 · LECTURE RECORDING SUMMARY & DRAFT PUBLISHING",
        "caption": "Upload recording -> Structured Executive Summary, Topics & Transcript -> Publish or Unpublish.",
        "text": (
            "After class, uploading a lecture recording or notes builds a structured Executive Summary, "
            "Key Topics, Action Items, and a collapsible timestamped transcript. Every summary remains private "
            "in Draft mode until published, with instant Unpublish and Delete sync."
        ),
    },
    {
        "id": "11_student_home_tree_dots",
        "chapter": "05 · REMOTE STUDENT WEB APP & NOTIFICATION TREE",
        "caption": "Remote home login (Name + ID only): dynamic greeting, indented sidebar tree & unread dots.",
        "text": (
            "Switching to the Student Desktop Web view from home, Noa signs in with just her name and ID, "
            "no QR code needed. She is welcomed by a time-of-day greeting, a three-section indented "
            "navigation tree, and multi-level red dots showing every new item."
        ),
    },
    {
        "id": "12_student_courses_offline_summaries",
        "chapter": "05 · ATTENDANCE LOG, OFFLINE Q&A & SUMMARIES",
        "caption": "Attendance %, Past Polls, Offline Question from home, and Course/Lecture grouped Summaries.",
        "text": (
            "Drilling into CS101, Noa reviews her attendance percentage, checks past lecture polls, and submits "
            "an offline question directly from home. Her Summaries tab groups every published study guide "
            "cleanly by course and lecture order."
        ),
    },
    {
        "id": "13_dual_assignments_comparative_final",
        "chapter": "05 · COMPARATIVE PRACTICE RANK VS. FINAL SUBMISSION",
        "caption": "Practice Draft unlocks private AI score & '1st Place' Rank; Final Submit goes to Lecturer.",
        "text": (
            "Inside Assignments, Noa first uploads a draft to Comparative Practice, receiving private AI "
            "rubric feedback, category metrics, and her ordinal class rank, First Place. Once polished, "
            "she uploads her official Final Submission for grading."
        ),
    },
    {
        "id": "14_lecturer_final_security_outro",
        "chapter": "05 · ISOLATED LECTURER GRADING & SECURITY",
        "caption": "Lecturer receives ONLY Final files & AI Rubric Review; built-in Security & Audit Trail.",
        "text": (
            "Back in the Lecturer portal, Dr. Cohen sees only official final submissions, standalone AI scores, "
            "and detailed rubric reviews—keeping practice drafts strictly private—alongside password security, "
            "all-device sign-out, and audit logs. ClassPulse keeps your entire course connected from start to finish."
        ),
    },
]


# ---------------------------------------------------------------------------
# Audio Synthesis & Master Track Assembly
# ---------------------------------------------------------------------------

def _ffprobe_duration(ffprobe_exe: str, path: Path) -> float:
    out = subprocess.check_output(
        [
            ffprobe_exe,
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        text=True,
    ).strip()
    return float(out)


def _find_ffprobe(ffmpeg_exe: str) -> str:
    probe = shutil.which("ffprobe")
    if probe:
        return probe
    candidate = Path(ffmpeg_exe).with_name("ffprobe.exe")
    if candidate.exists():
        return str(candidate)
    raise RuntimeError("ffprobe binary not found")


async def _render_edge_tts_batch(
    beats: list[dict[str, str]],
    out_dir: Path,
    rate: str,
) -> list[Path]:
    import edge_tts

    paths: list[Path] = []
    for beat in beats:
        mp3_path = out_dir / f"{beat['id']}.mp3"
        last_exc: Optional[Exception] = None
        for attempt in range(1, 6):
            try:
                comm = edge_tts.Communicate(beat["text"], VOICE_NAME, rate=rate)
                await asyncio.wait_for(comm.save(str(mp3_path)), timeout=15.0)
                if mp3_path.exists() and mp3_path.stat().st_size > 1000:
                    last_exc = None
                    break
            except Exception as exc:
                last_exc = exc
                await asyncio.sleep(0.8 * attempt)
        if last_exc is not None:
            raise last_exc
        await asyncio.sleep(0.25)
        paths.append(mp3_path)
    return paths


def _render_sapi_fallback(beats: list[dict[str, str]], out_dir: Path) -> list[Path]:
    ps_lines = [
        "Add-Type -AssemblyName System.Speech",
        "$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer",
        "try { $synth.SelectVoice('Microsoft Zira Desktop') } catch {}",
        "$synth.Rate = -1",
    ]
    paths: list[Path] = []
    for beat in beats:
        wav_path = out_dir / f"{beat['id']}.wav"
        paths.append(wav_path)
        escaped = beat["text"].replace("'", "''")
        ps_lines.append(f"$synth.SetOutputToWaveFile('{str(wav_path)}')")
        ps_lines.append(f"$synth.Speak('{escaped}')")
        ps_lines.append("$synth.SetOutputToNull()")
    ps_script = out_dir / "sapi_tts.ps1"
    ps_script.write_text("\n".join(ps_lines), encoding="utf-8")
    subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps_script)],
        check=True,
    )
    return paths


@dataclass
class TimedBeat:
    id: str
    chapter: str
    caption: str
    audio_path: Path
    speech_dur: float
    start_sec: float
    end_sec: float


def prepare_timed_narration(
    audio_dir: Path,
    ffmpeg_exe: str,
    ffprobe_exe: str,
) -> tuple[list[TimedBeat], Path, float]:
    """Synthesize calm English voiceover beats (-4% rate) and normalize loudness."""
    chosen_rate = VOICE_RATE
    raw_clips: list[Path] = []
    used_edge = False

    for rate_try in (VOICE_RATE, "+0%", "+3%"):
        try:
            raw_clips = asyncio.run(_render_edge_tts_batch(NARRATION_BEATS, audio_dir, rate_try))
            used_edge = True
        except Exception as exc:
            print(f"[TTS] edge-tts unavailable ({exc}), falling back to Windows SAPI...")
            raw_clips = _render_sapi_fallback(NARRATION_BEATS, audio_dir)
            break

        durations = [_ffprobe_duration(ffprobe_exe, p) for p in raw_clips]
        total_est = sum(durations) + PAUSE_BETWEEN_BEATS_S * len(durations) + 0.8
        chosen_rate = rate_try
        print(f"[TTS] edge-tts rate={rate_try} -> estimated duration={total_est:.2f}s")
        if total_est <= MAX_TOTAL_S:
            break

    sample_rate = 48000
    pcm_chunks: list[bytes] = []
    timed_beats: list[TimedBeat] = []
    cursor_s = 0.28
    pcm_chunks.append(b"\x00\x00" * int(round(cursor_s * sample_rate)))

    pause_bytes = b"\x00\x00" * int(round(PAUSE_BETWEEN_BEATS_S * sample_rate))

    for idx, (beat, clip_path) in enumerate(zip(NARRATION_BEATS, raw_clips)):
        wav_tmp = audio_dir / f"{beat['id']}_48k.wav"
        subprocess.run(
            [
                ffmpeg_exe, "-y", "-i", str(clip_path),
                "-ac", "1", "-ar", str(sample_rate), "-c:a", "pcm_s16le", str(wav_tmp),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        with wave.open(str(wav_tmp), "rb") as wf:
            frames_bytes = wf.readframes(wf.getnframes())
            speech_dur = wf.getnframes() / float(sample_rate)

        pcm_chunks.append(frames_bytes)
        tail_pause = PAUSE_BETWEEN_BEATS_S if idx < len(raw_clips) - 1 else 0.70
        pcm_chunks.append(pause_bytes if idx < len(raw_clips) - 1 else b"\x00\x00" * int(round(tail_pause * sample_rate)))

        start_s = cursor_s if idx > 0 else 0.0
        end_s = cursor_s + speech_dur + tail_pause
        timed_beats.append(
            TimedBeat(
                id=beat["id"],
                chapter=beat["chapter"],
                caption=beat["caption"],
                audio_path=wav_tmp,
                speech_dur=speech_dur,
                start_sec=start_s,
                end_sec=end_s,
            )
        )
        cursor_s = end_s

    raw_master = audio_dir / "master_raw.wav"
    with wave.open(str(raw_master), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"".join(pcm_chunks))

    norm_master = audio_dir / "master_norm.wav"
    subprocess.run(
        [
            ffmpeg_exe, "-y", "-i", str(raw_master),
            "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
            "-ar", str(sample_rate), "-ac", "2", str(norm_master),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    total_audio_dur = _ffprobe_duration(ffprobe_exe, norm_master)
    print(
        f"[TTS] Master track ready ({'edge-tts ' + chosen_rate if used_edge else 'SAPI'}): "
        f"{total_audio_dur:.2f}s across {len(timed_beats)} beats"
    )
    return timed_beats, norm_master, total_audio_dur


# ---------------------------------------------------------------------------
# Isolated Fictional Seed Server (Zero Writes to Real `data/`)
# ---------------------------------------------------------------------------

@dataclass
class DemoSeedInfo:
    base_url: str
    lecturer_user: str
    lecturer_pw: str
    ta_user: str
    cs101_id: int
    cs101_code: str
    cs101_l1_id: int
    cs101_l2_id: int
    cs101_l2_code: str
    cs101_assign1_id: int
    cs202_id: int
    cs202_assign1_id: int
    noa_name: str
    noa_sid: str
    yael_name: str
    yael_sid: str
    omer_name: str
    omer_sid: str


class NarratedDemoServer:
    """Isolated ClassPulse server seeded cleanly in a temporary directory."""

    def __init__(self) -> None:
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="cp_narr_srv_"))
        self.server = None
        self.thread = None
        self.app = None

    def start(self) -> DemoSeedInfo:
        db_path = self.tmp_dir / "narrated_demo.db"
        upload_dir = self.tmp_dir / "uploads"
        report_dir = self.tmp_dir / "reports"
        upload_dir.mkdir(parents=True, exist_ok=True)
        report_dir.mkdir(parents=True, exist_ok=True)

        cfg = Config(
            SECRET_KEY="classpulse-narrated-demo-secret",
            DATABASE_URL=f"sqlite:///{db_path.as_posix()}",
            UPLOAD_DIR=upload_dir,
            REPORT_DIR=report_dir,
            GEMINI_API_KEY="",
            ENABLE_CSRF=True,
            ENABLE_DEMO_SEED=False,
        )

        self.app = create_app(cfg, llm_client=GeminiStudioClient(api_key=""))
        self.server = make_server("127.0.0.1", 0, self.app, threaded=True)
        port = int(self.server.server_port)
        base_url = f"http://127.0.0.1:{port}"
        cfg.PUBLIC_BASE_URL = base_url
        self.app.config["PUBLIC_BASE_URL"] = base_url

        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline:
            try:
                if requests.get(f"{base_url}/healthz", timeout=1.0).status_code == 200:
                    break
            except Exception:
                pass
            time.sleep(0.1)

        with self.app.app_context():
            db = self.app.extensions["db_session"]
            qr_svc = self.app.extensions["qr_service"]
            device_mgr = self.app.extensions["device_mgr"]

            course_svc = CourseService(db=db)
            att_svc = AttendanceService(db=db, qr_service=qr_svc, device_mgr=device_mgr)
            poll_svc = PollService(db=db)
            chat_svc = ChatService(db=db)
            lec_svc = LectureSummarizerService(
                db=db, llm_client=self.app.extensions["llm_client"], upload_dir=upload_dir
            )
            hw_svc = HomeworkReviewService(db=db, llm_client=self.app.extensions["llm_client"])

            # Main Lecturer + TA account
            cohen = course_svc.register_lecturer(
                full_name="Dr. Daniel Cohen",
                username="daniel.cohen",
                email="daniel.cohen@university.edu",
                password="ClassPulse2026!",
                confirm_password="ClassPulse2026!",
                department="Computer Science",
            )
            course_svc.register_lecturer(
                full_name="Maya Sharon (TA)",
                username="maya.ta",
                email="maya.sharon@university.edu",
                password="ClassPulse2026!",
                confirm_password="ClassPulse2026!",
                department="Computer Science",
            )

            # CS101
            cs101 = course_svc.create_course(
                course_code="CS101",
                name="Introduction to Computer Science",
                department="Computer Science",
                semester="Fall 2026",
                lecturer_name=cohen.full_name,
                lecturer_id=cohen.id,
                initial_lecture_title="Lecture 1 — Algorithms & Big-O Complexity",
            )
            cs101_l1 = db.query(ClassSession).filter_by(course_id=cs101.id).first()
            assert cs101_l1 is not None
            cs101_l1.session_code = "CS101L1"
            db.commit()

            cs101_l2 = att_svc.create_session(
                title="Lecture 2 — Recursion & Graph Search",
                session_code="CS101L2",
                course_id=cs101.id,
            )

            # Students
            _, noa = course_svc.enroll_student_by_code(
                course_code="CS101",
                full_name="Noa Levi",
                email="noa.levi@university.edu",
                student_id_number="315928374",
                device_id="demo-noa-dev",
            )
            db.add(AttendanceRecord(session_id=cs101_l1.id, student_id=noa.id, device_id="noa-l1", is_late=False, token_bucket=0))

            _, omer = course_svc.enroll_student_by_code(
                course_code="CS101",
                full_name="Omer Katz",
                email="omer.katz@university.edu",
                student_id_number="209384712",
                device_id="demo-omer-dev",
            )
            db.add(AttendanceRecord(session_id=cs101_l1.id, student_id=omer.id, device_id="omer-l1", is_late=False, token_bucket=0))
            db.add(AttendanceRecord(session_id=cs101_l2.id, student_id=omer.id, device_id="omer-l2", is_late=False, token_bucket=0))

            # 36 seeded classmates in Lecture 2 so Noa's live scan yields 38 vs 34 faces
            for i in range(1, 37):
                _, classmate = course_svc.enroll_student_by_code(
                    course_code="CS101",
                    full_name=f"Student {i:02d}",
                    email=f"student{i:02d}@university.edu",
                    student_id_number=f"210000{i:03d}",
                    device_id=f"demo-c-{i}",
                )
                db.add(AttendanceRecord(session_id=cs101_l1.id, student_id=classmate.id, device_id=f"c-l1-{i}", is_late=False, token_bucket=0))
                db.add(AttendanceRecord(session_id=cs101_l2.id, student_id=classmate.id, device_id=f"c-l2-{i}", is_late=False, token_bucket=0))
            db.commit()

            # Past Poll (closed) + Draft Poll in Bank for live launch demo
            past_poll = poll_svc.create_poll(
                session_id=cs101_l2.id,
                question="What is the worst-case time complexity of Binary Search?",
                options=["O(log n)", "O(n)", "O(n log n)"],
                correct_index=0,
            )
            poll_svc.launch_poll(past_poll.id)
            poll_svc.cast_vote(past_poll.id, omer.id, 0)
            poll_svc.close_poll(past_poll.id)

            poll_svc.create_poll(
                session_id=cs101_l2.id,
                question="Which data structure drives Breadth-First Search?",
                options=["FIFO Queue", "LIFO Stack", "Min-Heap"],
                correct_index=0,
            )

            chat_svc.post_message(
                session_id=cs101_l2.id,
                author_name="Omer Katz",
                body="Does BFS guarantee shortest edge paths in unweighted graphs?",
                category="Question",
                student_id=omer.id,
            )

            art1 = lec_svc.summarize_session_recording(
                session_id=cs101_l1.id,
                transcript_text=(
                    "[00:00] Welcome to CS101 Lecture 1: Algorithms and Big-O Complexity.\n"
                    "[04:10] Asymptotic bounds compare growth rates independently of hardware constants.\n"
                    "[12:30] Divide-and-conquer halves input sizes recursively yielding O(n log n) sorting."
                ),
                source_type="upload",
            )
            lec_svc.publish_artifact(art1.id, publish=True)

            cs101_a1 = hw_svc.create_assignment(
                course_id=cs101.id,
                title="Ex1 — Recursive Binary Search & Graph BFS",
                rubric_text="Correctness & Base Case (40 pts), BFS Queue Traversal (35 pts), Clean Typing (25 pts)",
            )
            hw_svc.submit_homework(
                assignment_id=cs101_a1.id,
                student_id=omer.id,
                content_text=(
                    "def binary_search(arr, target):\n"
                    "    lo, hi = 0, len(arr) - 1\n"
                    "    while lo <= hi:\n"
                    "        mid = (lo + hi) // 2\n"
                    "        if arr[mid] == target: return mid\n"
                    "        if arr[mid] < target: lo = mid + 1\n"
                    "        else: hi = mid - 1\n"
                    "    return -1\n"
                ),
                submission_type="comparative",
            )
            hw_svc.submit_homework(
                assignment_id=cs101_a1.id,
                student_id=omer.id,
                content_text=(
                    "from collections import deque\n"
                    "def bfs_shortest(adj: dict[int, list[int]], start: int, goal: int) -> int:\n"
                    "    q = deque([(start, 0)])\n"
                    "    seen = {start}\n"
                    "    while q:\n"
                    "        u, d = q.popleft()\n"
                    "        if u == goal: return d\n"
                    "        for v in adj.get(u, []):\n"
                    "            if v not in seen:\n"
                    "                seen.add(v)\n"
                    "                q.append((v, d + 1))\n"
                    "    return -1\n"
                ),
                submission_type="final",
            )

            # CS202
            cs202 = course_svc.create_course(
                course_code="CS202",
                name="Data Structures & Algorithms",
                department="Computer Science",
                semester="Fall 2026",
                lecturer_name=cohen.full_name,
                lecturer_id=cohen.id,
                initial_lecture_title="Lecture 1 — Balanced Trees & Hash Maps",
            )
            cs202_l1 = db.query(ClassSession).filter_by(course_id=cs202.id).first()
            assert cs202_l1 is not None
            cs202_l1.session_code = "CS202L1"
            db.commit()

            for stu, dev in ((noa, "noa-202"), (omer, "omer-202")):
                course_svc.enroll_student_by_code(
                    course_code="CS202",
                    full_name=stu.full_name,
                    email=stu.email or "",
                    student_id_number=stu.student_id_number,
                    device_id=dev,
                )
            db.add(AttendanceRecord(session_id=cs202_l1.id, student_id=noa.id, device_id="noa-202-l1", is_late=False, token_bucket=0))
            db.commit()

            art202 = lec_svc.summarize_session_recording(
                session_id=cs202_l1.id,
                transcript_text=(
                    "[00:00] Today we cover AVL tree rotations and amortized hash table resizing.\n"
                    "[08:15] Left-Right double rotations restore balance factor in O(1) pointer updates.\n"
                    "[15:40] Load factor below 0.75 keeps lookup expected constant time."
                ),
                source_type="upload",
            )
            lec_svc.publish_artifact(art202.id, publish=True)

            cs202_a1 = hw_svc.create_assignment(
                course_id=cs202.id,
                title="Ex1 — AVL Rotations & Open Addressing",
                rubric_text="Rotation Invariants (50 pts), Collision Probing (50 pts)",
            )

            course_svc.enroll_student_by_code(
                course_code="CS202",
                full_name="Yael Mizrahi",
                email="yael.mizrahi@university.edu",
                student_id_number="318472910",
                device_id="demo-yael-dev",
            )

            return DemoSeedInfo(
                base_url=base_url,
                lecturer_user="daniel.cohen",
                lecturer_pw="ClassPulse2026!",
                ta_user="maya.ta",
                cs101_id=int(cs101.id),
                cs101_code="CS101",
                cs101_l1_id=int(cs101_l1.id),
                cs101_l2_id=int(cs101_l2.id),
                cs101_l2_code="CS101L2",
                cs101_assign1_id=int(cs101_a1.id),
                cs202_id=int(cs202.id),
                cs202_assign1_id=int(cs202_a1.id),
                noa_name="Noa Levi",
                noa_sid="315928374",
                yael_name="Yael Mizrahi",
                yael_sid="318472910",
                omer_name="Omer Katz",
                omer_sid="209384712",
            )

    def stop(self) -> None:
        if self.server is not None:
            try:
                self.server.shutdown()
                self.server.server_close()
            except Exception:
                pass
        shutil.rmtree(self.tmp_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# Headless Chrome CDP Helpers
# ---------------------------------------------------------------------------

def set_cdp_viewport(cdp: CDPDriver, width: int, height: int, scale: int = 1, mobile: bool = False) -> None:
    cdp.cdp_call(
        "Emulation.setDeviceMetricsOverride",
        {"width": width, "height": height, "deviceScaleFactor": scale, "mobile": mobile},
    )


def capture_pil(cdp: CDPDriver, expected_size: tuple[int, int]) -> Image.Image:
    res = cdp.cdp_call("Page.captureScreenshot", {"format": "png", "fromSurface": True})
    raw = base64.b64decode(res["data"])
    img = Image.open(io.BytesIO(raw)).convert("RGB")
    if img.size != expected_size:
        img = img.resize(expected_size, Image.Resampling.LANCZOS)
    return img


def get_el_rect(cdp: CDPDriver, selector: str) -> tuple[float, float, float, float]:
    pos = cdp.eval_js(
        f"""(() => {{
            const el = document.querySelector({json.dumps(selector)});
            if (!el) return null;
            el.scrollIntoView({{ block: 'nearest', inline: 'nearest' }});
            const r = el.getBoundingClientRect();
            return {{ x: r.left, y: r.top, w: r.width, h: r.height }};
        }})()"""
    )
    if not pos:
        return (600.0, 380.0, 200.0, 56.0)
    return (float(pos["x"]), float(pos["y"]), float(pos["w"]), float(pos["h"]))


def get_el_center(cdp: CDPDriver, selector: str) -> tuple[float, float]:
    x, y, w, h = get_el_rect(cdp, selector)
    return (x + w / 2.0, y + h / 2.0)


def click_el_js(cdp: CDPDriver, selector: str) -> tuple[float, float]:
    pos = get_el_center(cdp, selector)
    cdp.eval_js(
        f"""(() => {{
            const el = document.querySelector({json.dumps(selector)});
            if (el) el.click();
        }})()"""
    )
    time.sleep(0.16)
    return pos


def set_input_val(cdp: CDPDriver, selector: str, value: str) -> tuple[float, float]:
    pos = get_el_center(cdp, selector)
    cdp.eval_js(
        f"""(() => {{
            const el = document.querySelector({json.dumps(selector)});
            if (!el) return;
            el.focus();
            el.value = {json.dumps(value)};
            el.dispatchEvent(new Event('input', {{ bubbles: true }}));
            el.dispatchEvent(new Event('change', {{ bubbles: true }}));
        }})()"""
    )
    return pos


def set_file_input(cdp: CDPDriver, selector: str, file_path: Path) -> None:
    cdp.cdp_call("DOM.enable")
    doc = cdp.cdp_call("DOM.getDocument", {"depth": -1})
    q = cdp.cdp_call(
        "DOM.querySelector",
        {"nodeId": doc["root"]["nodeId"], "selector": selector},
    )
    node_id = int(q.get("nodeId") or 0)
    if not node_id:
        raise RuntimeError(f"File input not found: {selector}")
    cdp.cdp_call(
        "DOM.setFileInputFiles",
        {"files": [str(file_path.resolve())], "nodeId": node_id},
    )
    time.sleep(0.20)


def scroll_into_view(cdp: CDPDriver, selector: str, block: str = "center") -> None:
    cdp.eval_js(
        f"""(() => {{
            const el = document.querySelector({json.dumps(selector)});
            if (el) el.scrollIntoView({{ block: {json.dumps(block)}, behavior: 'instant' }});
        }})()"""
    )
    time.sleep(0.10)


def read_tab_meta(cdp: CDPDriver) -> tuple[str, Optional[Image.Image]]:
    info = cdp.eval_js(
        """(() => {
            const ic = document.getElementById('cp-favicon') || document.querySelector("link[rel*='icon']");
            return { title: document.title || 'ClassPulse', href: ic ? (ic.href || '') : '' };
        })()"""
    )
    title = str((info or {}).get("title") or "ClassPulse")
    href = str((info or {}).get("href") or "")
    icon_img: Optional[Image.Image] = None
    if href.startswith("data:image/") and "," in href:
        try:
            raw = base64.b64decode(href.split(",", 1)[1])
            icon_img = Image.open(io.BytesIO(raw)).convert("RGBA")
        except Exception:
            icon_img = None
    return title, icon_img


# ---------------------------------------------------------------------------
# Audio-Synchronized Compositor with Device Badges, Chrome Tab Bar & Spotlights
# ---------------------------------------------------------------------------

def render_mock_slides_image() -> Image.Image:
    """Create a realistic Lecture Slides presentation canvas for Chrome Tab 1."""
    img = Image.new("RGB", (DESKTOP_W, DESKTOP_H), (249, 250, 251))
    d = ImageDraw.Draw(img)
    # Subtle top slide header bar
    d.rectangle([0, 0, DESKTOP_W, 88], fill=(30, 41, 59))
    d.text((54, 24), "CS101 · Lecture 2: Recursion & Breadth-First Search", fill=TEXT_WHITE, font=FONT_CARD_H)
    d.rounded_rectangle([1200, 24, 1386, 62], radius=12, fill=(51, 65, 85))
    d.text((1232, 32), "Slide 14 / 28", fill=(226, 232, 240), font=FONT_BADGE)

    # Left slide content: Recursion Base Case
    d.rounded_rectangle([54, 126, 700, 796], radius=18, fill=(255, 255, 255), outline=(203, 213, 225), width=2)
    d.text((90, 160), "Base Case & Recursive Step", fill=TEXT_DARK, font=FONT_SLIDE_H)
    bullets = [
        "1. Every recursive call must narrow the problem bounds.",
        "2. Check termination before descending (lo > hi).",
        "3. Combine subproblem results in O(1) or O(n).",
        "4. BFS explores nodes layer by layer via FIFO queue.",
    ]
    yy = 236
    for b in bullets:
        d.ellipse([94, yy + 10, 106, yy + 22], fill=ACCENT_INDIGO)
        d.text((122, yy), b, fill=(51, 65, 85), font=FONT_SLIDE_B)
        yy += 56

    # Code block inside left slide card
    d.rounded_rectangle([90, 480, 664, 754], radius=14, fill=(15, 23, 42))
    code_lines = [
        "def binary_search(arr, target, lo, hi):",
        "    if lo > hi:          # base case",
        "        return -1",
        "    mid = (lo + hi) // 2",
        "    if arr[mid] == target:",
        "        return mid",
        "    return binary_search(...)",
    ]
    cy = 506
    for ln in code_lines:
        d.text((116, cy), ln, fill=(165, 243, 252), font=FONT_SLIDE_CODE)
        cy += 32

    # Right slide content: Visual BFS graph diagram
    d.rounded_rectangle([740, 126, 1386, 796], radius=18, fill=(255, 255, 255), outline=(203, 213, 225), width=2)
    d.text((776, 160), "Layer-by-Layer Traversal Tree", fill=TEXT_DARK, font=FONT_SLIDE_H)
    nodes = [
        (1063, 280, "S (d=0)"),
        (910, 430, "A (d=1)"),
        (1216, 430, "B (d=1)"),
        (820, 610, "C (d=2)"),
        (1000, 610, "D (d=2)"),
        (1216, 610, "Goal (d=2)"),
    ]
    edges = [(0, 1), (0, 2), (1, 3), (1, 4), (2, 5)]
    for u, v in edges:
        d.line([nodes[u][0], nodes[u][1], nodes[v][0], nodes[v][1]], fill=(148, 163, 184), width=4)
    for idx, (nx, ny, lbl) in enumerate(nodes):
        fill_c = ACCENT_EMERALD if idx == 5 else (ACCENT_INDIGO if idx == 0 else (224, 231, 255))
        txt_c = TEXT_WHITE if idx in (0, 5) else TEXT_DARK
        d.rounded_rectangle([nx - 66, ny - 30, nx + 66, ny + 30], radius=16, fill=fill_c, outline=ACCENT_INDIGO, width=2)
        d.text((nx - 42, ny - 10), lbl, fill=txt_c, font=FONT_CALLOUT)

    return img


class NarratedCompositor:
    """Renders 24fps composited frames with explicit device badges, Chrome tab bar & spotlights."""

    def __init__(self, raw_video_mp4: Path, ffmpeg_exe: str, total_audio_sec: float) -> None:
        self.raw_video_mp4 = raw_video_mp4
        self.total_audio_sec = total_audio_sec
        self.frames_written = 0

        self.chapter_label = "01 · LECTURER SIGN-IN & WORKSPACE"
        self.caption = "ClassPulse — Classroom Attendance, AI Summaries & Guided Grading"
        self.layout_mode = "desktop"  # "desktop" | "dual" | "title"

        self.desk_role = "LECTURER · DESKTOP WEB"
        self.desk_role_color = ACCENT_INDIGO
        self.mob_role = "STUDENT · MOBILE APP"
        self.mob_role_color = ACCENT_CORAL

        self.tab_mode = "normal"  # "normal" | "presenting_slides"
        self.tab_title = "ClassPulse — Lecturer Portal"
        self.tab_favicon: Optional[Image.Image] = None
        self.tab_alert_callout: str = ""

        self.cursor_x = 960.0
        self.cursor_y = 540.0
        self.cursor_visible = False

        self._desktop_img = Image.new("RGB", (DESKTOP_W, DESKTOP_H), (248, 250, 252))
        self._slides_img = render_mock_slides_image()
        self._mobile_img = Image.new("RGB", (MOBILE_W, MOBILE_H), (248, 250, 252))

        cmd = [
            ffmpeg_exe, "-y",
            "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
            "-s", f"{OUT_W}x{OUT_H}", "-r", str(FPS), "-i", "-", "-an",
            "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-pix_fmt", "yuv420p",
            str(self.raw_video_mp4),
        ]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)

        # Crisp non-overlapping layout boxes leaving room for device role badge + Chrome tab bar!
        self.desk_single_box = (240, 140, 1440, 856)
        self.dual_desk_box = (48, 150, 1320, 785)
        self.dual_mob_box = (1454, 146, 390, 824)

    def _screen_rect(self, target: str, bx: float, by: float, bw: float, bh: float) -> tuple[float, float, float, float]:
        if self.layout_mode == "desktop":
            ox, oy, w, h = self.desk_single_box
            sx, sy = w / DESKTOP_W, h / DESKTOP_H
            return (ox + bx * sx, oy + by * sy, bw * sx, bh * sy)
        if target == "desktop":
            ox, oy, w, h = self.dual_desk_box
            sx, sy = w / DESKTOP_W, h / DESKTOP_H
            return (ox + bx * sx, oy + by * sy, bw * sx, bh * sy)
        ox, oy, w, h = self.dual_mob_box
        sx, sy = w / MOBILE_W, h / MOBILE_H
        return (ox + bx * sx, oy + by * sy, bw * sx, bh * sy)

    def _screen_coords(self, target: str, bx: float, by: float) -> tuple[float, float]:
        x, y, _, _ = self._screen_rect(target, bx, by, 0, 0)
        return x, y

    def _draw_chrome_bars(self, draw: ImageDraw.ImageDraw) -> None:
        draw.rectangle([0, 0, OUT_W, 68], fill=CARD_DARK)
        draw.line([0, 68, OUT_W, 68], fill=BORDER_SLATE, width=2)
        draw.ellipse([30, 20, 58, 48], fill=ACCENT_INDIGO)
        draw.ellipse([38, 28, 50, 40], fill=ACCENT_EMERALD)
        draw.text((72, 21), "ClassPulse", fill=TEXT_WHITE, font=FONT_BRAND)

        pill_w = max(360, int(len(self.chapter_label) * 9.8) + 40)
        draw.rounded_rectangle([235, 16, 235 + pill_w, 52], radius=16, fill=(30, 41, 59), outline=ACCENT_INDIGO, width=2)
        draw.text((254, 24), self.chapter_label, fill=(199, 210, 254), font=FONT_BADGE)

        cur_s = self.frames_written / FPS
        frac = min(1.0, max(0.0, cur_s / max(1.0, self.total_audio_sec)))
        bar_x, bar_y, bar_w, bar_h = 1520, 29, 265, 10
        draw.rounded_rectangle([bar_x, bar_y, bar_x + bar_w, bar_y + bar_h], radius=5, fill=(30, 41, 59))
        if frac > 0.0:
            draw.rounded_rectangle(
                [bar_x, bar_y, bar_x + max(10, int(bar_w * frac)), bar_y + bar_h],
                radius=5,
                fill=ACCENT_EMERALD,
            )
        draw.text((1800, 22), f"{int(cur_s)}s / {int(round(self.total_audio_sec))}s", fill=TEXT_MUTED, font=FONT_BADGE)

        draw.rectangle([0, OUT_H - 72, OUT_W, OUT_H], fill=CARD_DARK)
        draw.line([0, OUT_H - 72, OUT_W, OUT_H - 72], fill=BORDER_SLATE, width=2)
        draw.text((48, OUT_H - 50), self.caption, fill=TEXT_WHITE, font=FONT_CAPTION)

    def _draw_browser_header(
        self,
        canvas: Image.Image,
        draw: ImageDraw.ImageDraw,
        ox: int,
        oy: int,
        w: int,
        role_text: str,
        role_color: tuple[int, int, int],
        pulse_phase: float = 0.0,
    ) -> None:
        # Device/Role label pill sits cleanly above Chrome tab strip
        badge_w = max(210, int(len(role_text) * 9.6) + 28)
        draw.rounded_rectangle([ox, oy - 64, ox + badge_w, oy - 38], radius=12, fill=role_color)
        draw.text((ox + 14, oy - 60), role_text, fill=TEXT_WHITE, font=FONT_SMALL)

        # Chrome Browser Tab Strip directly atop viewport frame
        strip_y1, strip_y2 = oy - 34, oy
        draw.rounded_rectangle([ox - 4, strip_y1, ox + w + 4, strip_y2 + 6], radius=10, fill=CHROME_BAR_BG, outline=BORDER_SLATE, width=2)

        if self.tab_mode == "presenting_slides":
            # Tab 1 (Active): CS101 Lecture Slides
            t1x1, t1x2 = ox + 10, ox + 265
            draw.rounded_rectangle([t1x1, strip_y1 + 4, t1x2, strip_y2 + 2], radius=8, fill=CHROME_TAB_ACTIVE)
            draw.rounded_rectangle([t1x1 + 10, strip_y1 + 10, t1x1 + 24, strip_y1 + 24], radius=3, fill=ACCENT_INDIGO)
            draw.text((t1x1 + 32, strip_y1 + 9), "CS101 Slides — Recursion", fill=TEXT_DARK, font=FONT_TAB_BOLD)

            # Tab 2 (Background): Live ClassPulse tab with real dynamic favicon + title!
            t2x1, t2x2 = t1x2 + 8, t1x2 + 295
            has_alert = "(" in self.tab_title or bool(self.tab_alert_callout)
            tab2_fill = (254, 242, 242) if has_alert else CHROME_TAB_IDLE
            tab2_text = (153, 27, 27) if has_alert else TEXT_WHITE
            draw.rounded_rectangle([t2x1, strip_y1 + 4, t2x2, strip_y2], radius=8, fill=tab2_fill)
            if self.tab_favicon is not None:
                ico = self.tab_favicon.resize((20, 20), Image.Resampling.LANCZOS)
                canvas.paste(ico, (t2x1 + 8, strip_y1 + 7), ico if ico.mode == "RGBA" else None)
            else:
                draw.ellipse([t2x1 + 10, strip_y1 + 9, t2x1 + 24, strip_y1 + 23], fill=ACCENT_RED if has_alert else ACCENT_INDIGO)
            clean_t = " ".join(re.sub(r"[^\x20-\x7E\u2014]", "", self.tab_title).split())
            short_t = (clean_t[:27] + "...") if len(clean_t) > 30 else clean_t
            draw.text((t2x1 + 34, strip_y1 + 9), short_t, fill=tab2_text, font=FONT_TAB_BOLD if has_alert else FONT_TAB)

            if self.tab_alert_callout:
                pw = 3 if int(pulse_phase * 2) % 2 == 0 else 2
                draw.rounded_rectangle([t2x1 - 3, strip_y1 + 1, t2x2 + 3, strip_y2 + 3], radius=10, outline=ACCENT_RED, width=pw)
                cbox_x = t2x2 + 22
                cbox_y = strip_y1 + 2
                cw = int(len(self.tab_alert_callout) * 9.0) + 30
                draw.rounded_rectangle([cbox_x, cbox_y, cbox_x + cw, cbox_y + 30], radius=9, fill=ACCENT_RED)
                draw.polygon([(cbox_x, cbox_y + 8), (cbox_x - 13, cbox_y + 15), (cbox_x, cbox_y + 22)], fill=ACCENT_RED)
                draw.text((cbox_x + 14, cbox_y + 5), self.tab_alert_callout, fill=TEXT_WHITE, font=FONT_CALLOUT)
        else:
            tx1, tx2 = ox + 10, ox + 320
            draw.rounded_rectangle([tx1, strip_y1 + 4, tx2, strip_y2 + 2], radius=8, fill=CHROME_TAB_ACTIVE)
            if self.tab_favicon is not None:
                ico = self.tab_favicon.resize((20, 20), Image.Resampling.LANCZOS)
                canvas.paste(ico, (tx1 + 8, strip_y1 + 7), ico if ico.mode == "RGBA" else None)
            else:
                draw.ellipse([tx1 + 10, strip_y1 + 9, tx1 + 24, strip_y1 + 23], fill=ACCENT_INDIGO)
            clean_t = " ".join(re.sub(r"[^\x20-\x7E\u2014]", "", self.tab_title).split())
            short_t = (clean_t[:30] + "...") if len(clean_t) > 33 else clean_t
            draw.text((tx1 + 34, strip_y1 + 9), short_t, fill=TEXT_DARK, font=FONT_TAB_BOLD)

    def _draw_cursor(self, canvas: Image.Image, ripple_r: float = 0.0, ripple_alpha: float = 0.0) -> None:
        if not self.cursor_visible:
            return
        draw = ImageDraw.Draw(canvas, "RGBA")
        cx, cy = int(round(self.cursor_x)), int(round(self.cursor_y))
        if ripple_r > 1.0 and ripple_alpha > 0.0:
            a = int(225 * ripple_alpha)
            draw.ellipse(
                [cx - ripple_r, cy - ripple_r, cx + ripple_r, cy + ripple_r],
                outline=(99, 102, 241, a),
                width=4,
            )
        pts = [
            (cx, cy), (cx, cy + 24), (cx + 7, cy + 19),
            (cx + 12, cy + 29), (cx + 16, cy + 27), (cx + 11, cy + 17), (cx + 19, cy + 17),
        ]
        draw.polygon(pts, fill=(15, 23, 42, 245), outline=(255, 255, 255, 255))

    def _compose_frame(
        self,
        ripple_r: float = 0.0,
        ripple_alpha: float = 0.0,
        spotlight: Optional[tuple[tuple[float, float, float, float], str, float]] = None,
    ) -> Image.Image:
        canvas = Image.new("RGB", (OUT_W, OUT_H), BG_DARK)
        draw = ImageDraw.Draw(canvas)
        pulse = (self.frames_written % 24) / 24.0

        if self.layout_mode == "desktop":
            ox, oy, w, h = self.desk_single_box
            draw.rounded_rectangle([ox - 4, oy - 4, ox + w + 4, oy + h + 4], radius=12, fill=(30, 41, 59), outline=BORDER_SLATE, width=2)
            desk_src = self._slides_img if self.tab_mode == "presenting_slides" else self._desktop_img
            canvas.paste(desk_src.resize((w, h), Image.Resampling.LANCZOS), (ox, oy))
            self._draw_browser_header(canvas, draw, ox, oy, w, self.desk_role, self.desk_role_color, pulse_phase=pulse)

        elif self.layout_mode == "dual":
            dx, dy, dw, dh = self.dual_desk_box
            draw.rounded_rectangle([dx - 4, dy - 4, dx + dw + 4, dy + dh + 4], radius=12, fill=(30, 41, 59), outline=BORDER_SLATE, width=2)
            desk_src = self._slides_img if self.tab_mode == "presenting_slides" else self._desktop_img
            canvas.paste(desk_src.resize((dw, dh), Image.Resampling.LANCZOS), (dx, dy))
            self._draw_browser_header(canvas, draw, dx, dy, dw, self.desk_role, self.desk_role_color, pulse_phase=pulse)

            mx, my, mw, mh = self.dual_mob_box
            mb_w = max(195, int(len(self.mob_role) * 9.5) + 26)
            draw.rounded_rectangle([mx - 10, my - 60, mx - 10 + mb_w, my - 34], radius=12, fill=self.mob_role_color)
            draw.text((mx + 4, my - 56), self.mob_role, fill=TEXT_WHITE, font=FONT_SMALL)

            draw.rounded_rectangle([mx - 14, my - 22, mx + mw + 14, my + mh + 20], radius=32, fill=(17, 24, 39), outline=(71, 85, 105), width=3)
            draw.rounded_rectangle([mx + mw // 2 - 46, my - 13, mx + mw // 2 + 46, my - 5], radius=4, fill=(30, 41, 59))
            canvas.paste(self._mobile_img.resize((mw, mh), Image.Resampling.LANCZOS), (mx, my))

        if spotlight is not None:
            rect, label, alpha = spotlight
            sx, sy, sw, sh = rect
            pad = 6
            s_draw = ImageDraw.Draw(canvas, "RGBA")
            ring_a = int(170 + 80 * alpha)
            s_draw.rounded_rectangle(
                [sx - pad, sy - pad, sx + sw + pad, sy + sh + pad],
                radius=12,
                outline=(244, 63, 94, ring_a),
                width=4,
            )
            if label:
                lw = int(len(label) * 9.0) + 28
                lx = max(24, min(OUT_W - lw - 24, sx))
                if sy < 305 and (sy + sh + 46) < (OUT_H - 82):
                    ly = sy + sh + 10
                else:
                    ly = max(148, sy - 40)
                s_draw.rounded_rectangle([lx, ly, lx + lw, ly + 30], radius=9, fill=(15, 23, 42, 238), outline=(244, 63, 94, 240), width=2)
                s_draw.text((lx + 14, ly + 5), label, fill=TEXT_WHITE, font=FONT_CALLOUT)

        self._draw_chrome_bars(draw)
        self._draw_cursor(canvas, ripple_r=ripple_r, ripple_alpha=ripple_alpha)
        return canvas

    def _emit_image(self, img: Image.Image, n_frames: int = 1) -> None:
        if n_frames <= 0:
            return
        assert self.proc.stdin is not None
        raw = img.tobytes()
        for _ in range(n_frames):
            self.proc.stdin.write(raw)
            self.frames_written += 1

    def update_state(
        self,
        *,
        desktop: Optional[Image.Image] = None,
        mobile: Optional[Image.Image] = None,
        chapter: Optional[str] = None,
        caption: Optional[str] = None,
        layout: Optional[str] = None,
        desk_role: Optional[str] = None,
        desk_role_color: Optional[tuple[int, int, int]] = None,
        mob_role: Optional[str] = None,
        mob_role_color: Optional[tuple[int, int, int]] = None,
        tab_mode: Optional[str] = None,
        tab_title: Optional[str] = None,
        tab_favicon: Optional[Image.Image] = None,
        tab_alert_callout: Optional[str] = None,
    ) -> None:
        if desktop is not None:
            self._desktop_img = desktop
        if mobile is not None:
            self._mobile_img = mobile
        if chapter is not None:
            self.chapter_label = chapter
        if caption is not None:
            self.caption = caption
        if layout is not None:
            self.layout_mode = layout
        if desk_role is not None:
            self.desk_role = desk_role
        if desk_role_color is not None:
            self.desk_role_color = desk_role_color
        if mob_role is not None:
            self.mob_role = mob_role
        if mob_role_color is not None:
            self.mob_role_color = mob_role_color
        if tab_mode is not None:
            self.tab_mode = tab_mode
        if tab_title is not None:
            self.tab_title = tab_title
        if tab_favicon is not None:
            self.tab_favicon = tab_favicon
        if tab_alert_callout is not None:
            self.tab_alert_callout = tab_alert_callout

    def render_card_frames(self, title: str, subtitle: str, bullets: list[str], seconds: float) -> None:
        prev_layout = self.layout_mode
        self.layout_mode = "title"
        self.cursor_visible = False
        canvas = Image.new("RGB", (OUT_W, OUT_H), BG_DARK)
        draw = ImageDraw.Draw(canvas)
        draw.rounded_rectangle([210, 160, 1710, 915], radius=24, fill=(22, 31, 52), outline=BORDER_SLATE, width=2)
        draw.ellipse([275, 220, 331, 276], fill=ACCENT_INDIGO)
        draw.ellipse([290, 235, 316, 261], fill=ACCENT_EMERALD)
        draw.text((352, 228), "ClassPulse University Engagement Platform", fill=(165, 180, 252), font=FONT_CARD_H)
        draw.text((275, 318), title, fill=TEXT_WHITE, font=FONT_TITLE_XL)
        draw.text((275, 402), subtitle, fill=(203, 213, 225), font=FONT_TITLE_SUB)
        y = 490
        for line in bullets:
            draw.ellipse([282, y + 8, 296, y + 22], fill=ACCENT_EMERALD)
            draw.text((318, y), line, fill=TEXT_WHITE, font=FONT_CARD_B)
            y += 54
        self._draw_chrome_bars(draw)

        n = max(1, int(round(seconds * FPS)))
        fade = min(8, n // 2)
        dark = Image.new("RGB", (OUT_W, OUT_H), BG_DARK)
        for i in range(fade):
            self._emit_image(Image.blend(dark, canvas, (i + 1) / fade), 1)
        self._emit_image(canvas, n - fade)
        self.layout_mode = prev_layout

    def hold(self, seconds: float) -> None:
        n = max(1, int(round(seconds * FPS)))
        self._emit_image(self._compose_frame(), n)

    def move_cursor(self, target: str, bx: float, by: float, glide_s: float = 0.30) -> None:
        tx, ty = self._screen_coords(target, bx, by)
        sx, sy = self.cursor_x, self.cursor_y
        self.cursor_visible = True
        steps = max(4, int(round(glide_s * FPS)))
        for i in range(1, steps + 1):
            t = i / steps
            ease = 1.0 - (1.0 - t) ** 3
            self.cursor_x = sx + (tx - sx) * ease
            self.cursor_y = sy + (ty - sy) * ease
            self._emit_image(self._compose_frame(), 1)

    def move_and_click(self, target: str, bx: float, by: float, glide_s: float = 0.30) -> None:
        self.move_cursor(target, bx, by, glide_s=glide_s)
        for i in range(5):
            frac = (i + 1) / 5.0
            self._emit_image(self._compose_frame(ripple_r=8.0 + 24.0 * frac, ripple_alpha=1.0 - frac), 1)

    def spotlight_rect(self, target: str, rect: tuple[float, float, float, float], label: str, seconds: float = 1.6) -> None:
        bx, by, bw, bh = rect
        self.move_cursor(target, bx + bw * 0.5, by + bh * 0.5, glide_s=0.30)
        srect = self._screen_rect(target, bx, by, bw, bh)
        n = max(4, int(round(seconds * FPS)))
        for i in range(n):
            alpha = 0.5 + 0.5 * math.sin(2.0 * math.pi * (i / 18.0))
            self._emit_image(self._compose_frame(spotlight=(srect, label, alpha)), 1)

    def pad_to_beat_end(self, beat: TimedBeat) -> None:
        target_frame = int(round(beat.end_sec * FPS))
        delta = target_frame - self.frames_written
        if delta > 0:
            self._emit_image(self._compose_frame(), delta)
        elif delta < 0:
            print(f"[TIMING] Beat {beat.id} slightly overran by {-delta} frames ({-delta / FPS:.2f}s)")

    def close(self) -> float:
        assert self.proc.stdin is not None
        self.proc.stdin.close()
        stderr = self.proc.stderr.read() if self.proc.stderr else b""
        rc = self.proc.wait()
        if rc != 0:
            raise RuntimeError(f"ffmpeg video encode failed ({rc}): {stderr.decode('utf-8', 'ignore')}")
        return self.frames_written / FPS


# ---------------------------------------------------------------------------
# Snap & Visual Action Helpers
# ---------------------------------------------------------------------------

def _snap_d(cdp: CDPDriver, comp: NarratedCompositor) -> None:
    title, fav = read_tab_meta(cdp)
    comp.update_state(
        desktop=capture_pil(cdp, (DESKTOP_W, DESKTOP_H)),
        tab_title=title,
        tab_favicon=fav,
    )


def _snap_m(cdp: CDPDriver, comp: NarratedCompositor) -> None:
    comp.update_state(mobile=capture_pil(cdp, (MOBILE_W, MOBILE_H)))


def type_animated(
    cdp: CDPDriver,
    target: str,
    selector: str,
    text: str,
    comp: NarratedCompositor,
    steps: int = 3,
) -> tuple[float, float]:
    """Focus input, move cursor there, and type incrementally so motion shows onscreen."""
    cx, cy = get_el_center(cdp, selector)
    comp.move_and_click(target, cx, cy, glide_s=0.22)
    step_len = max(1, (len(text) + steps - 1) // steps)
    for pos in range(step_len, len(text) + step_len, step_len):
        partial = text[: min(len(text), pos)]
        set_input_val(cdp, selector, partial)
        time.sleep(0.06)
        if target == "desktop":
            _snap_d(cdp, comp)
        else:
            _snap_m(cdp, comp)
        comp.hold(0.14)
    return cx, cy


# ---------------------------------------------------------------------------
# Full 14-Beat End-to-End Walkthrough
# ---------------------------------------------------------------------------

def run_narrated_demo(out_mp4: Path) -> None:
    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe() or shutil.which("ffmpeg")
    if not ffmpeg_exe:
        raise RuntimeError("ffmpeg binary not found")
    ffprobe_exe = _find_ffprobe(ffmpeg_exe)

    work_dir = Path(tempfile.mkdtemp(prefix="cp_narr_v2_work_"))
    audio_dir = work_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    srv = NarratedDemoServer()
    seed = srv.start()
    desktop_cdp = CDPDriver(seed.base_url)
    mobile_cdp = CDPDriver(seed.base_url)

    try:
        timed_beats, master_audio_wav, total_audio_sec = prepare_timed_narration(
            audio_dir, ffmpeg_exe, ffprobe_exe
        )
        beat_by_id = {b.id: b for b in timed_beats}

        # Temp files for roster CSV import, lecture transcript upload, and homework uploads
        roster_csv_path = work_dir / "cs101_roster_extra.csv"
        roster_csv_path.write_text(
            "325114400, Amit Ben-David, amit.bd@university.edu\n",
            encoding="utf-8",
        )

        lecture2_transcript_file = work_dir / "CS101_Lecture2_Recursion_GraphSearch.txt"
        lecture2_transcript_file.write_text(
            "[00:00] Welcome back to CS101 Lecture 2: Recursion and Graph Search.\n"
            "[05:20] Every recursive function needs a clear base case to guarantee termination.\n"
            "[14:45] Breadth-First Search uses a FIFO queue to find shortest unweighted paths.\n"
            "[24:10] Depth-First Search explores branches deeply via recursion or an explicit stack.\n"
            "[31:00] Action item: complete Ex1 Recursive Binary Search and BFS before Friday.\n",
            encoding="utf-8",
        )

        comp_draft_py = work_dir / "noa_practice_draft.py"
        comp_draft_py.write_text(
            "def binary_search_rec(arr: list[int], target: int, lo: int = 0, hi: int | None = None) -> int:\n"
            "    if hi is None:\n"
            "        hi = len(arr) - 1\n"
            "    if lo > hi:\n"
            "        return -1\n"
            "    mid = (lo + hi) // 2\n"
            "    if arr[mid] == target:\n"
            "        return mid\n"
            "    if arr[mid] < target:\n"
            "        return binary_search_rec(arr, target, mid + 1, hi)\n"
            "    return binary_search_rec(arr, target, lo, mid - 1)\n",
            encoding="utf-8",
        )

        final_py = work_dir / "noa_final_submission.py"
        final_py.write_text(
            "from collections import deque\n\n"
            "def binary_search_rec(arr: list[int], target: int, lo: int = 0, hi: int | None = None) -> int:\n"
            "    \"\"\"Recursive binary search with O(log n) bounds.\"\"\"\n"
            "    if hi is None:\n"
            "        hi = len(arr) - 1\n"
            "    if lo > hi:\n"
            "        return -1\n"
            "    mid = (lo + hi) // 2\n"
            "    if arr[mid] == target:\n"
            "        return mid\n"
            "    if arr[mid] < target:\n"
            "        return binary_search_rec(arr, target, mid + 1, hi)\n"
            "    return binary_search_rec(arr, target, lo, mid - 1)\n\n"
            "def bfs_shortest_path(graph: dict[int, list[int]], start: int, goal: int) -> int:\n"
            "    \"\"\"Returns shortest unweighted hop distance from start to goal, or -1.\"\"\"\n"
            "    queue: deque[tuple[int, int]] = deque([(start, 0)])\n"
            "    visited: set[int] = {start}\n"
            "    while queue:\n"
            "        node, dist = queue.popleft()\n"
            "        if node == goal:\n"
            "            return dist\n"
            "        for nxt in graph.get(node, []):\n"
            "            if nxt not in visited:\n"
            "                visited.add(nxt)\n"
            "                queue.append((nxt, dist + 1))\n"
            "    return -1\n",
            encoding="utf-8",
        )

        desktop_cdp.start()
        mobile_cdp.start()
        set_cdp_viewport(desktop_cdp, DESKTOP_W, DESKTOP_H, scale=1, mobile=False)
        set_cdp_viewport(mobile_cdp, MOBILE_W, MOBILE_H, scale=2, mobile=True)

        raw_video_mp4 = work_dir / "video_only.mp4"
        comp = NarratedCompositor(raw_video_mp4, ffmpeg_exe, total_audio_sec)

        # ------------------------------------------------------------------
        # BEAT 01: Intro + Lecturer Sign-In + Clean Overview Hub
        # ------------------------------------------------------------------
        b1 = beat_by_id["01_intro_login"]
        print(f"[Beat 01] {b1.id} -> target {b1.end_sec:.2f}s")
        comp.update_state(
            chapter=b1.chapter,
            caption=b1.caption,
            desk_role="LECTURER · DESKTOP WEB",
            desk_role_color=ACCENT_INDIGO,
        )
        comp.render_card_frames(
            "ClassPulse Walkthrough",
            "Complete Multi-Device Platform: Lecturer Desktop, Projector, Phone Cam & Student Portal",
            [
                "Courses, CSV Rosters, TA RBAC & Course-Number Join Approvals",
                "5s Anti-Proxy Projector QR, Phone Cam SCRFD Headcount & Discrepancy Alerts",
                "Live Polls, Chrome Tab Alert While Presenting, Q&A Pinning & Pop-Out",
                "Structured Lecture Summaries, Remote Student Tree, Practice Rank & Final Grading",
            ],
            seconds=2.2,
        )

        comp.update_state(layout="desktop")
        desktop_cdp.goto(f"{seed.base_url}/teacher/login", settle_s=0.5)
        _snap_d(desktop_cdp, comp)
        comp.hold(0.4)

        type_animated(desktop_cdp, "desktop", "#login-identifier", seed.lecturer_user, comp, steps=2)
        type_animated(desktop_cdp, "desktop", "#login-password", seed.lecturer_pw, comp, steps=2)
        cx, cy = click_el_js(desktop_cdp, "#btn-lecturer-signin")
        comp.move_and_click("desktop", cx, cy)
        desktop_cdp.wait_for("location.pathname === '/teacher' && !!document.getElementById('tab-overview')", timeout=8.0)
        time.sleep(0.45)
        _snap_d(desktop_cdp, comp)
        comp.spotlight_rect(
            "desktop",
            get_el_rect(desktop_cdp, ".cp-hub-grid"),
            "Organized 4x2 Lecturer Overview Hub",
            seconds=2.2,
        )
        comp.pad_to_beat_end(b1)

        # ------------------------------------------------------------------
        # BEAT 02: Exact Course Number (CS305) + CSV Roster & TA Staff
        # ------------------------------------------------------------------
        b2 = beat_by_id["02_course_number_and_staff"]
        print(f"[Beat 02] {b2.id} -> target {b2.end_sec:.2f}s")
        comp.update_state(chapter=b2.chapter, caption=b2.caption)

        cx, cy = get_el_center(desktop_cdp, "button[onclick*='modal-new-course']")
        desktop_cdp.eval_js("openModal('modal-new-course')")
        time.sleep(0.25)
        comp.move_and_click("desktop", cx, cy)
        type_animated(desktop_cdp, "desktop", "#new-course-code", "CS305", comp, steps=2)
        type_animated(desktop_cdp, "desktop", "#new-course-name", "Software Architecture", comp, steps=3)

        cx, cy = click_el_js(desktop_cdp, "button[onclick*='submitNewCourse']")
        comp.move_and_click("desktop", cx, cy)
        time.sleep(0.65)
        desktop_cdp.eval_js("switchTab('tab-course-details')")
        time.sleep(0.35)
        _snap_d(desktop_cdp, comp)
        comp.spotlight_rect(
            "desktop",
            get_el_rect(desktop_cdp, "#course-details-number"),
            "Exact Course Number 'CS305' Saved!",
            seconds=1.8,
        )

        # Switch back to CS101 Lecture 2 -> Roster CSV import + Add TA
        desktop_cdp.goto(f"{seed.base_url}/teacher?course_id={seed.cs101_id}&session_id={seed.cs101_l2_id}", settle_s=0.5)
        desktop_cdp.eval_js("switchTab('tab-course-roster')")
        time.sleep(0.35)
        set_file_input(desktop_cdp, "#roster-file-input", roster_csv_path)
        cx, cy = click_el_js(desktop_cdp, "button[onclick*='importCourseRoster']")
        comp.move_and_click("desktop", cx, cy)
        desktop_cdp.wait_for("document.getElementById('roster-import-msg').innerText.length > 0", timeout=6.0)
        _snap_d(desktop_cdp, comp)
        comp.spotlight_rect(
            "desktop",
            get_el_rect(desktop_cdp, "#roster-import-msg"),
            "CSV / Excel Roster Imported",
            seconds=1.3,
        )

        type_animated(desktop_cdp, "desktop", "#staff-identifier", seed.ta_user, comp, steps=2)
        cx, cy = click_el_js(desktop_cdp, "button[onclick*='addCourseStaff']")
        comp.move_and_click("desktop", cx, cy)
        desktop_cdp.wait_for("document.getElementById('course-staff-list').innerText.includes('Maya')", timeout=6.0)
        _snap_d(desktop_cdp, comp)
        comp.spotlight_rect(
            "desktop",
            get_el_rect(desktop_cdp, "#course-staff-list"),
            "Course-Level TA Staff Added",
            seconds=1.3,
        )
        comp.pad_to_beat_end(b2)

        # ------------------------------------------------------------------
        # BEAT 03: Student Join Request via Course Number -> Lecturer Approves
        # ------------------------------------------------------------------
        b3 = beat_by_id["03_student_join_approval"]
        print(f"[Beat 03] {b3.id} -> target {b3.end_sec:.2f}s")
        comp.update_state(
            layout="dual",
            chapter=b3.chapter,
            caption=b3.caption,
            desk_role="LECTURER · DESKTOP WEB",
            desk_role_color=ACCENT_INDIGO,
            mob_role="STUDENT · MOBILE APP",
            mob_role_color=ACCENT_CORAL,
        )
        desktop_cdp.eval_js("switchTab('tab-overview')")
        time.sleep(0.25)
        mobile_cdp.goto(f"{seed.base_url}/student", settle_s=0.5)
        _snap_d(desktop_cdp, comp)
        _snap_m(mobile_cdp, comp)

        type_animated(mobile_cdp, "mobile", "#login-name", seed.yael_name, comp, steps=2)
        type_animated(mobile_cdp, "mobile", "#login-sid", seed.yael_sid, comp, steps=2)
        cx, cy = click_el_js(mobile_cdp, "#btn-student-signin")
        comp.move_and_click("mobile", cx, cy)
        mobile_cdp.wait_for("!!document.getElementById('join-course-code-input')", timeout=8.0)
        time.sleep(0.35)
        _snap_m(mobile_cdp, comp)

        type_animated(mobile_cdp, "mobile", "#join-course-code-input", "CS101", comp, steps=2)
        cx, cy = click_el_js(mobile_cdp, "#btn-join-course-by-number")
        comp.move_and_click("mobile", cx, cy)
        mobile_cdp.wait_for("document.getElementById('join-course-feedback').innerText.length > 0", timeout=6.0)
        desktop_cdp.eval_js("loadPendingEnrollmentRequests()")
        time.sleep(0.45)
        _snap_m(mobile_cdp, comp)
        _snap_d(desktop_cdp, comp)

        comp.spotlight_rect(
            "desktop",
            get_el_rect(desktop_cdp, "#tab-btn-course-monitor"),
            "Pending Student Request Alert!",
            seconds=1.4,
        )
        cx, cy = click_el_js(desktop_cdp, "#tab-btn-course-monitor")
        comp.move_and_click("desktop", cx, cy)
        desktop_cdp.wait_for("document.getElementById('pending-enrollment-requests-list').innerText.includes('Yael')", timeout=6.0)
        _snap_d(desktop_cdp, comp)
        comp.spotlight_rect(
            "desktop",
            get_el_rect(desktop_cdp, "#pending-enrollment-requests-card"),
            "Yael Mizrahi Requesting CS101",
            seconds=1.3,
        )
        cx, cy = click_el_js(desktop_cdp, "#pending-enrollment-requests-list button[onclick*='approveEnrollmentRequest']")
        comp.move_and_click("desktop", cx, cy)
        time.sleep(0.45)
        _snap_d(desktop_cdp, comp)
        comp.pad_to_beat_end(b3)

        # ------------------------------------------------------------------
        # BEAT 04: Classroom Projector 5s QR + Student Mobile QR Check-In
        # ------------------------------------------------------------------
        b4 = beat_by_id["04_projector_and_qr_checkin"]
        print(f"[Beat 04] {b4.id} -> target {b4.end_sec:.2f}s")
        projector_href = desktop_cdp.eval_js("document.querySelector(\"a[href*='/projector/']\")?.getAttribute('href') || ''")
        assert projector_href, "Projector href not found"
        comp.update_state(
            layout="dual",
            chapter=b4.chapter,
            caption=b4.caption,
            desk_role="CLASSROOM PROJECTOR · 5s QR",
            desk_role_color=ACCENT_PURPLE,
            mob_role="STUDENT · MOBILE APP",
            mob_role_color=ACCENT_CORAL,
        )
        desktop_cdp.goto(f"{seed.base_url}{projector_href}", settle_s=0.5)
        qr_json = desktop_cdp.eval_js(f"fetch('/api/sessions/{seed.cs101_l2_code}/qr').then(r => r.json())")
        checkin_url = qr_json["url"]

        mobile_cdp.cdp_call("Network.clearBrowserCookies")
        mobile_cdp.goto(checkin_url, settle_s=0.5)
        _snap_d(desktop_cdp, comp)
        _snap_m(mobile_cdp, comp)

        comp.spotlight_rect(
            "desktop",
            get_el_rect(desktop_cdp, "#proj-qr"),
            "5-Second Rolling HMAC QR",
            seconds=1.5,
        )
        type_animated(mobile_cdp, "mobile", "#full_name", seed.noa_name, comp, steps=2)
        type_animated(mobile_cdp, "mobile", "#student_id_number", seed.noa_sid, comp, steps=2)
        cx, cy = click_el_js(mobile_cdp, "button[type='submit']")
        comp.move_and_click("mobile", cx, cy)
        mobile_cdp.wait_for("!!document.getElementById('verified-checkin-banner')", timeout=8.0)
        time.sleep(0.55)
        _snap_m(mobile_cdp, comp)
        _snap_d(desktop_cdp, comp)
        comp.spotlight_rect(
            "mobile",
            get_el_rect(mobile_cdp, "#verified-checkin-banner"),
            "Checked Into Exact Lecture!",
            seconds=1.4,
        )

        # Return Desktop to Lecturer Attendance & QR highlighting exports
        comp.update_state(desk_role="LECTURER · DESKTOP WEB", desk_role_color=ACCENT_INDIGO)
        desktop_cdp.goto(f"{seed.base_url}/teacher?course_id={seed.cs101_id}&session_id={seed.cs101_l2_id}", settle_s=0.5)
        desktop_cdp.eval_js("switchTab('tab-attendance')")
        time.sleep(0.45)
        _snap_d(desktop_cdp, comp)
        comp.spotlight_rect(
            "desktop",
            get_el_rect(desktop_cdp, "a[href*='format=xlsx']"),
            "Instant Excel / CSV Exports",
            seconds=1.3,
        )
        comp.pad_to_beat_end(b4)

        # ------------------------------------------------------------------
        # BEAT 05: Phone Camera Pairing QR + SCRFD Head-Counting + ±1 Stepper
        # ------------------------------------------------------------------
        b5 = beat_by_id["05_phone_cam_headcount"]
        print(f"[Beat 05] {b5.id} -> target {b5.end_sec:.2f}s")
        comp.update_state(
            layout="dual",
            chapter=b5.chapter,
            caption=b5.caption,
            desk_role="LECTURER · DESKTOP WEB",
            desk_role_color=ACCENT_INDIGO,
            mob_role="LECTURER · PHONE CAMERA",
            mob_role_color=ACCENT_EMERALD,
        )
        cx, cy = click_el_js(desktop_cdp, "#btn-open-phone-cam-qr")
        comp.move_and_click("desktop", cx, cy)
        desktop_cdp.wait_for("!!document.getElementById('phone-cam-qr-link').getAttribute('href')", timeout=6.0)
        pair_url = desktop_cdp.eval_js("document.getElementById('phone-cam-qr-link').href")
        _snap_d(desktop_cdp, comp)
        comp.hold(0.8)

        # Pair Phone Camera via QR link -> desktop modal auto-closes!
        mobile_cdp.goto(pair_url, settle_s=0.5)
        _snap_m(mobile_cdp, comp)
        desktop_cdp.wait_for("!document.getElementById('modal-phone-headcount-qr').classList.contains('open')", timeout=5.0)
        _snap_d(desktop_cdp, comp)

        classroom_photo = ROOT_DIR / "data" / "samples" / "classroom_ariel.jpg"
        set_file_input(mobile_cdp, "#cam-gallery-input", classroom_photo)
        ok_phone_hc = mobile_cdp.wait_for(
            "Number(document.getElementById('phone-verified-count')?.textContent || '0') > 0",
            timeout=25.0,
        )
        if not ok_phone_hc:
            raise RuntimeError("Phone camera headcount did not return count > 0")
        desktop_cdp.wait_for("Number(document.getElementById('snap-verified-count')?.textContent || '0') > 0", timeout=8.0)
        time.sleep(0.45)
        _snap_m(mobile_cdp, comp)
        _snap_d(desktop_cdp, comp)

        comp.spotlight_rect(
            "mobile",
            get_el_rect(mobile_cdp, "#cam-preview-img"),
            "SCRFD Detected 34 Faces",
            seconds=1.6,
        )

        # Tap +1 and -1 adjustment stepper so count stays 34 while showing live ±1 sync
        cx, cy = click_el_js(mobile_cdp, "#btn-step-plus")
        comp.move_and_click("mobile", cx, cy)
        time.sleep(0.45)
        _snap_m(mobile_cdp, comp)
        _snap_d(desktop_cdp, comp)
        comp.hold(0.7)

        cx, cy = click_el_js(mobile_cdp, "#btn-step-minus")
        comp.move_and_click("mobile", cx, cy)
        time.sleep(0.45)
        _snap_m(mobile_cdp, comp)
        _snap_d(desktop_cdp, comp)
        comp.pad_to_beat_end(b5)

        # ------------------------------------------------------------------
        # BEAT 06: Attendance Discrepancy Alert Banner in Attendance & Roster
        # ------------------------------------------------------------------
        b6 = beat_by_id["06_discrepancy_alert"]
        print(f"[Beat 06] {b6.id} -> target {b6.end_sec:.2f}s")
        comp.update_state(
            layout="desktop",
            chapter=b6.chapter,
            caption=b6.caption,
            desk_role="LECTURER · DESKTOP WEB",
            desk_role_color=ACCENT_INDIGO,
        )
        scroll_into_view(desktop_cdp, "#attendance-discrepancy-banner", block="center")
        _snap_d(desktop_cdp, comp)
        comp.spotlight_rect(
            "desktop",
            get_el_rect(desktop_cdp, "#attendance-discrepancy-banner"),
            "38 QR vs 34 Faces (+4 Discrepancy Alert!)",
            seconds=2.4,
        )

        cx, cy = click_el_js(desktop_cdp, "#tab-btn-course-monitor")
        comp.move_and_click("desktop", cx, cy)
        time.sleep(0.45)
        scroll_into_view(desktop_cdp, "#roster-discrepancy-banner", block="center")
        _snap_d(desktop_cdp, comp)
        comp.spotlight_rect(
            "desktop",
            get_el_rect(desktop_cdp, "#roster-discrepancy-banner"),
            "Approval Warning in Attendance Roster",
            seconds=2.0,
        )
        comp.pad_to_beat_end(b6)

        # ------------------------------------------------------------------
        # BEAT 07: Live Polls (Quick Checks + Poll Bank -> Student Vote -> Reveal)
        # ------------------------------------------------------------------
        b7 = beat_by_id["07_live_polls"]
        print(f"[Beat 07] {b7.id} -> target {b7.end_sec:.2f}s")
        # Return Student Mobile to active lecture screen
        mobile_cdp.goto(checkin_url, settle_s=0.4)
        desktop_cdp.eval_js("switchTab('tab-polls')")
        time.sleep(0.4)
        comp.update_state(
            layout="dual",
            chapter=b7.chapter,
            caption=b7.caption,
            desk_role="LECTURER · DESKTOP WEB",
            desk_role_color=ACCENT_INDIGO,
            mob_role="STUDENT · MOBILE APP",
            mob_role_color=ACCENT_CORAL,
        )
        _snap_d(desktop_cdp, comp)
        _snap_m(mobile_cdp, comp)

        comp.spotlight_rect(
            "desktop",
            get_el_rect(desktop_cdp, "button[onclick*='quickLaunchPoll']"),
            "1-Click Quick Polls or Poll Bank",
            seconds=1.3,
        )
        cx, cy = click_el_js(desktop_cdp, "#poll-bank-list button[onclick*='launchPoll']")
        comp.move_and_click("desktop", cx, cy)
        mobile_cdp.wait_for("document.querySelectorAll('#student-poll-box button').length >= 2", timeout=8.0)
        time.sleep(0.45)
        scroll_into_view(mobile_cdp, "#poll-stage-card", block="center")
        _snap_m(mobile_cdp, comp)
        _snap_d(desktop_cdp, comp)

        cx, cy = click_el_js(mobile_cdp, "#student-poll-box button")
        comp.move_and_click("mobile", cx, cy)
        time.sleep(0.55)
        _snap_m(mobile_cdp, comp)
        _snap_d(desktop_cdp, comp)

        comp.spotlight_rect(
            "desktop",
            get_el_rect(desktop_cdp, "#live-poll-bars"),
            "Real-Time Bar Results Updated!",
            seconds=1.5,
        )
        cx, cy = click_el_js(desktop_cdp, "#btn-close-poll")
        comp.move_and_click("desktop", cx, cy)
        time.sleep(0.45)
        _snap_d(desktop_cdp, comp)
        _snap_m(mobile_cdp, comp)
        comp.pad_to_beat_end(b7)

        # ------------------------------------------------------------------
        # BEAT 08: Live Browser Tab Red Alert While Presenting Slides in Tab 1!
        # ------------------------------------------------------------------
        b8 = beat_by_id["08_browser_tab_alert_presenting"]
        print(f"[Beat 08] {b8.id} -> target {b8.end_sec:.2f}s")
        # Ensure lecturer is NOT inside tab-chat so incoming student messages trigger favicon + tab badge + toast
        desktop_cdp.eval_js("switchTab('tab-overview')")
        time.sleep(0.35)
        scroll_into_view(mobile_cdp, "#lecture-qa-section", block="center")
        _snap_d(desktop_cdp, comp)
        _snap_m(mobile_cdp, comp)

        comp.update_state(
            layout="dual",
            chapter=b8.chapter,
            caption=b8.caption,
            desk_role="LECTURER · PRESENTING SLIDES (CHROME)",
            desk_role_color=ACCENT_PURPLE,
            mob_role="STUDENT · MOBILE APP",
            mob_role_color=ACCENT_CORAL,
            tab_mode="presenting_slides",
            tab_alert_callout="",
        )
        comp.hold(1.6)

        # Student types and submits live question from phone while lecturer presents slides!
        type_animated(
            mobile_cdp,
            "mobile",
            "#student-chat-body",
            "Can you trace the base case on Slide 14?",
            comp,
            steps=3,
        )
        cx, cy = click_el_js(mobile_cdp, "#lecture-qa-section button[onclick*='sendStudentChat']")
        comp.move_and_click("mobile", cx, cy)

        # Wait for real ClassPulseNotify to update #cp-favicon, document.title & #tab-chat-badge!
        desktop_cdp.wait_for("document.title.includes('(1)') || document.getElementById('tab-chat-badge')?.style.display !== 'none'", timeout=8.0)
        time.sleep(0.45)
        _snap_m(mobile_cdp, comp)
        title_alert, fav_alert = read_tab_meta(desktop_cdp)
        comp.update_state(
            tab_title=title_alert,
            tab_favicon=fav_alert,
            tab_alert_callout="Live Red Tab Alert While Presenting Slides!",
        )
        comp.hold(3.8)

        # Click onto ClassPulse tab -> reveal live toast notification + red Q&A sidebar badge!
        comp.update_state(
            tab_mode="normal",
            tab_alert_callout="",
            desk_role="LECTURER · DESKTOP WEB",
            desk_role_color=ACCENT_INDIGO,
        )
        _snap_d(desktop_cdp, comp)
        comp.spotlight_rect(
            "desktop",
            get_el_rect(desktop_cdp, "#tab-chat-badge"),
            "Toast Alert & Red Q&A Badge",
            seconds=1.6,
        )
        comp.pad_to_beat_end(b8)

        # ------------------------------------------------------------------
        # BEAT 09: Q&A Filtering, Pinning, Lecturer Reply, Upvote & Pop-Out
        # ------------------------------------------------------------------
        b9 = beat_by_id["09_qa_pin_reply_popout"]
        print(f"[Beat 09] {b9.id} -> target {b9.end_sec:.2f}s")
        comp.update_state(layout="dual", chapter=b9.chapter, caption=b9.caption)

        cx, cy = click_el_js(desktop_cdp, "button[data-tab-target='tab-chat']")
        comp.move_and_click("desktop", cx, cy)
        time.sleep(0.45)
        _snap_d(desktop_cdp, comp)

        comp.spotlight_rect(
            "desktop",
            get_el_rect(desktop_cdp, ".cp-filter-pill"),
            "Filter Live vs. Offline Threads",
            seconds=1.2,
        )
        cx, cy = click_el_js(desktop_cdp, "#lecturer-chat-feed button[onclick*='pinChat']")
        comp.move_and_click("desktop", cx, cy)
        time.sleep(0.35)
        type_animated(desktop_cdp, "desktop", "#lecturer-chat-body", "Yes — lo > hi terminates in O(log n) steps.", comp, steps=3)
        cx, cy = click_el_js(desktop_cdp, "button[onclick*='sendLecturerChat']")
        comp.move_and_click("desktop", cx, cy)
        time.sleep(0.5)
        _snap_d(desktop_cdp, comp)
        _snap_m(mobile_cdp, comp)

        # Mobile student upvotes reply
        cx, cy = click_el_js(mobile_cdp, "#student-chat-feed button[onclick*='upvoteStudentChat']")
        comp.move_and_click("mobile", cx, cy)
        time.sleep(0.4)
        _snap_m(mobile_cdp, comp)

        # Brief peek at dedicated Q&A Pop-Out window
        popout_href = desktop_cdp.eval_js("document.querySelector(\"a[href*='chat-popout']\")?.getAttribute('href') || ''")
        if popout_href:
            comp.update_state(layout="desktop", desk_role="LECTURER · LIVE Q&A POP-OUT", desk_role_color=ACCENT_PURPLE)
            desktop_cdp.goto(f"{seed.base_url}{popout_href}", settle_s=0.5)
            _snap_d(desktop_cdp, comp)
            comp.spotlight_rect(
                "desktop",
                get_el_rect(desktop_cdp, "a[href*='export']"),
                "Standalone Pop-Out + .txt Timeline Export",
                seconds=1.6,
            )
            comp.update_state(desk_role="LECTURER · DESKTOP WEB", desk_role_color=ACCENT_INDIGO)
            desktop_cdp.goto(f"{seed.base_url}/teacher?course_id={seed.cs101_id}&session_id={seed.cs101_l2_id}", settle_s=0.5)
        comp.pad_to_beat_end(b9)

        # ------------------------------------------------------------------
        # BEAT 10: Lecture Recording Upload + Structured Cards + Draft->Publish
        # ------------------------------------------------------------------
        b10 = beat_by_id["10_lecture_summary_draft_publish"]
        print(f"[Beat 10] {b10.id} -> target {b10.end_sec:.2f}s")
        comp.update_state(layout="desktop", chapter=b10.chapter, caption=b10.caption)

        desktop_cdp.eval_js("switchTab('tab-ai-lectures')")
        time.sleep(0.4)
        set_file_input(desktop_cdp, "#lecture-media-input", lecture2_transcript_file)
        cx, cy = click_el_js(desktop_cdp, "#btn-upload-lecture-summary")
        comp.move_and_click("desktop", cx, cy)
        desktop_cdp.wait_for("document.getElementById('lecture-artifacts-list').innerText.includes('Draft')", timeout=10.0)
        time.sleep(0.45)
        scroll_into_view(desktop_cdp, "#lecture-artifacts-list", block="start")
        _snap_d(desktop_cdp, comp)
        comp.spotlight_rect(
            "desktop",
            get_el_rect(desktop_cdp, "#lecture-artifacts-list .cp-badge--amber"),
            "Private Draft Mode Before Publishing",
            seconds=2.2,
        )

        cx, cy = click_el_js(desktop_cdp, "#lecture-artifacts-list button[data-publish-artifact]")
        comp.move_and_click("desktop", cx, cy)
        desktop_cdp.wait_for("document.getElementById('lecture-artifacts-list').innerText.includes('Published to Students')", timeout=8.0)
        time.sleep(0.45)
        _snap_d(desktop_cdp, comp)
        comp.spotlight_rect(
            "desktop",
            get_el_rect(desktop_cdp, "#lecture-artifacts-list button[data-unpublish-artifact]"),
            "Published! Unpublish / Delete Sync Any Time",
            seconds=2.2,
        )
        comp.pad_to_beat_end(b10)

        # ------------------------------------------------------------------
        # BEAT 11: Remote Student Login (Name + ID Only) + Greeting + Tree & Dots
        # ------------------------------------------------------------------
        b11 = beat_by_id["11_student_home_tree_dots"]
        print(f"[Beat 11] {b11.id} -> target {b11.end_sec:.2f}s")
        comp.update_state(
            layout="desktop",
            chapter=b11.chapter,
            caption=b11.caption,
            desk_role="STUDENT · DESKTOP WEB (HOME)",
            desk_role_color=ACCENT_SKY,
        )
        desktop_cdp.cdp_call("Network.clearBrowserCookies")
        desktop_cdp.goto(f"{seed.base_url}/student", settle_s=0.5)
        desktop_cdp.eval_js("localStorage.clear()")
        desktop_cdp.goto(f"{seed.base_url}/student", settle_s=0.5)
        _snap_d(desktop_cdp, comp)

        type_animated(desktop_cdp, "desktop", "#login-name", seed.noa_name, comp, steps=2)
        type_animated(desktop_cdp, "desktop", "#login-sid", seed.noa_sid, comp, steps=2)
        cx, cy = click_el_js(desktop_cdp, "#btn-student-signin")
        comp.move_and_click("desktop", cx, cy)
        desktop_cdp.wait_for("document.getElementById('courses-list').children.length >= 2", timeout=8.0)
        time.sleep(0.4)

        desktop_cdp.eval_js(
            f"""(() => {{
                if (window.ClassPulseNotify) {{
                    window.ClassPulseNotify.markUnread({{
                        key: 'qa:{seed.cs101_id}:{seed.cs101_l2_code}:demo',
                        kind: 'qa',
                        courseId: {seed.cs101_id},
                        sessionCode: '{seed.cs101_l2_code}',
                        itemId: 'demo-qa'
                    }});
                    window.ClassPulseNotify.markUnread({{
                        key: 'assignment:{seed.cs101_id}:{seed.cs101_assign1_id}',
                        kind: 'assignment',
                        courseId: {seed.cs101_id},
                        itemId: {seed.cs101_assign1_id}
                    }});
                    window.ClassPulseNotify.markUnread({{
                        key: 'summary:{seed.cs101_id}:new',
                        kind: 'summary',
                        courseId: {seed.cs101_id},
                        sessionCode: '{seed.cs101_l2_code}',
                        itemId: 'new-sum'
                    }});
                }}
                if (typeof renderStudentSidebarTree === 'function') renderStudentSidebarTree();
                if (typeof renderStudentNotificationDots === 'function') renderStudentNotificationDots();
                true;
            }})()"""
        )
        time.sleep(0.35)
        _snap_d(desktop_cdp, comp)
        comp.spotlight_rect(
            "desktop",
            get_el_rect(desktop_cdp, "#student-nav-drawer"),
            "Greeting, Indented Tree & Unread Dots",
            seconds=2.6,
        )
        comp.pad_to_beat_end(b11)

        # ------------------------------------------------------------------
        # BEAT 12: Courses Log -> Attendance %, Past Polls, Offline Q, Grouped Summaries
        # ------------------------------------------------------------------
        b12 = beat_by_id["12_student_courses_offline_summaries"]
        print(f"[Beat 12] {b12.id} -> target {b12.end_sec:.2f}s")
        comp.update_state(chapter=b12.chapter, caption=b12.caption)

        cx, cy = click_el_js(desktop_cdp, f"[data-course-card-id='{seed.cs101_id}'], button[onclick*='openCourseHub({seed.cs101_id})']")
        comp.move_and_click("desktop", cx, cy)
        time.sleep(0.35)
        cx, cy = click_el_js(desktop_cdp, "#hub-tile-lectures")
        comp.move_and_click("desktop", cx, cy)
        time.sleep(0.35)
        cx, cy = click_el_js(desktop_cdp, f"button[onclick*='{seed.cs101_l2_code}']")
        comp.move_and_click("desktop", cx, cy)
        desktop_cdp.wait_for("document.getElementById('student-offline-body') !== null", timeout=6.0)
        time.sleep(0.35)

        scroll_into_view(desktop_cdp, "#student-past-polls", block="center")
        _snap_d(desktop_cdp, comp)
        comp.spotlight_rect("desktop", get_el_rect(desktop_cdp, "#student-past-polls"), "Past Lecture Polls", seconds=1.2)

        type_animated(desktop_cdp, "desktop", "#student-offline-body", "Could you share extra graph practice problems?", comp, steps=3)
        cx, cy = click_el_js(desktop_cdp, "#btn-send-offline-q")
        comp.move_and_click("desktop", cx, cy)
        time.sleep(0.45)
        scroll_into_view(desktop_cdp, "#lecture-offline-section", block="center")
        _snap_d(desktop_cdp, comp)
        comp.spotlight_rect("desktop", get_el_rect(desktop_cdp, "#student-offline-feed"), "Offline Question Sent From Home", seconds=1.3)

        cx, cy = click_el_js(desktop_cdp, "#nav-student-summaries")
        comp.move_and_click("desktop", cx, cy)
        time.sleep(0.55)
        _snap_d(desktop_cdp, comp)
        comp.spotlight_rect(
            "desktop",
            get_el_rect(desktop_cdp, "#student-lecture-summaries"),
            "Summaries Grouped by Course & Lecture Order",
            seconds=2.0,
        )
        comp.pad_to_beat_end(b12)

        # ------------------------------------------------------------------
        # BEAT 13: Dual-Mode Assignments -> Comparative Rank vs Official Final Submit
        # ------------------------------------------------------------------
        b13 = beat_by_id["13_dual_assignments_comparative_final"]
        print(f"[Beat 13] {b13.id} -> target {b13.end_sec:.2f}s")
        comp.update_state(chapter=b13.chapter, caption=b13.caption)

        cx, cy = click_el_js(desktop_cdp, "#nav-student-assignments")
        comp.move_and_click("desktop", cx, cy)
        time.sleep(0.45)
        _snap_d(desktop_cdp, comp)
        comp.hold(0.6)

        cx, cy = click_el_js(
            desktop_cdp,
            f"button[onclick*='openAssignmentDetail({seed.cs101_id}, {seed.cs101_assign1_id})']",
        )
        comp.move_and_click("desktop", cx, cy)
        time.sleep(0.4)

        aid = seed.cs101_assign1_id
        set_file_input(desktop_cdp, f"#hw-comp-file-{aid}", comp_draft_py)
        cx, cy = click_el_js(desktop_cdp, f"#hw-comp-btn-{aid}")
        comp.move_and_click("desktop", cx, cy)
        desktop_cdp.wait_for("document.getElementById('screen-assignment-detail').innerText.includes('Place')", timeout=10.0)
        time.sleep(0.45)
        scroll_into_view(desktop_cdp, f"#hw-comparative-card-{aid}", block="center")
        _snap_d(desktop_cdp, comp)
        comp.spotlight_rect(
            "desktop",
            get_el_rect(desktop_cdp, f"#hw-comparative-card-{aid} .cp-grid-2-tight"),
            "Private AI Score & Ordinal Class Rank (1st Place)",
            seconds=2.6,
        )

        set_file_input(desktop_cdp, f"#hw-final-file-{aid}", final_py)
        scroll_into_view(desktop_cdp, f"#hw-final-card-{aid}", block="center")
        cx, cy = click_el_js(desktop_cdp, f"#hw-final-btn-{aid}")
        comp.move_and_click("desktop", cx, cy)
        desktop_cdp.wait_for(
            f"document.getElementById('hw-final-card-{aid}').innerText.includes('Final Score') || "
            f"document.getElementById('hw-final-status-{aid}').innerText.includes('Final')",
            timeout=10.0,
        )
        time.sleep(0.5)
        _snap_d(desktop_cdp, comp)
        comp.spotlight_rect(
            "desktop",
            get_el_rect(desktop_cdp, f"#hw-final-card-{aid}"),
            "Official Final File Submitted to Lecturer",
            seconds=1.6,
        )
        comp.pad_to_beat_end(b13)

        # ------------------------------------------------------------------
        # BEAT 14: Isolated Lecturer Grading, Rubric Review Modal, Security & Outro
        # ------------------------------------------------------------------
        b14 = beat_by_id["14_lecturer_final_security_outro"]
        print(f"[Beat 14] {b14.id} -> target {b14.end_sec:.2f}s")
        comp.update_state(
            layout="desktop",
            chapter=b14.chapter,
            caption=b14.caption,
            desk_role="LECTURER · DESKTOP WEB",
            desk_role_color=ACCENT_INDIGO,
        )
        desktop_cdp.cdp_call("Network.clearBrowserCookies")
        desktop_cdp.goto(f"{seed.base_url}/teacher/login", settle_s=0.45)
        set_input_val(desktop_cdp, "#login-identifier", seed.lecturer_user)
        set_input_val(desktop_cdp, "#login-password", seed.lecturer_pw)
        desktop_cdp.eval_js("handleLecturerSignIn()")
        desktop_cdp.wait_for("location.pathname === '/teacher' && !!document.getElementById('tab-overview')", timeout=8.0)
        desktop_cdp.goto(f"{seed.base_url}/teacher?course_id={seed.cs101_id}&session_id={seed.cs101_l2_id}", settle_s=0.5)
        desktop_cdp.eval_js("switchTab('tab-homework')")
        desktop_cdp.wait_for("document.getElementById('hw-submissions-list').innerText.includes('Noa Levi')", timeout=8.0)
        time.sleep(0.45)
        scroll_into_view(desktop_cdp, "#hw-submissions-list", block="center")
        _snap_d(desktop_cdp, comp)
        comp.spotlight_rect(
            "desktop",
            get_el_rect(desktop_cdp, "#hw-submissions-list"),
            "ONLY Final Submissions & AI Scores (Drafts Hidden)",
            seconds=2.2,
        )

        # Open View Review modal
        cx, cy = click_el_js(desktop_cdp, "#hw-submissions-list button[onclick*='openReviewModal']")
        comp.move_and_click("desktop", cx, cy)
        time.sleep(0.45)
        _snap_d(desktop_cdp, comp)
        comp.hold(2.2)
        desktop_cdp.eval_js("closeModal('modal-hw-review')")
        time.sleep(0.2)

        # Brief peek at Account Security & Audit Trail modal
        desktop_cdp.eval_js("openModal('modal-account-security'); if (typeof loadAuditLogs === 'function') loadAuditLogs();")
        time.sleep(0.45)
        _snap_d(desktop_cdp, comp)
        comp.hold(1.8)

        # Outro Card filling exact remaining audio duration
        rem_sec = max(2.2, (int(round(b14.end_sec * FPS)) - comp.frames_written) / FPS)
        comp.render_card_frames(
            "ClassPulse",
            "Unified Classroom Attendance, AI Summaries, Student Workspace & Grading",
            [
                "Real-Time Projector QR, Phone Cam SCRFD Headcount & Discrepancy Alerts",
                "Live Polls, Chrome Red Tab Alerts While Presenting & Q&A Pop-Out",
                "Privacy-First Draft -> Publish Lecture Summaries & Transcripts",
                "Private Comparative Practice Rank + Official Final Grading for Lecturers",
            ],
            seconds=rem_sec,
        )
        comp.pad_to_beat_end(b14)

        video_dur = comp.close()
        print(f"[Video] Silent track rendered: {video_dur:.2f}s ({comp.frames_written} frames)")

        out_mp4.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                ffmpeg_exe, "-y",
                "-i", str(raw_video_mp4),
                "-i", str(master_audio_wav),
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                "-movflags", "+faststart", "-shortest",
                str(out_mp4),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        final_dur = _ffprobe_duration(ffprobe_exe, out_mp4)
        print(f"[Done] Comprehensive narrated demo exported to {out_mp4} ({final_dur:.2f}s)")

    finally:
        for obj in (desktop_cdp, mobile_cdp):
            try:
                obj.close()
            except Exception:
                pass
        srv.stop()
        shutil.rmtree(work_dir, ignore_errors=True)


def main() -> int:
    out_mp4 = ROOT_DIR / "demo_walkthrough.mp4"
    run_narrated_demo(out_mp4)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
