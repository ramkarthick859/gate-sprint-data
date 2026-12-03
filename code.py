import base64
from datetime import date, datetime
import io
import json
import os
import re

from fpdf import FPDF
import fitz  # PyMuPDF
from google import genai
from google.genai import types
from PIL import Image
import requests
import streamlit as st

st.set_page_config(page_title="25-Day GATE & Fitness Sprint", layout="wide")

REPO_PREFIX = "gate_app_storage"
TRACKER_PATH = f"{REPO_PREFIX}/tracker_data.json"
PAPER_STATE_PATH = f"{REPO_PREFIX}/pyq_paper_state.json"
PYQ_LOG_PATH = f"{REPO_PREFIX}/pyq_solutions_log.json"

PROTEIN_CATALOG = [
    "Chicken Breast",
    "Chicken Thigh (Skinless)",
    "Whole Eggs & Egg Whites",
    "Prawns / Shrimp",
    "Fish (Rohu / Tilapia / Tuna)",
    "Paneer (Low-Fat / Regular)",
    "Tofu (Firm)",
    "Soya Chunks (Granules / Whole)",
    "Greek Yogurt / Hung Curd",
    "Moong Sprouts / Lentils",
    "Chickpeas (Chole) / Rajma",
    "Edamame / Quinoa",
    "Custom (Type your own)",
]

NAV_PAGES = [
    "📅 25-Day Daily Tracker",
    "🤖 PYQ Paper & Gemini Solver",
    "📐 Formula Vault & PDF",
    "🍳 Weight-Loss Cooking Studio",
]

SECTION_PRESETS = {
    "Subject Section Start (Q.11)": 11,
    "Subject 2-Mark Start (Q.36)": 36,
    "Subject MSQ Start (Q.41)": 41,
    "Subject NAT Start (Q.51)": 51,
    "Aptitude Start (Q.1)": 1,
}


def read_secret(key: str, default: str = "") -> str:
    try:
        if key in st.secrets and st.secrets[key]:
            return str(st.secrets[key]).strip()
    except Exception:
        pass
    return os.getenv(key, default).strip()


GEMINI_API_KEY = read_secret("GEMINI_API_KEY")
GITHUB_TOKEN = read_secret("GITHUB_TOKEN")
GITHUB_REPO = read_secret("GITHUB_REPO")
GITHUB_BRANCH = read_secret("GITHUB_BRANCH", "main") or "main"


def gh_headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def gh_get_file(token: str, repo: str, branch: str, path: str):
    url = f"https://api.github.com/repos/{repo}/contents/{path}"
    resp = requests.get(url, headers=gh_headers(token), params={"ref": branch}, timeout=25)
    if resp.status_code == 404:
        return None, None
    resp.raise_for_status()
    data = resp.json()
    return base64.b64decode(data["content"]), data["sha"]


def gh_put_file(token: str, repo: str, branch: str, path: str, content_bytes: bytes, message: str, sha=None):
    url = f"https://api.github.com/repos/{repo}/contents/{path}"
    payload = {
        "message": message,
        "content": base64.b64encode(content_bytes).decode("ascii"),
        "branch": branch,
    }
    if sha:
        payload["sha"] = sha
    resp = requests.put(url, headers=gh_headers(token), json=payload, timeout=30)
    resp.raise_for_status()
    return resp.json()["content"]["sha"]


def gh_list_dir(token: str, repo: str, branch: str, folder_path: str) -> list:
    url = f"https://api.github.com/repos/{repo}/contents/{folder_path}"
    resp = requests.get(url, headers=gh_headers(token), params={"ref": branch}, timeout=25)
    if resp.status_code == 404:
        return []
    resp.raise_for_status()
    items = resp.json()
    return items if isinstance(items, list) else []


def load_gh_json(token: str, repo: str, branch: str, path: str, default):
    raw, sha = gh_get_file(token, repo, branch, path)
    if raw is None:
        return default, None
    return json.loads(raw.decode("utf-8")), sha


def save_gh_json(token: str, repo: str, branch: str, path: str, payload, sha, commit_msg: str):
    raw = json.dumps(payload, indent=4, ensure_ascii=False).encode("utf-8")
    return gh_put_file(token, repo, branch, path, raw, commit_msg, sha=sha)


def get_initial_tracker() -> dict:
    return {
        f"Day {i}": {
            "date": "",
            "gate_pyq": False,
            "gate_revision": False,
            "workout": False,
            "steps_diet": False,
            "pyq_solved_count": 0,
            "notes": "",
        }
        for i in range(1, 26)
    }


def parse_answer_key(raw_text: str) -> dict:
    """
    Parses GATE answer key rows whether extracted on a single line or across
    consecutive lines per entry:
      Q. No. | Session | Question Type | Section | Key/Range | Marks
    Returns {q_num: {"type": q_type, "section": sec, "key": key_val, "marks": marks}}.
    """
    key_map = {}
    if not raw_text:
        return key_map

    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]

    row_pattern = re.compile(
        r"^(?:Q\.?\s*)?(\d{1,3})\s*(?:\||\t|\s{2,})\s*(\d+)\s*(?:\||\t|\s{2,})\s*"
        r"(MCQ|MSQ|NAT)\s*(?:\||\t|\s{2,})\s*([A-Z]{1,4})\s*(?:\||\t|\s{2,})\s*"
        r"(.+?)\s*(?:\||\t|\s{2,})\s*(\d+(?:\.\d+)?)\s*$",
        re.IGNORECASE,
    )
    for ln in lines:
        m = row_pattern.match(ln)
        if m:
            q_num = int(m.group(1))
            key_map[q_num] = {
                "type": m.group(3).upper(),
                "section": m.group(4).upper(),
                "key": re.sub(r"\s+", " ", m.group(5).strip()),
                "marks": m.group(6).strip(),
            }

    q_pat = re.compile(r"^(?:Q\.?\s*)?(\d{1,3})$", re.IGNORECASE)
    sess_pat = re.compile(r"^\d+$")
    type_pat = re.compile(r"^(MCQ|MSQ|NAT)$", re.IGNORECASE)
    sec_pat = re.compile(r"^([A-Z]{1,4})$")
    marks_pat = re.compile(r"^\d+(?:\.\d+)?$")

    i = 0
    while i + 3 < len(lines):
        m_q = q_pat.match(lines[i])
        if m_q:
            q_num = int(m_q.group(1))
            if 1 <= q_num <= 200:
                idx = i + 1
                if idx < len(lines) and sess_pat.match(lines[idx]):
                    idx += 1
                if idx < len(lines) and type_pat.match(lines[idx]):
                    q_type = lines[idx].upper()
                    idx += 1
                    sec = ""
                    if idx < len(lines) and sec_pat.match(lines[idx]):
                        sec = lines[idx].upper()
                        idx += 1
                    key_parts = []
                    while idx < len(lines):
                        if marks_pat.match(lines[idx]) and (
                            idx + 1 >= len(lines) or q_pat.match(lines[idx + 1])
                        ):
                            marks_val = lines[idx]
                            idx += 1
                            key_val = re.sub(r"\s+", " ", " ".join(key_parts)).strip()
                            if key_val and q_num not in key_map:
                                key_map[q_num] = {
                                    "type": q_type,
                                    "section": sec,
                                    "key": key_val,
                                    "marks": marks_val,
                                }
                            i = idx
                            break
                        key_parts.append(lines[idx])
                        idx += 1
                    else:
                        i += 1
                    continue
        i += 1

    if not key_map:
        for m in re.finditer(r"(?im)^\s*(?:Q\.?\s*)?(\d{1,3})\s*[:=\-]\s*(.+?)\s*$", raw_text):
            q_num = int(m.group(1))
            if 1 <= q_num <= 200 and q_num not in key_map:
                key_map[q_num] = {
                    "type": "",
                    "section": "",
                    "key": m.group(2).strip(),
                    "marks": "",
                }

    return key_map


def get_key_display(parsed_key_map: dict, q_num: int) -> str:
    entry = parsed_key_map.get(q_num)
    if not entry:
        return ""
    meta_parts = [
        p
        for p in [
            entry.get("type"),
            entry.get("section"),
            f"{entry['marks']}M" if entry.get("marks") else "",
        ]
        if p
    ]
    suffix = f" ({', '.join(meta_parts)})" if meta_parts else ""
    return f"{entry['key']}{suffix}"


def extract_text_from_key_file(uploaded_key_file) -> str:
    ext = os.path.splitext(uploaded_key_file.name)[1].lower()
    raw_bytes = uploaded_key_file.getvalue()
    if ext == ".pdf":
        doc = fitz.open(stream=raw_bytes, filetype="pdf")
        return "\n".join(page.get_text("text") for page in doc)
    return raw_bytes.decode("utf-8", errors="replace")


def find_page_for_question(pdf_bytes: bytes, q_num: int, fallback_page: int, total_pages: int) -> int:
    try:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        patterns = [
            re.compile(rf"(?im)^\s*(?:Q\.?|Question)?\s*{q_num}\s*[\.\):\-]"),
            re.compile(rf"(?i)\bQ\.?\s*{q_num}\b"),
        ]
        for idx, page in enumerate(doc):
            txt = page.get_text("text") or ""
            if any(p.search(txt) for p in patterns):
                return idx + 1
    except Exception:
        pass
    return max(1, min(int(fallback_page), int(total_pages)))


def save_formula_entry_gh(token: str, repo: str, branch: str, day_num: int, entry_date, subject: str, text: str, uploaded_files=None):
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    formula_folder = f"{REPO_PREFIX}/daily_formulas"
    image_paths = []

    if uploaded_files:
        img_counter = 0
        for file in uploaded_files:
            ext = os.path.splitext(file.name)[1].lower()
            if ext == ".pdf":
                pdf_doc = fitz.open(stream=file.read(), filetype="pdf")
                for page in pdf_doc:
                    pix = page.get_pixmap(dpi=160)
                    gh_img_path = f"{formula_folder}/day{day_num:02d}_{timestamp}_{img_counter}.png"
                    gh_put_file(
                        token,
                        repo,
                        branch,
                        gh_img_path,
                        pix.tobytes("png"),
                        f"Add formula image for Day {day_num}",
                    )
                    image_paths.append(gh_img_path)
                    img_counter += 1
            else:
                img = Image.open(file).convert("RGB")
                buf = io.BytesIO()
                img.save(buf, format="PNG")
                gh_img_path = f"{formula_folder}/day{day_num:02d}_{timestamp}_{img_counter}.png"
                gh_put_file(
                    token,
                    repo,
                    branch,
                    gh_img_path,
                    buf.getvalue(),
                    f"Add formula image for Day {day_num}",
                )
                image_paths.append(gh_img_path)
                img_counter += 1

    entry_meta = {
        "day_num": int(day_num),
        "day_label": f"Day {day_num}",
        "date": str(entry_date),
        "subject": subject.strip() or "General Formula Sheet",
        "text": text.strip(),
        "images": image_paths,
    }
    meta_path = f"{formula_folder}/day{day_num:02d}_{timestamp}.json"
    save_gh_json(
        token,
        repo,
        branch,
        meta_path,
        entry_meta,
        sha=None,
        commit_msg=f"Save formula entry for Day {day_num}",
    )


def build_consolidated_pdf_gh(token: str, repo: str, branch: str, start_day: int, end_day: int):
    formula_folder = f"{REPO_PREFIX}/daily_formulas"
    items = gh_list_dir(token, repo, branch, formula_folder)
    meta_items = [it["path"] for it in items if it.get("name", "").endswith(".json")]

    entries = []
    for m_path in meta_items:
        entry, _ = load_gh_json(token, repo, branch, m_path, None)
        if entry and start_day <= entry.get("day_num", 1) <= end_day:
            entries.append((m_path, entry))

    if not entries:
        return None, []

    entries.sort(key=lambda item: (item[1].get("day_num", 1), item[0]))

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)

    for _, entry in entries:
        pdf.add_page()
        pdf.set_font("Helvetica", "B", 15)
        title_line = f"{entry['day_label']} ({entry.get('date', '')}) - {entry['subject']}"
        clean_title = title_line.encode("latin-1", "replace").decode("latin-1")
        pdf.cell(0, 10, clean_title, ln=True)
        pdf.ln(3)

        if entry.get("text"):
            pdf.set_font("Helvetica", "", 11)
            clean_text = entry["text"].encode("latin-1", "replace").decode("latin-1")
            pdf.multi_cell(0, 7, clean_text)
            pdf.ln(4)

        for gh_img_path in entry.get("images", []):
            img_bytes, _ = gh_get_file(token, repo, branch, gh_img_path)
            if img_bytes:
                pdf.image(io.BytesIO(img_bytes), w=175)
                pdf.ln(4)

    return bytes(pdf.output()), [e[1] for e in entries]


# --- LEFT SIDEBAR: NAVIGATION & MODEL CONFIG ---
with st.sidebar:
    st.title("🧭 Navigation")
    nav_page = st.radio(
        "Go to section:",
        NAV_PAGES,
        key="sidebar_nav_radio",
        label_visibility="collapsed",
    )

    st.divider()
    model_name = st.selectbox(
        "Gemini Model",
        ["gemini-3.5-flash-lite", "gemini-3.5-flash"],
        index=0,
        key="gemini_model_select",
    )

    gemini_ready = bool(GEMINI_API_KEY)
    github_ready = bool(GITHUB_TOKEN and GITHUB_REPO)
    st.caption(f"Gemini Key: {'Configured' if gemini_ready else 'Missing in secrets'}")
    st.caption(f"GitHub Storage: {'Configured' if github_ready else 'Missing in secrets'}")

st.title("🚀 25-Day GATE & Fitness Command Center")

if not github_ready:
    st.error(
        "GitHub storage secrets are not configured. Add `GITHUB_TOKEN` and `GITHUB_REPO` "
        "to `.streamlit/secrets.toml` (local) or Streamlit Cloud Secrets."
    )
    st.stop()

try:
    tracker_data, tracker_sha = load_gh_json(
        GITHUB_TOKEN, GITHUB_REPO, GITHUB_BRANCH, TRACKER_PATH, get_initial_tracker()
    )
    paper_state, paper_state_sha = load_gh_json(
        GITHUB_TOKEN,
        GITHUB_REPO,
        GITHUB_BRANCH,
        PAPER_STATE_PATH,
        {"active_paper": None, "papers": {}},
    )
    pyq_logs, pyq_logs_sha = load_gh_json(
        GITHUB_TOKEN, GITHUB_REPO, GITHUB_BRANCH, PYQ_LOG_PATH, []
    )
except Exception as e:
    st.error(f"Unable to load data from GitHub storage: {e}")
    st.stop()

total_tasks = 25 * 4
completed_tasks = sum(
    sum([v["gate_pyq"], v["gate_revision"], v["workout"], v["steps_diet"]])
    for v in tracker_data.values()
)
st.progress(completed_tasks / total_tasks)
st.caption(
    f"**Overall 25-Day Completion:** {completed_tasks} / {total_tasks} tasks ({completed_tasks / total_tasks * 100:.1f}%)"
)

# ==========================================
# SECTION 1: 25-DAY TRACKER
# ==========================================
if nav_page == "📅 25-Day Daily Tracker":
    st.subheader("Daily Checklist (GATE + Fitness)")
    selected_day = st.selectbox("Select Day:", list(tracker_data.keys()), key="tracker_day_select")
    day_info = tracker_data[selected_day]

    default_dt = (
        datetime.strptime(day_info["date"], "%Y-%m-%d").date()
        if day_info.get("date")
        else date.today()
    )
    log_date = st.date_input("Date for this Day:", value=default_dt, key="tracker_date_input")

    col1, col2 = st.columns(2)
    with col1:
        st.markdown("### 📚 GATE Prep")
        q_done = st.checkbox("Practiced 20–30 PYQs with Gemini", value=day_info["gate_pyq"], key="chk_pyq")
        rev_done = st.checkbox("Uploaded End-of-Day Formula Sheet", value=day_info["gate_revision"], key="chk_rev")
        pyq_count = st.number_input(
            "PYQs Completed Today (Target: 20–30)",
            min_value=0,
            max_value=200,
            value=int(day_info.get("pyq_solved_count", 0)),
            key="num_pyq_count",
        )
    with col2:
        st.markdown("### 💪 Fitness")
        w_done = st.checkbox("Workout / Walk Completed", value=day_info["workout"], key="chk_workout")
        d_done = st.checkbox("Hit Step & Nutrition Target", value=day_info["steps_diet"], key="chk_diet")

    daily_note = st.text_area("Daily Reflection / Weak Concepts:", value=day_info.get("notes", ""), key="txt_daily_note")

    if st.button("💾 Save Day Progress", type="primary", key="btn_save_day"):
        tracker_data[selected_day] = {
            "date": str(log_date),
            "gate_pyq": q_done,
            "gate_revision": rev_done,
            "workout": w_done,
            "steps_diet": d_done,
            "pyq_solved_count": pyq_count,
            "notes": daily_note,
        }
        save_gh_json(
            GITHUB_TOKEN,
            GITHUB_REPO,
            GITHUB_BRANCH,
            TRACKER_PATH,
            tracker_data,
            tracker_sha,
            f"Update tracker for {selected_day}",
        )
        st.success(f"{selected_day} ({log_date}) saved!")
        st.rerun()

    st.divider()
    st.markdown("### 📊 25-Day Progress Table")
    overview_rows = [
        {
            "Day": day,
            "Date": status.get("date", "-"),
            "PYQs": f"{'✅' if status['gate_pyq'] else '⬜'} ({status.get('pyq_solved_count', 0)} Qs)",
            "Formula Sheet": "✅" if status["gate_revision"] else "⬜",
            "Workout": "✅" if status["workout"] else "⬜",
            "Diet/Steps": "✅" if status["steps_diet"] else "⬜",
            "Notes": status.get("notes", ""),
        }
        for day, status in tracker_data.items()
    ]
    st.dataframe(overview_rows, use_container_width=True, hide_index=True)

# ==========================================
# SECTION 2: QUESTION PAPER + GEMINI SOLVER
# ==========================================
elif nav_page == "🤖 PYQ Paper & Gemini Solver":
    st.subheader("Auto-Advancing PYQ Solver (Question Paper + Answer Key)")

    if "last_uploaded_pdf_key" not in st.session_state:
        st.session_state.last_uploaded_pdf_key = None
    if "last_uploaded_key_token" not in st.session_state:
        st.session_state.last_uploaded_key_token = None

    saved_papers = list(paper_state["papers"].keys())
    default_idx = (
        saved_papers.index(paper_state["active_paper"])
        if paper_state.get("active_paper") in saved_papers
        else 0
    )

    up_col1, up_col2 = st.columns(2)

    with up_col1:
        with st.container(border=True):
            st.markdown("### 1️⃣ Upload Question Paper (PDF)")
            new_pdf = st.file_uploader("Choose Question Paper PDF", type=["pdf"], key="upload_gh_pdf")
            if new_pdf is not None:
                upload_token = f"{new_pdf.name}_{new_pdf.size}"
                if upload_token != st.session_state.last_uploaded_pdf_key:
                    try:
                        safe_name = re.sub(r"[^a-zA-Z0-9._-]", "_", new_pdf.name)
                        gh_pdf_path = f"{REPO_PREFIX}/saved_papers/{safe_name}"
                        pdf_bytes = new_pdf.getvalue()

                        _, existing_pdf_sha = gh_get_file(GITHUB_TOKEN, GITHUB_REPO, GITHUB_BRANCH, gh_pdf_path)
                        gh_put_file(
                            GITHUB_TOKEN,
                            GITHUB_REPO,
                            GITHUB_BRANCH,
                            gh_pdf_path,
                            pdf_bytes,
                            f"Upload question paper {safe_name}",
                            sha=existing_pdf_sha,
                        )

                        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
                        if safe_name not in paper_state["papers"]:
                            paper_state["papers"][safe_name] = {
                                "gh_path": gh_pdf_path,
                                "current_page": 1,
                                "last_q_num": 1,
                                "total_pages": len(doc),
                                "answer_key_raw": "",
                            }
                        paper_state["active_paper"] = safe_name
                        save_gh_json(
                            GITHUB_TOKEN,
                            GITHUB_REPO,
                            GITHUB_BRANCH,
                            PAPER_STATE_PATH,
                            paper_state,
                            paper_state_sha,
                            f"Set active paper to {safe_name}",
                        )
                        st.session_state.last_uploaded_pdf_key = upload_token
                        st.session_state[f"pdf_bytes_{safe_name}"] = pdf_bytes
                        st.success(f"Uploaded '{safe_name}' ({len(doc)} pages).")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Failed to upload question paper: {e}")

    with up_col2:
        with st.container(border=True):
            st.markdown("### 2️⃣ Upload Answer Key (.pdf or .txt)")
            if not saved_papers:
                st.info("Upload a question paper on the left first so the answer key attaches to it.")
            else:
                target_paper_for_key = st.selectbox(
                    "Attach Answer Key To Paper:",
                    saved_papers,
                    index=default_idx,
                    key="target_key_paper_select",
                )
                key_file = st.file_uploader(
                    "Choose Answer Key File (.pdf or .txt)",
                    type=["pdf", "txt"],
                    key="upload_answer_key_file",
                )
                if key_file is not None:
                    key_token = f"{target_paper_for_key}_{key_file.name}_{key_file.size}"
                    if key_token != st.session_state.last_uploaded_key_token:
                        try:
                            extracted_key = extract_text_from_key_file(key_file)
                            parsed_preview = parse_answer_key(extracted_key)
                            paper_state["papers"][target_paper_for_key]["answer_key_raw"] = extracted_key
                            save_gh_json(
                                GITHUB_TOKEN,
                                GITHUB_REPO,
                                GITHUB_BRANCH,
                                PAPER_STATE_PATH,
                                paper_state,
                                paper_state_sha,
                                f"Save answer key for {target_paper_for_key}",
                            )
                            st.session_state.last_uploaded_key_token = key_token
                            st.success(
                                f"Saved answer key for '{target_paper_for_key}' ({len(parsed_preview)} questions parsed)."
                            )
                            st.rerun()
                        except Exception as e:
                            st.error(f"Failed to save answer key: {e}")

                existing_key_text = paper_state["papers"][target_paper_for_key].get("answer_key_raw", "")
                with st.expander("View / Edit Parsed Answer Key"):
                    edited_key = st.text_area(
                        "GATE Key Table Text:",
                        value=existing_key_text,
                        height=100,
                        key=f"manual_key_{target_paper_for_key}",
                    )
                    if st.button("💾 Save Key Edits", key=f"save_key_edits_{target_paper_for_key}"):
                        paper_state["papers"][target_paper_for_key]["answer_key_raw"] = edited_key
                        save_gh_json(
                            GITHUB_TOKEN,
                            GITHUB_REPO,
                            GITHUB_BRANCH,
                            PAPER_STATE_PATH,
                            paper_state,
                            paper_state_sha,
                            f"Update answer key for {target_paper_for_key}",
                        )
                        st.success("Answer key updated!")
                        st.rerun()

    saved_papers = list(paper_state["papers"].keys())
    if not saved_papers:
        st.info("Upload your GATE PYQ PDF above once. It will auto-advance and resume where you left off.")
    else:
        top_c1, top_c2, top_c3 = st.columns([2, 1, 1])
        with top_c1:
            curr_idx = (
                saved_papers.index(paper_state["active_paper"])
                if paper_state.get("active_paper") in saved_papers
                else 0
            )
            chosen_paper = st.selectbox(
                "Active Question Paper:",
                saved_papers,
                index=curr_idx,
                key="active_paper_select",
            )
            if chosen_paper != paper_state["active_paper"]:
                paper_state["active_paper"] = chosen_paper
                save_gh_json(
                    GITHUB_TOKEN,
                    GITHUB_REPO,
                    GITHUB_BRANCH,
                    PAPER_STATE_PATH,
                    paper_state,
                    paper_state_sha,
                    f"Switch active paper to {chosen_paper}",
                )
                st.rerun()

        p_meta = paper_state["papers"][chosen_paper]
        p_meta.setdefault("answer_key_raw", "")
        gh_pdf_path = p_meta.get("gh_path", f"{REPO_PREFIX}/saved_papers/{chosen_paper}")
        parsed_key_map = parse_answer_key(p_meta.get("answer_key_raw", ""))

        with top_c2:
            solver_day = st.selectbox("Today's Day:", list(tracker_data.keys()), key="solver_day_select")
        with top_c3:
            target_qs = st.number_input(
                "Daily Target Qs:",
                min_value=1,
                max_value=100,
                value=25,
                key="daily_target_qs_num",
            )

        cache_key = f"pdf_bytes_{chosen_paper}"
        if cache_key not in st.session_state or st.session_state[cache_key] is None:
            pdf_bytes, _ = gh_get_file(GITHUB_TOKEN, GITHUB_REPO, GITHUB_BRANCH, gh_pdf_path)
            st.session_state[cache_key] = pdf_bytes

        pdf_bytes = st.session_state.get(cache_key)
        if not pdf_bytes:
            st.error("Could not load saved PDF from GitHub.")
            st.stop()

        q_num_now = int(p_meta.get("last_q_num", 1))
        curr_page_now = int(p_meta.get("current_page", 1))
        total_pages_now = int(p_meta.get("total_pages", 1))

        # Direct jump bar so you can skip Aptitude and start right in your Subject Section
        with st.container(border=True):
            jmp_c1, jmp_c2, jmp_c3 = st.columns([1.4, 2, 1])
            with jmp_c1:
                if st.button("🎯 Go to Subject Section (Q.11)", type="secondary", key=f"go_subj_{chosen_paper}"):
                    subj_q = 11
                    p_meta["last_q_num"] = subj_q
                    p_meta["current_page"] = find_page_for_question(pdf_bytes, subj_q, curr_page_now, total_pages_now)
                    save_gh_json(
                        GITHUB_TOKEN,
                        GITHUB_REPO,
                        GITHUB_BRANCH,
                        PAPER_STATE_PATH,
                        paper_state,
                        paper_state_sha,
                        f"Jump {chosen_paper} to Subject Section Q.{subj_q}",
                    )
                    st.rerun()
            with jmp_c2:
                preset_choice = st.selectbox(
                    "Or Jump to Section / Start Q:",
                    list(SECTION_PRESETS.keys()),
                    index=0,
                    key=f"sec_preset_{chosen_paper}",
                )
            with jmp_c3:
                st.write("")
                st.write("")
                if st.button("Jump Now", key=f"btn_jump_preset_{chosen_paper}"):
                    target_q = SECTION_PRESETS[preset_choice]
                    p_meta["last_q_num"] = target_q
                    p_meta["current_page"] = find_page_for_question(pdf_bytes, target_q, curr_page_now, total_pages_now)
                    save_gh_json(
                        GITHUB_TOKEN,
                        GITHUB_REPO,
                        GITHUB_BRANCH,
                        PAPER_STATE_PATH,
                        paper_state,
                        paper_state_sha,
                        f"Jump {chosen_paper} to {preset_choice} (Q.{target_q})",
                    )
                    st.rerun()

        q_num_now = int(p_meta.get("last_q_num", 1))
        curr_page_now = int(p_meta.get("current_page", 1))

        today_solved = int(tracker_data[solver_day].get("pyq_solved_count", 0))
        st.progress(min(today_solved / target_qs, 1.0))
        st.caption(
            f"**Current Question:** **Q.{q_num_now}** · **Page:** **{curr_page_now}**/{total_pages_now} · "
            f"Answer Key Parsed: **{len(parsed_key_map)} Qs** · "
            f"**{solver_day} Solved:** {today_solved} / {target_qs}"
        )

        # Step buttons: Previous/Next Page & Previous/Next Question
        step_c1, step_c2, step_c3, step_c4 = st.columns(4)
        step_updated = False
        step_msg = ""

        with step_c1:
            if st.button("⬅️ Previous Page", disabled=(curr_page_now <= 1), key=f"prev_pg_{chosen_paper}"):
                p_meta["current_page"] = curr_page_now - 1
                step_updated = True
                step_msg = f"Move {chosen_paper} to Page {p_meta['current_page']}"
        with step_c2:
            if st.button("➡️ Next Page", disabled=(curr_page_now >= total_pages_now), key=f"next_pg_{chosen_paper}"):
                p_meta["current_page"] = curr_page_now + 1
                step_updated = True
                step_msg = f"Move {chosen_paper} to Page {p_meta['current_page']}"
        with step_c3:
            if st.button("⏮️ Previous Question", disabled=(q_num_now <= 1), key=f"prev_q_{chosen_paper}"):
                prev_q = q_num_now - 1
                p_meta["last_q_num"] = prev_q
                p_meta["current_page"] = find_page_for_question(pdf_bytes, prev_q, curr_page_now, total_pages_now)
                step_updated = True
                step_msg = f"Move {chosen_paper} to Q.{prev_q}"
        with step_c4:
            if st.button("⏭️ Next Question", key=f"next_q_{chosen_paper}"):
                next_q = q_num_now + 1
                p_meta["last_q_num"] = next_q
                p_meta["current_page"] = find_page_for_question(pdf_bytes, next_q, curr_page_now, total_pages_now)
                step_updated = True
                step_msg = f"Move {chosen_paper} to Q.{next_q}"

        if step_updated:
            save_gh_json(
                GITHUB_TOKEN,
                GITHUB_REPO,
                GITHUB_BRANCH,
                PAPER_STATE_PATH,
                paper_state,
                paper_state_sha,
                step_msg,
            )
            st.rerun()

        q_num_now = int(p_meta.get("last_q_num", 1))
        curr_page_now = int(p_meta.get("current_page", 1))

        left_col, right_col = st.columns([1.15, 1])

        with left_col:
            st.markdown(f"#### 📄 Question Paper — Page {curr_page_now} (Q.{q_num_now})")

            with st.expander("🚨 Emergency Override (Manual Page # / Question #)"):
                em1, em2, em3 = st.columns([1, 1, 1])
                with em1:
                    em_page = st.number_input(
                        "Override Page #",
                        min_value=1,
                        max_value=total_pages_now,
                        value=curr_page_now,
                        key=f"em_page_{chosen_paper}",
                    )
                with em2:
                    em_q = st.number_input(
                        "Override Q #",
                        min_value=1,
                        max_value=300,
                        value=q_num_now,
                        key=f"em_q_{chosen_paper}",
                    )
                with em3:
                    st.write("")
                    st.write("")
                    if st.button("Apply Override", key=f"btn_em_{chosen_paper}"):
                        p_meta["current_page"] = int(em_page)
                        p_meta["last_q_num"] = int(em_q)
                        save_gh_json(
                            GITHUB_TOKEN,
                            GITHUB_REPO,
                            GITHUB_BRANCH,
                            PAPER_STATE_PATH,
                            paper_state,
                            paper_state_sha,
                            f"Emergency override {chosen_paper} -> Page {em_page}, Q.{em_q}",
                        )
                        st.rerun()

            doc = fitz.open(stream=pdf_bytes, filetype="pdf")
            page_obj = doc[curr_page_now - 1]
            pix = page_obj.get_pixmap(dpi=160)
            page_img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            st.image(page_img, caption=f"{chosen_paper} — Page {curr_page_now}", use_container_width=True)

        with right_col:
            st.markdown(f"#### ⚡ Gemini Breakdown for Q.{q_num_now}")
            official_entry = parsed_key_map.get(q_num_now)
            official_ans = official_entry["key"] if official_entry else ""
            official_display = get_key_display(parsed_key_map, q_num_now)

            if official_display:
                st.info(f"🔑 Answer Key for **Q.{q_num_now}**: **`{official_display}`**")
            else:
                st.caption(f"No answer key entry found for Q.{q_num_now}.")

            send_entire_page = st.checkbox(
                f"Send Page {curr_page_now} image to Gemini",
                value=True,
                key="chk_send_page_img",
            )
            q_text_input = st.text_area(
                "Optional extra note / pasted question:",
                height=95,
                placeholder=f"Leave blank to auto-solve Q.{q_num_now} and advance to Q.{q_num_now + 1}...",
                key="txt_q_prompt",
            )

            if st.button(f"🚀 Solve Q.{q_num_now} & Auto-Advance to Q.{q_num_now + 1}", type="primary", key="btn_solve_q"):
                if not GEMINI_API_KEY:
                    st.error("GEMINI_API_KEY is missing in secrets.")
                elif not send_entire_page and not q_text_input.strip():
                    st.warning("Check 'Send Page image' or paste question text first.")
                else:
                    key_instruction = (
                        f"\n### 4. Answer Key Verification\nOfficial GATE Key for Q.{q_num_now}: `{official_display}`. "
                        "For MSQ (e.g., `B;C`), verify every selected option; for NAT ranges (e.g., `0.69 to 0.71`), "
                        "check if your numerical result falls within the interval. State clearly whether it MATCHES or DIFFERS."
                        if official_display
                        else "\n### 4. Answer Key Verification\nNo official key answer was provided for this question number."
                    )
                    system_instruction = (
                        "You are an expert GATE exam tutor. Give a clear, accurate breakdown with these sections:\n"
                        "### 1. Logic\nStep-by-step physical/conceptual reasoning and given values.\n"
                        "### 2. Formula\nExact equations needed with variable definitions and units.\n"
                        "### 3. Answer\nFinal option letter(s) or exact numerical answer with units."
                        + key_instruction
                    )
                    prompt_text = (
                        q_text_input.strip()
                        if q_text_input.strip()
                        else f"Solve Question {q_num_now} shown on this question paper page. Provide Logic, Formula, Answer, and Answer Key Verification."
                    )
                    contents = [prompt_text]
                    if send_entire_page:
                        contents.append(page_img)

                    try:
                        with st.spinner(f"Gemini is solving Q.{q_num_now}..."):
                            client = genai.Client(api_key=GEMINI_API_KEY)
                            resp = client.models.generate_content(
                                model=model_name,
                                contents=contents,
                                config=types.GenerateContentConfig(
                                    system_instruction=system_instruction
                                ),
                            )
                            answer_md = resp.text or "No response returned."

                        next_q = q_num_now + 1
                        next_page = find_page_for_question(
                            pdf_bytes,
                            next_q,
                            curr_page_now,
                            total_pages_now,
                        )
                        p_meta["last_q_num"] = next_q
                        p_meta["current_page"] = next_page
                        save_gh_json(
                            GITHUB_TOKEN,
                            GITHUB_REPO,
                            GITHUB_BRANCH,
                            PAPER_STATE_PATH,
                            paper_state,
                            paper_state_sha,
                            f"Auto-advance {chosen_paper} to Q.{next_q} (Page {next_page})",
                        )

                        tracker_data[solver_day]["pyq_solved_count"] = today_solved + 1
                        if tracker_data[solver_day]["pyq_solved_count"] >= target_qs:
                            tracker_data[solver_day]["gate_pyq"] = True
                        save_gh_json(
                            GITHUB_TOKEN,
                            GITHUB_REPO,
                            GITHUB_BRANCH,
                            TRACKER_PATH,
                            tracker_data,
                            tracker_sha,
                            f"Increment PYQ count for {solver_day}",
                        )

                        pyq_logs.insert(
                            0,
                            {
                                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M"),
                                "day": solver_day,
                                "paper": chosen_paper,
                                "page": curr_page_now,
                                "q_num": q_num_now,
                                "official_key": official_display or official_ans or "",
                                "prompt": prompt_text,
                                "solution": answer_md,
                            },
                        )
                        save_gh_json(
                            GITHUB_TOKEN,
                            GITHUB_REPO,
                            GITHUB_BRANCH,
                            PYQ_LOG_PATH,
                            pyq_logs,
                            pyq_logs_sha,
                            f"Log {solver_day} Q.{q_num_now} solution",
                        )
                        st.rerun()
                    except Exception as e:
                        st.error(f"Error: {e}")

            st.divider()
            st.markdown("#### 🧾 Recent Solved Questions")
            for idx, item in enumerate(pyq_logs[:10]):
                key_badge = f" · Key: `{item['official_key']}`" if item.get("official_key") else ""
                with st.expander(
                    f"{item['day']} · Q.{item['q_num']} (Page {item['page']}){key_badge} — {item['paper']}",
                    expanded=(idx == 0),
                ):
                    st.markdown(item["solution"])
                    if st.button("📌 Copy Formula to Vault", key=f"copy_f_{idx}"):
                        day_digits = int(item["day"].split()[-1])
                        save_formula_entry_gh(
                            GITHUB_TOKEN,
                            GITHUB_REPO,
                            GITHUB_BRANCH,
                            day_num=day_digits,
                            entry_date=date.today(),
                            subject=f"PYQ Q.{item['q_num']} ({item['paper']})",
                            text=item["solution"],
                        )
                        st.success("Saved to Formula Vault!")

# ==========================================
# SECTION 3: FORMULA VAULT & CONSOLIDATED PDF
# ==========================================
elif nav_page == "📐 Formula Vault & PDF":
    st.subheader("End-of-Day Formula Sheet Uploader & Multi-Day Consolidated PDF")

    left_f, right_f = st.columns([1, 1.2])

    with left_f:
        st.markdown("### 1️⃣ Upload End-of-Day Formula Sheet")
        f_day_num = st.number_input("Day Number (1 to 25):", min_value=1, max_value=25, value=1, key="f_day_num")
        f_date = st.date_input("Date:", value=date.today(), key="formula_date_input")
        f_subject = st.text_input(
            "Topic / Subject Covered Today:",
            placeholder="e.g., Mass Transfer & Bioreactor Design Formulas",
            key="f_subject",
        )
        f_notes = st.text_area(
            "Typed Key Formulas / Takeaways (Optional):",
            height=110,
            placeholder="Write any extra formulas or rules you learned today...",
            key="f_notes",
        )
        f_files = st.file_uploader(
            "Upload Formula Sheet Photos or PDF (PNG, JPG, PDF):",
            type=["png", "jpg", "jpeg", "pdf"],
            accept_multiple_files=True,
            key="end_of_day_formulas",
        )

        if st.button("💾 Save End-of-Day Formula Sheet", type="primary", key="btn_save_formula"):
            if not f_notes.strip() and not f_files:
                st.warning("Upload at least one image/PDF or type some notes before saving.")
            else:
                try:
                    with st.spinner("Saving formula sheet..."):
                        save_formula_entry_gh(
                            GITHUB_TOKEN,
                            GITHUB_REPO,
                            GITHUB_BRANCH,
                            day_num=f_day_num,
                            entry_date=f_date,
                            subject=f_subject,
                            text=f_notes,
                            uploaded_files=f_files,
                        )
                        day_key = f"Day {f_day_num}"
                        if day_key in tracker_data:
                            tracker_data[day_key]["gate_revision"] = True
                            save_gh_json(
                                GITHUB_TOKEN,
                                GITHUB_REPO,
                                GITHUB_BRANCH,
                                TRACKER_PATH,
                                tracker_data,
                                tracker_sha,
                                f"Mark formula sheet done for {day_key}",
                            )
                    st.success(f"Saved Formula Sheet for Day {f_day_num} ({f_date})!")
                    st.rerun()
                except Exception as e:
                    st.error(f"Upload error: {e}")

    with right_f:
        st.markdown("### 2️⃣ View & Download Consolidated Notes (Day X to Day Y)")
        r1, r2 = st.columns(2)
        with r1:
            start_day = st.number_input("From Day:", min_value=1, max_value=25, value=1, key="start_day_num")
        with r2:
            end_day = st.number_input("To Day:", min_value=1, max_value=25, value=25, key="end_day_num")

        if start_day > end_day:
            st.error("'From Day' cannot be greater than 'To Day'.")
        else:
            try:
                pdf_bytes, matched_entries = build_consolidated_pdf_gh(
                    GITHUB_TOKEN, GITHUB_REPO, GITHUB_BRANCH, start_day, end_day
                )
                if pdf_bytes:
                    st.success(
                        f"Found **{len(matched_entries)}** saved formula sheet(s) from **Day {start_day}** to **Day {end_day}**."
                    )
                    st.download_button(
                        label=f"⬇️ Download Consolidated PDF (Day {start_day}–Day {end_day})",
                        data=pdf_bytes,
                        file_name=f"GATE_Formulas_Day{start_day}_to_Day{end_day}.pdf",
                        mime="application/pdf",
                        type="primary",
                    )

                    st.markdown("#### 📖 Consolidated Notes Preview:")
                    preview_doc = fitz.open(stream=pdf_bytes, filetype="pdf")
                    for p_idx, page in enumerate(preview_doc):
                        pix = page.get_pixmap(dpi=140)
                        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                        st.image(img, caption=f"Page {p_idx + 1} of {len(preview_doc)}", use_container_width=True)
                else:
                    st.info(f"No formula sheets saved between Day {start_day} and Day {end_day} yet.")
            except Exception as e:
                st.error(f"Error building consolidated PDF: {e}")

# ==========================================
# SECTION 4: WEIGHT-LOSS COOKING STUDIO
# ==========================================
elif nav_page == "🍳 Weight-Loss Cooking Studio":
    st.subheader("🍳 High-Protein Weight-Loss Meal Generator (Scaled to Your Grams)")

    if "cook_dishes" not in st.session_state:
        st.session_state.cook_dishes = []
    if "cook_ingredient" not in st.session_state:
        st.session_state.cook_ingredient = ""
    if "cook_grams" not in st.session_state:
        st.session_state.cook_grams = 250
    if "cook_recipe_md" not in st.session_state:
        st.session_state.cook_recipe_md = ""
    if "selected_dish_name" not in st.session_state:
        st.session_state.selected_dish_name = ""

    with st.container(border=True):
        c1, c2 = st.columns([2, 1])
        with c1:
            selected_protein_preset = st.selectbox(
                "Pick a High-Protein Source:",
                PROTEIN_CATALOG,
                index=0,
                key="cook_protein_preset",
            )
        with c2:
            raw_grams = st.number_input(
                "Quantity You Have (grams):",
                min_value=20,
                max_value=5000,
                value=250,
                step=10,
                key="cook_raw_grams",
            )

        custom_source = ""
        if selected_protein_preset == "Custom (Type your own)":
            custom_source = st.text_input(
                "Enter Custom Protein / Food Source:",
                placeholder="e.g., Chicken breast, Prawns, Eggs, Paneer, Soya chunks",
                key="cook_custom_source",
            )

        c3, c4 = st.columns([2, 1])
        with c3:
            style_pref = st.text_input(
                "Cuisine / Cooking Style Preference (Optional):",
                placeholder="e.g., South Indian pepper roast, Pan-seared, Air fryer, High-protein bowl",
                key="cook_style_pref",
            )
        with c4:
            num_options = st.selectbox("Number of High-Protein Options:", [6, 8, 10], index=1, key="cook_num_options")

        effective_source = (
            custom_source.strip()
            if selected_protein_preset == "Custom (Type your own)"
            else selected_protein_preset
        )

        if st.button("🥗 Generate High-Protein Weight-Loss Options", type="primary", key="btn_gen_dishes"):
            if not GEMINI_API_KEY:
                st.error("GEMINI_API_KEY is missing in secrets.")
            elif not effective_source:
                st.warning("Select or type a high-protein food source first (e.g., Chicken Breast).")
            else:
                dish_prompt = (
                    f"Suggest {num_options} distinct, genuinely high-protein, calorie-controlled weight-loss dishes "
                    f"built around {raw_grams}g of {effective_source}. "
                    f"{f'Cooking/cuisine preference: {style_pref.strip()}. ' if style_pref.strip() else ''}"
                    "Prioritize high protein-to-calorie ratio and lean/low-oil preparation methods (e.g., dry spice roast, "
                    "tawa/pan-seared, air-fried, high-protein stir-fry with veggies, protein soup/broth, grilled skewers, "
                    "high-protein salad/grain bowl, or lean curry). Include protein boosters where helpful (such as egg whites, "
                    "Greek yogurt/curd marinade, lentils/sprouts, or tofu/paneer) so every option delivers strong protein.\n"
                    "Return ONLY a valid JSON array of objects, where each object has exact keys: "
                    '"name" (dish title), "style" (cooking method/flavor profile), '
                    '"calories" (estimated total kcal, e.g., "340 kcal"), '
                    '"protein" (estimated total protein in grams, e.g., "58g protein"), '
                    'and "summary" (1-sentence description).'
                )
                try:
                    with st.spinner(f"Generating {num_options} high-protein dishes for {raw_grams}g {effective_source}..."):
                        client = genai.Client(api_key=GEMINI_API_KEY)
                        resp = client.models.generate_content(
                            model=model_name,
                            contents=dish_prompt,
                            config=types.GenerateContentConfig(
                                response_mime_type="application/json"
                            ),
                        )
                        dishes_list = json.loads(resp.text)
                        st.session_state.cook_dishes = dishes_list
                        st.session_state.cook_ingredient = effective_source
                        st.session_state.cook_grams = int(raw_grams)
                        st.session_state.cook_recipe_md = ""
                except Exception as e:
                    st.error(f"Could not generate dish options: {e}")

    if st.session_state.cook_dishes:
        st.markdown(
            f"### 🍽️ High-Protein Weight-Loss Options for **{st.session_state.cook_grams}g {st.session_state.cook_ingredient}**"
        )

        cols = st.columns(2)
        for idx, dish in enumerate(st.session_state.cook_dishes):
            with cols[idx % 2]:
                with st.container(border=True):
                    st.markdown(f"**{idx + 1}. {dish.get('name', 'Dish')}**")
                    st.caption(
                        f"Style: {dish.get('style', '-')} · 💪 {dish.get('protein', '-')} · 🔥 {dish.get('calories', '-')}"
                    )
                    st.write(dish.get("summary", ""))

        st.divider()
        dish_names = [d.get("name", f"Dish {i+1}") for i, d in enumerate(st.session_state.cook_dishes)]
        chosen_dish = st.selectbox("Choose the Dish You Want to Cook:", dish_names, key="cook_chosen_dish")

        if st.button("👨‍🍳 Show Exact Ingredients & Step-by-Step Procedure", type="primary", key="btn_gen_recipe"):
            if not GEMINI_API_KEY:
                st.error("GEMINI_API_KEY is missing in secrets.")
            else:
                recipe_prompt = (
                    f"Give a complete, practical high-protein weight-loss recipe for '{chosen_dish}' scaled specifically to "
                    f"**{st.session_state.cook_grams}g of {st.session_state.cook_ingredient}**.\n\n"
                    "Structure your response into these exact sections:\n"
                    "### 1. Exact Ingredients & Quantities\n"
                    f"- Start with **{st.session_state.cook_grams}g {st.session_state.cook_ingredient}** and list every spice, aromatic, vegetable, protein booster, and oil/liquid with exact gram, teaspoon, tablespoon, or ml measurements scaled for {st.session_state.cook_grams}g (keep oil minimal for fat loss).\n"
                    "### 2. Step-by-Step Cooking Procedure\n"
                    "- Clear numbered steps from prep/marination to exact pan heat levels, cooking times, and doneness cues.\n"
                    "### 3. Macro & Calorie Breakdown\n"
                    "- Total protein (g), calories (kcal), carbs (g), and fats (g) for the entire batch, plus portioning tip."
                )
                try:
                    with st.spinner(f"Scaling recipe for {st.session_state.cook_grams}g {st.session_state.cook_ingredient}..."):
                        client = genai.Client(api_key=GEMINI_API_KEY)
                        resp = client.models.generate_content(
                            model=model_name,
                            contents=recipe_prompt,
                        )
                        st.session_state.selected_dish_name = chosen_dish
                        st.session_state.cook_recipe_md = resp.text or "No recipe generated."
                except Exception as e:
                    st.error(f"Error generating recipe: {e}")

    if st.session_state.cook_recipe_md:
        with st.container(border=True):
            st.markdown(
                f"## 📖 {st.session_state.selected_dish_name} ({st.session_state.cook_grams}g {st.session_state.cook_ingredient})"
            )
            st.markdown(st.session_state.cook_recipe_md)import base64
from datetime import date, datetime
import io
import json
import os
import re

from fpdf import FPDF
import fitz  # PyMuPDF
from google import genai
from google.genai import types
from PIL import Image
import requests
import streamlit as st

st.set_page_config(page_title="25-Day GATE & Fitness Sprint", layout="wide")

REPO_PREFIX = "gate_app_storage"
TRACKER_PATH = f"{REPO_PREFIX}/tracker_data.json"
PAPER_STATE_PATH = f"{REPO_PREFIX}/pyq_paper_state.json"
PYQ_LOG_PATH = f"{REPO_PREFIX}/pyq_solutions_log.json"

PROTEIN_CATALOG = [
    "Chicken Breast",
    "Chicken Thigh (Skinless)",
    "Whole Eggs & Egg Whites",
    "Prawns / Shrimp",
    "Fish (Rohu / Tilapia / Tuna)",
    "Paneer (Low-Fat / Regular)",
    "Tofu (Firm)",
    "Soya Chunks (Granules / Whole)",
    "Greek Yogurt / Hung Curd",
    "Moong Sprouts / Lentils",
    "Chickpeas (Chole) / Rajma",
    "Edamame / Quinoa",
    "Custom (Type your own)",
]

NAV_PAGES = [
    "📅 25-Day Daily Tracker",
    "🤖 PYQ Paper & Gemini Solver",
    "📐 Formula Vault & PDF",
    "🍳 Weight-Loss Cooking Studio",
]


def read_secret(key: str, default: str = "") -> str:
    try:
        if key in st.secrets and st.secrets[key]:
            return str(st.secrets[key]).strip()
    except Exception:
        pass
    return os.getenv(key, default).strip()


GEMINI_API_KEY = read_secret("GEMINI_API_KEY")
GITHUB_TOKEN = read_secret("GITHUB_TOKEN")
GITHUB_REPO = read_secret("GITHUB_REPO")
GITHUB_BRANCH = read_secret("GITHUB_BRANCH", "main") or "main"


def gh_headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def gh_get_file(token: str, repo: str, branch: str, path: str):
    url = f"https://api.github.com/repos/{repo}/contents/{path}"
    resp = requests.get(url, headers=gh_headers(token), params={"ref": branch}, timeout=25)
    if resp.status_code == 404:
        return None, None
    resp.raise_for_status()
    data = resp.json()
    return base64.b64decode(data["content"]), data["sha"]


def gh_put_file(token: str, repo: str, branch: str, path: str, content_bytes: bytes, message: str, sha=None):
    url = f"https://api.github.com/repos/{repo}/contents/{path}"
    payload = {
        "message": message,
        "content": base64.b64encode(content_bytes).decode("ascii"),
        "branch": branch,
    }
    if sha:
        payload["sha"] = sha
    resp = requests.put(url, headers=gh_headers(token), json=payload, timeout=30)
    resp.raise_for_status()
    return resp.json()["content"]["sha"]


def gh_list_dir(token: str, repo: str, branch: str, folder_path: str) -> list:
    url = f"https://api.github.com/repos/{repo}/contents/{folder_path}"
    resp = requests.get(url, headers=gh_headers(token), params={"ref": branch}, timeout=25)
    if resp.status_code == 404:
        return []
    resp.raise_for_status()
    items = resp.json()
    return items if isinstance(items, list) else []


def load_gh_json(token: str, repo: str, branch: str, path: str, default):
    raw, sha = gh_get_file(token, repo, branch, path)
    if raw is None:
        return default, None
    return json.loads(raw.decode("utf-8")), sha


def save_gh_json(token: str, repo: str, branch: str, path: str, payload, sha, commit_msg: str):
    raw = json.dumps(payload, indent=4, ensure_ascii=False).encode("utf-8")
    return gh_put_file(token, repo, branch, path, raw, commit_msg, sha=sha)


def get_initial_tracker() -> dict:
    return {
        f"Day {i}": {
            "date": "",
            "gate_pyq": False,
            "gate_revision": False,
            "workout": False,
            "steps_diet": False,
            "pyq_solved_count": 0,
            "notes": "",
        }
        for i in range(1, 26)
    }


def parse_answer_key(raw_text: str) -> dict:
    """
    Parses GATE answer key rows whether extracted on a single line or across
    consecutive lines per entry:
      Q. No. | Session | Question Type | Section | Key/Range | Marks
    Returns {q_num: {"type": q_type, "section": sec, "key": key_val, "marks": marks}}.
    """
    key_map = {}
    if not raw_text:
        return key_map

    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]

    # 1. Single-line rows (e.g., "3 | 2 | MCQ | GA | A | 1" or "3  2  MCQ  GA  A  1")
    row_pattern = re.compile(
        r"^(?:Q\.?\s*)?(\d{1,3})\s*(?:\||\t|\s{2,})\s*(\d+)\s*(?:\||\t|\s{2,})\s*"
        r"(MCQ|MSQ|NAT)\s*(?:\||\t|\s{2,})\s*([A-Z]{1,4})\s*(?:\||\t|\s{2,})\s*"
        r"(.+?)\s*(?:\||\t|\s{2,})\s*(\d+(?:\.\d+)?)\s*$",
        re.IGNORECASE,
    )
    for ln in lines:
        m = row_pattern.match(ln)
        if m:
            q_num = int(m.group(1))
            key_map[q_num] = {
                "type": m.group(3).upper(),
                "section": m.group(4).upper(),
                "key": re.sub(r"\s+", " ", m.group(5).strip()),
                "marks": m.group(6).strip(),
            }

    # 2. Multi-line block rows (each column extracted as its own line)
    q_pat = re.compile(r"^(?:Q\.?\s*)?(\d{1,3})$", re.IGNORECASE)
    sess_pat = re.compile(r"^\d+$")
    type_pat = re.compile(r"^(MCQ|MSQ|NAT)$", re.IGNORECASE)
    sec_pat = re.compile(r"^([A-Z]{1,4})$")
    marks_pat = re.compile(r"^\d+(?:\.\d+)?$")

    i = 0
    while i + 3 < len(lines):
        m_q = q_pat.match(lines[i])
        if m_q:
            q_num = int(m_q.group(1))
            if 1 <= q_num <= 200:
                idx = i + 1
                if idx < len(lines) and sess_pat.match(lines[idx]):
                    idx += 1
                if idx < len(lines) and type_pat.match(lines[idx]):
                    q_type = lines[idx].upper()
                    idx += 1
                    sec = ""
                    if idx < len(lines) and sec_pat.match(lines[idx]):
                        sec = lines[idx].upper()
                        idx += 1
                    key_parts = []
                    while idx < len(lines):
                        if marks_pat.match(lines[idx]) and (
                            idx + 1 >= len(lines) or q_pat.match(lines[idx + 1])
                        ):
                            marks_val = lines[idx]
                            idx += 1
                            key_val = re.sub(r"\s+", " ", " ".join(key_parts)).strip()
                            if key_val and q_num not in key_map:
                                key_map[q_num] = {
                                    "type": q_type,
                                    "section": sec,
                                    "key": key_val,
                                    "marks": marks_val,
                                }
                            i = idx
                            break
                        key_parts.append(lines[idx])
                        idx += 1
                    else:
                        i += 1
                    continue
        i += 1

    # 3. Fallback for "3: A" or "3 - 0.69 to 0.71"
    if not key_map:
        for m in re.finditer(r"(?im)^\s*(?:Q\.?\s*)?(\d{1,3})\s*[:=\-]\s*(.+?)\s*$", raw_text):
            q_num = int(m.group(1))
            if 1 <= q_num <= 200 and q_num not in key_map:
                key_map[q_num] = {
                    "type": "",
                    "section": "",
                    "key": m.group(2).strip(),
                    "marks": "",
                }

    return key_map


def get_key_display(parsed_key_map: dict, q_num: int) -> str:
    entry = parsed_key_map.get(q_num)
    if not entry:
        return ""
    meta_parts = [
        p
        for p in [
            entry.get("type"),
            entry.get("section"),
            f"{entry['marks']}M" if entry.get("marks") else "",
        ]
        if p
    ]
    suffix = f" ({', '.join(meta_parts)})" if meta_parts else ""
    return f"{entry['key']}{suffix}"


def extract_text_from_key_file(uploaded_key_file) -> str:
    ext = os.path.splitext(uploaded_key_file.name)[1].lower()
    raw_bytes = uploaded_key_file.getvalue()
    if ext == ".pdf":
        doc = fitz.open(stream=raw_bytes, filetype="pdf")
        return "\n".join(page.get_text("text") for page in doc)
    return raw_bytes.decode("utf-8", errors="replace")


def find_page_for_question(pdf_bytes: bytes, q_num: int, fallback_page: int, total_pages: int) -> int:
    try:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        patterns = [
            re.compile(rf"(?im)^\s*(?:Q\.?|Question)?\s*{q_num}\s*[\.\):\-]"),
            re.compile(rf"(?i)\bQ\.?\s*{q_num}\b"),
        ]
        for idx, page in enumerate(doc):
            txt = page.get_text("text") or ""
            if any(p.search(txt) for p in patterns):
                return idx + 1
    except Exception:
        pass
    return max(1, min(int(fallback_page), int(total_pages)))


def save_formula_entry_gh(token: str, repo: str, branch: str, day_num: int, entry_date, subject: str, text: str, uploaded_files=None):
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    formula_folder = f"{REPO_PREFIX}/daily_formulas"
    image_paths = []

    if uploaded_files:
        img_counter = 0
        for file in uploaded_files:
            ext = os.path.splitext(file.name)[1].lower()
            if ext == ".pdf":
                pdf_doc = fitz.open(stream=file.read(), filetype="pdf")
                for page in pdf_doc:
                    pix = page.get_pixmap(dpi=160)
                    gh_img_path = f"{formula_folder}/day{day_num:02d}_{timestamp}_{img_counter}.png"
                    gh_put_file(
                        token,
                        repo,
                        branch,
                        gh_img_path,
                        pix.tobytes("png"),
                        f"Add formula image for Day {day_num}",
                    )
                    image_paths.append(gh_img_path)
                    img_counter += 1
            else:
                img = Image.open(file).convert("RGB")
                buf = io.BytesIO()
                img.save(buf, format="PNG")
                gh_img_path = f"{formula_folder}/day{day_num:02d}_{timestamp}_{img_counter}.png"
                gh_put_file(
                    token,
                    repo,
                    branch,
                    gh_img_path,
                    buf.getvalue(),
                    f"Add formula image for Day {day_num}",
                )
                image_paths.append(gh_img_path)
                img_counter += 1

    entry_meta = {
        "day_num": int(day_num),
        "day_label": f"Day {day_num}",
        "date": str(entry_date),
        "subject": subject.strip() or "General Formula Sheet",
        "text": text.strip(),
        "images": image_paths,
    }
    meta_path = f"{formula_folder}/day{day_num:02d}_{timestamp}.json"
    save_gh_json(
        token,
        repo,
        branch,
        meta_path,
        entry_meta,
        sha=None,
        commit_msg=f"Save formula entry for Day {day_num}",
    )


def build_consolidated_pdf_gh(token: str, repo: str, branch: str, start_day: int, end_day: int):
    formula_folder = f"{REPO_PREFIX}/daily_formulas"
    items = gh_list_dir(token, repo, branch, formula_folder)
    meta_items = [it["path"] for it in items if it.get("name", "").endswith(".json")]

    entries = []
    for m_path in meta_items:
        entry, _ = load_gh_json(token, repo, branch, m_path, None)
        if entry and start_day <= entry.get("day_num", 1) <= end_day:
            entries.append((m_path, entry))

    if not entries:
        return None, []

    entries.sort(key=lambda item: (item[1].get("day_num", 1), item[0]))

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)

    for _, entry in entries:
        pdf.add_page()
        pdf.set_font("Helvetica", "B", 15)
        title_line = f"{entry['day_label']} ({entry.get('date', '')}) - {entry['subject']}"
        clean_title = title_line.encode("latin-1", "replace").decode("latin-1")
        pdf.cell(0, 10, clean_title, ln=True)
        pdf.ln(3)

        if entry.get("text"):
            pdf.set_font("Helvetica", "", 11)
            clean_text = entry["text"].encode("latin-1", "replace").decode("latin-1")
            pdf.multi_cell(0, 7, clean_text)
            pdf.ln(4)

        for gh_img_path in entry.get("images", []):
            img_bytes, _ = gh_get_file(token, repo, branch, gh_img_path)
            if img_bytes:
                pdf.image(io.BytesIO(img_bytes), w=175)
                pdf.ln(4)

    return bytes(pdf.output()), [e[1] for e in entries]


# --- LEFT SIDEBAR: NAVIGATION & MODEL CONFIG ---
with st.sidebar:
    st.title("🧭 Navigation")
    nav_page = st.radio(
        "Go to section:",
        NAV_PAGES,
        key="sidebar_nav_radio",
        label_visibility="collapsed",
    )

    st.divider()
    model_name = st.selectbox(
        "Gemini Model",
        ["gemini-3.5-flash-lite", "gemini-3.5-flash"],
        index=0,
        key="gemini_model_select",
    )

    gemini_ready = bool(GEMINI_API_KEY)
    github_ready = bool(GITHUB_TOKEN and GITHUB_REPO)
    st.caption(f"Gemini Key: {'Configured' if gemini_ready else 'Missing in secrets'}")
    st.caption(f"GitHub Storage: {'Configured' if github_ready else 'Missing in secrets'}")

st.title("🚀 25-Day GATE & Fitness Command Center")

if not github_ready:
    st.error(
        "GitHub storage secrets are not configured. Add `GITHUB_TOKEN` and `GITHUB_REPO` "
        "to `.streamlit/secrets.toml` (local) or Streamlit Cloud Secrets."
    )
    st.stop()

try:
    tracker_data, tracker_sha = load_gh_json(
        GITHUB_TOKEN, GITHUB_REPO, GITHUB_BRANCH, TRACKER_PATH, get_initial_tracker()
    )
    paper_state, paper_state_sha = load_gh_json(
        GITHUB_TOKEN,
        GITHUB_REPO,
        GITHUB_BRANCH,
        PAPER_STATE_PATH,
        {"active_paper": None, "papers": {}},
    )
    pyq_logs, pyq_logs_sha = load_gh_json(
        GITHUB_TOKEN, GITHUB_REPO, GITHUB_BRANCH, PYQ_LOG_PATH, []
    )
except Exception as e:
    st.error(f"Unable to load data from GitHub storage: {e}")
    st.stop()

total_tasks = 25 * 4
completed_tasks = sum(
    sum([v["gate_pyq"], v["gate_revision"], v["workout"], v["steps_diet"]])
    for v in tracker_data.values()
)
st.progress(completed_tasks / total_tasks)
st.caption(
    f"**Overall 25-Day Completion:** {completed_tasks} / {total_tasks} tasks ({completed_tasks / total_tasks * 100:.1f}%)"
)

# ==========================================
# SECTION 1: 25-DAY TRACKER
# ==========================================
if nav_page == "📅 25-Day Daily Tracker":
    st.subheader("Daily Checklist (GATE + Fitness)")
    selected_day = st.selectbox("Select Day:", list(tracker_data.keys()), key="tracker_day_select")
    day_info = tracker_data[selected_day]

    default_dt = (
        datetime.strptime(day_info["date"], "%Y-%m-%d").date()
        if day_info.get("date")
        else date.today()
    )
    log_date = st.date_input("Date for this Day:", value=default_dt, key="tracker_date_input")

    col1, col2 = st.columns(2)
    with col1:
        st.markdown("### 📚 GATE Prep")
        q_done = st.checkbox("Practiced 20–30 PYQs with Gemini", value=day_info["gate_pyq"], key="chk_pyq")
        rev_done = st.checkbox("Uploaded End-of-Day Formula Sheet", value=day_info["gate_revision"], key="chk_rev")
        pyq_count = st.number_input(
            "PYQs Completed Today (Target: 20–30)",
            min_value=0,
            max_value=200,
            value=int(day_info.get("pyq_solved_count", 0)),
            key="num_pyq_count",
        )
    with col2:
        st.markdown("### 💪 Fitness")
        w_done = st.checkbox("Workout / Walk Completed", value=day_info["workout"], key="chk_workout")
        d_done = st.checkbox("Hit Step & Nutrition Target", value=day_info["steps_diet"], key="chk_diet")

    daily_note = st.text_area("Daily Reflection / Weak Concepts:", value=day_info.get("notes", ""), key="txt_daily_note")

    if st.button("💾 Save Day Progress", type="primary", key="btn_save_day"):
        tracker_data[selected_day] = {
            "date": str(log_date),
            "gate_pyq": q_done,
            "gate_revision": rev_done,
            "workout": w_done,
            "steps_diet": d_done,
            "pyq_solved_count": pyq_count,
            "notes": daily_note,
        }
        save_gh_json(
            GITHUB_TOKEN,
            GITHUB_REPO,
            GITHUB_BRANCH,
            TRACKER_PATH,
            tracker_data,
            tracker_sha,
            f"Update tracker for {selected_day}",
        )
        st.success(f"{selected_day} ({log_date}) saved!")
        st.rerun()

    st.divider()
    st.markdown("### 📊 25-Day Progress Table")
    overview_rows = [
        {
            "Day": day,
            "Date": status.get("date", "-"),
            "PYQs": f"{'✅' if status['gate_pyq'] else '⬜'} ({status.get('pyq_solved_count', 0)} Qs)",
            "Formula Sheet": "✅" if status["gate_revision"] else "⬜",
            "Workout": "✅" if status["workout"] else "⬜",
            "Diet/Steps": "✅" if status["steps_diet"] else "⬜",
            "Notes": status.get("notes", ""),
        }
        for day, status in tracker_data.items()
    ]
    st.dataframe(overview_rows, use_container_width=True, hide_index=True)

# ==========================================
# SECTION 2: QUESTION PAPER + GEMINI SOLVER
# ==========================================
elif nav_page == "🤖 PYQ Paper & Gemini Solver":
    st.subheader("Auto-Advancing PYQ Solver (Question Paper + Answer Key)")

    if "last_uploaded_pdf_key" not in st.session_state:
        st.session_state.last_uploaded_pdf_key = None
    if "last_uploaded_key_token" not in st.session_state:
        st.session_state.last_uploaded_key_token = None

    saved_papers = list(paper_state["papers"].keys())
    default_idx = (
        saved_papers.index(paper_state["active_paper"])
        if paper_state.get("active_paper") in saved_papers
        else 0
    )

    up_col1, up_col2 = st.columns(2)

    with up_col1:
        with st.container(border=True):
            st.markdown("### 1️⃣ Upload Question Paper (PDF)")
            new_pdf = st.file_uploader("Choose Question Paper PDF", type=["pdf"], key="upload_gh_pdf")
            if new_pdf is not None:
                upload_token = f"{new_pdf.name}_{new_pdf.size}"
                if upload_token != st.session_state.last_uploaded_pdf_key:
                    try:
                        safe_name = re.sub(r"[^a-zA-Z0-9._-]", "_", new_pdf.name)
                        gh_pdf_path = f"{REPO_PREFIX}/saved_papers/{safe_name}"
                        pdf_bytes = new_pdf.getvalue()

                        _, existing_pdf_sha = gh_get_file(GITHUB_TOKEN, GITHUB_REPO, GITHUB_BRANCH, gh_pdf_path)
                        gh_put_file(
                            GITHUB_TOKEN,
                            GITHUB_REPO,
                            GITHUB_BRANCH,
                            gh_pdf_path,
                            pdf_bytes,
                            f"Upload question paper {safe_name}",
                            sha=existing_pdf_sha,
                        )

                        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
                        if safe_name not in paper_state["papers"]:
                            paper_state["papers"][safe_name] = {
                                "gh_path": gh_pdf_path,
                                "current_page": 1,
                                "last_q_num": 1,
                                "total_pages": len(doc),
                                "answer_key_raw": "",
                            }
                        paper_state["active_paper"] = safe_name
                        save_gh_json(
                            GITHUB_TOKEN,
                            GITHUB_REPO,
                            GITHUB_BRANCH,
                            PAPER_STATE_PATH,
                            paper_state,
                            paper_state_sha,
                            f"Set active paper to {safe_name}",
                        )
                        st.session_state.last_uploaded_pdf_key = upload_token
                        st.session_state[f"pdf_bytes_{safe_name}"] = pdf_bytes
                        st.success(f"Uploaded '{safe_name}' ({len(doc)} pages).")
                        st.rerun()
                    except Exception as e:
                        st.error(f"Failed to upload question paper: {e}")

    with up_col2:
        with st.container(border=True):
            st.markdown("### 2️⃣ Upload Answer Key (.pdf or .txt)")
            if not saved_papers:
                st.info("Upload a question paper on the left first so the answer key attaches to it.")
            else:
                target_paper_for_key = st.selectbox(
                    "Attach Answer Key To Paper:",
                    saved_papers,
                    index=default_idx,
                    key="target_key_paper_select",
                )
                key_file = st.file_uploader(
                    "Choose Answer Key File (.pdf or .txt)",
                    type=["pdf", "txt"],
                    key="upload_answer_key_file",
                )
                if key_file is not None:
                    key_token = f"{target_paper_for_key}_{key_file.name}_{key_file.size}"
                    if key_token != st.session_state.last_uploaded_key_token:
                        try:
                            extracted_key = extract_text_from_key_file(key_file)
                            parsed_preview = parse_answer_key(extracted_key)
                            paper_state["papers"][target_paper_for_key]["answer_key_raw"] = extracted_key
                            save_gh_json(
                                GITHUB_TOKEN,
                                GITHUB_REPO,
                                GITHUB_BRANCH,
                                PAPER_STATE_PATH,
                                paper_state,
                                paper_state_sha,
                                f"Save answer key for {target_paper_for_key}",
                            )
                            st.session_state.last_uploaded_key_token = key_token
                            st.success(
                                f"Saved answer key for '{target_paper_for_key}' ({len(parsed_preview)} questions parsed)."
                            )
                            st.rerun()
                        except Exception as e:
                            st.error(f"Failed to save answer key: {e}")

                existing_key_text = paper_state["papers"][target_paper_for_key].get("answer_key_raw", "")
                with st.expander("View / Edit Parsed Answer Key"):
                    edited_key = st.text_area(
                        "GATE Key Table Text:",
                        value=existing_key_text,
                        height=100,
                        key=f"manual_key_{target_paper_for_key}",
                    )
                    if st.button("💾 Save Key Edits", key=f"save_key_edits_{target_paper_for_key}"):
                        paper_state["papers"][target_paper_for_key]["answer_key_raw"] = edited_key
                        save_gh_json(
                            GITHUB_TOKEN,
                            GITHUB_REPO,
                            GITHUB_BRANCH,
                            PAPER_STATE_PATH,
                            paper_state,
                            paper_state_sha,
                            f"Update answer key for {target_paper_for_key}",
                        )
                        st.success("Answer key updated!")
                        st.rerun()

    saved_papers = list(paper_state["papers"].keys())
    if not saved_papers:
        st.info("Upload your GATE PYQ PDF above once. It will auto-advance and resume where you left off.")
    else:
        top_c1, top_c2, top_c3 = st.columns([2, 1, 1])
        with top_c1:
            curr_idx = (
                saved_papers.index(paper_state["active_paper"])
                if paper_state.get("active_paper") in saved_papers
                else 0
            )
            chosen_paper = st.selectbox(
                "Active Question Paper:",
                saved_papers,
                index=curr_idx,
                key="active_paper_select",
            )
            if chosen_paper != paper_state["active_paper"]:
                paper_state["active_paper"] = chosen_paper
                save_gh_json(
                    GITHUB_TOKEN,
                    GITHUB_REPO,
                    GITHUB_BRANCH,
                    PAPER_STATE_PATH,
                    paper_state,
                    paper_state_sha,
                    f"Switch active paper to {chosen_paper}",
                )
                st.rerun()

        p_meta = paper_state["papers"][chosen_paper]
        p_meta.setdefault("answer_key_raw", "")
        gh_pdf_path = p_meta.get("gh_path", f"{REPO_PREFIX}/saved_papers/{chosen_paper}")
        parsed_key_map = parse_answer_key(p_meta.get("answer_key_raw", ""))

        with top_c2:
            solver_day = st.selectbox("Today's Day:", list(tracker_data.keys()), key="solver_day_select")
        with top_c3:
            target_qs = st.number_input(
                "Daily Target Qs:",
                min_value=1,
                max_value=100,
                value=25,
                key="daily_target_qs_num",
            )

        cache_key = f"pdf_bytes_{chosen_paper}"
        if cache_key not in st.session_state or st.session_state[cache_key] is None:
            pdf_bytes, _ = gh_get_file(GITHUB_TOKEN, GITHUB_REPO, GITHUB_BRANCH, gh_pdf_path)
            st.session_state[cache_key] = pdf_bytes

        pdf_bytes = st.session_state.get(cache_key)
        if not pdf_bytes:
            st.error("Could not load saved PDF from GitHub.")
            st.stop()

        q_num_now = int(p_meta.get("last_q_num", 1))
        curr_page_now = int(p_meta.get("current_page", 1))
        total_pages_now = int(p_meta.get("total_pages", 1))

        today_solved = int(tracker_data[solver_day].get("pyq_solved_count", 0))
        st.progress(min(today_solved / target_qs, 1.0))
        st.caption(
            f"**Current Question:** **Q.{q_num_now}** · **Page:** **{curr_page_now}**/{total_pages_now} · "
            f"Answer Key Parsed: **{len(parsed_key_map)} Qs** · "
            f"**{solver_day} Solved:** {today_solved} / {target_qs}"
        )

        # Step buttons: Previous/Next Page & Previous/Next Question
        step_c1, step_c2, step_c3, step_c4 = st.columns(4)
        step_updated = False
        step_msg = ""

        with step_c1:
            if st.button("⬅️ Previous Page", disabled=(curr_page_now <= 1), key=f"prev_pg_{chosen_paper}"):
                p_meta["current_page"] = curr_page_now - 1
                step_updated = True
                step_msg = f"Move {chosen_paper} to Page {p_meta['current_page']}"
        with step_c2:
            if st.button("➡️ Next Page", disabled=(curr_page_now >= total_pages_now), key=f"next_pg_{chosen_paper}"):
                p_meta["current_page"] = curr_page_now + 1
                step_updated = True
                step_msg = f"Move {chosen_paper} to Page {p_meta['current_page']}"
        with step_c3:
            if st.button("⏮️ Previous Question", disabled=(q_num_now <= 1), key=f"prev_q_{chosen_paper}"):
                prev_q = q_num_now - 1
                p_meta["last_q_num"] = prev_q
                p_meta["current_page"] = find_page_for_question(pdf_bytes, prev_q, curr_page_now, total_pages_now)
                step_updated = True
                step_msg = f"Move {chosen_paper} to Q.{prev_q}"
        with step_c4:
            if st.button("⏭️ Next Question", key=f"next_q_{chosen_paper}"):
                next_q = q_num_now + 1
                p_meta["last_q_num"] = next_q
                p_meta["current_page"] = find_page_for_question(pdf_bytes, next_q, curr_page_now, total_pages_now)
                step_updated = True
                step_msg = f"Move {chosen_paper} to Q.{next_q}"

        if step_updated:
            save_gh_json(
                GITHUB_TOKEN,
                GITHUB_REPO,
                GITHUB_BRANCH,
                PAPER_STATE_PATH,
                paper_state,
                paper_state_sha,
                step_msg,
            )
            st.rerun()

        q_num_now = int(p_meta.get("last_q_num", 1))
        curr_page_now = int(p_meta.get("current_page", 1))

        left_col, right_col = st.columns([1.15, 1])

        with left_col:
            st.markdown(f"#### 📄 Question Paper — Page {curr_page_now} (Q.{q_num_now})")

            with st.expander("🚨 Emergency Override (Manual Page # / Question #)"):
                em1, em2, em3 = st.columns([1, 1, 1])
                with em1:
                    em_page = st.number_input(
                        "Override Page #",
                        min_value=1,
                        max_value=total_pages_now,
                        value=curr_page_now,
                        key=f"em_page_{chosen_paper}",
                    )
                with em2:
                    em_q = st.number_input(
                        "Override Q #",
                        min_value=1,
                        max_value=300,
                        value=q_num_now,
                        key=f"em_q_{chosen_paper}",
                    )
                with em3:
                    st.write("")
                    st.write("")
                    if st.button("Apply Override", key=f"btn_em_{chosen_paper}"):
                        p_meta["current_page"] = int(em_page)
                        p_meta["last_q_num"] = int(em_q)
                        save_gh_json(
                            GITHUB_TOKEN,
                            GITHUB_REPO,
                            GITHUB_BRANCH,
                            PAPER_STATE_PATH,
                            paper_state,
                            paper_state_sha,
                            f"Emergency override {chosen_paper} -> Page {em_page}, Q.{em_q}",
                        )
                        st.rerun()

            doc = fitz.open(stream=pdf_bytes, filetype="pdf")
            page_obj = doc[curr_page_now - 1]
            pix = page_obj.get_pixmap(dpi=160)
            page_img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            st.image(page_img, caption=f"{chosen_paper} — Page {curr_page_now}", use_container_width=True)

        with right_col:
            st.markdown(f"#### ⚡ Gemini Breakdown for Q.{q_num_now}")
            official_entry = parsed_key_map.get(q_num_now)
            official_ans = official_entry["key"] if official_entry else ""
            official_display = get_key_display(parsed_key_map, q_num_now)

            if official_display:
                st.info(f"🔑 Answer Key for **Q.{q_num_now}**: **`{official_display}`**")
            else:
                st.caption(f"No answer key entry found for Q.{q_num_now}.")

            send_entire_page = st.checkbox(
                f"Send Page {curr_page_now} image to Gemini",
                value=True,
                key="chk_send_page_img",
            )
            q_text_input = st.text_area(
                "Optional extra note / pasted question:",
                height=95,
                placeholder=f"Leave blank to auto-solve Q.{q_num_now} and advance to Q.{q_num_now + 1}...",
                key="txt_q_prompt",
            )

            if st.button(f"🚀 Solve Q.{q_num_now} & Auto-Advance to Q.{q_num_now + 1}", type="primary", key="btn_solve_q"):
                if not GEMINI_API_KEY:
                    st.error("GEMINI_API_KEY is missing in secrets.")
                elif not send_entire_page and not q_text_input.strip():
                    st.warning("Check 'Send Page image' or paste question text first.")
                else:
                    key_instruction = (
                        f"\n### 4. Answer Key Verification\nOfficial GATE Key for Q.{q_num_now}: `{official_display}`. "
                        "For MSQ (e.g., `B;C`), verify every selected option; for NAT ranges (e.g., `0.69 to 0.71`), "
                        "check if your numerical result falls within the interval. State clearly whether it MATCHES or DIFFERS."
                        if official_display
                        else "\n### 4. Answer Key Verification\nNo official key answer was provided for this question number."
                    )
                    system_instruction = (
                        "You are an expert GATE exam tutor. Give a clear, accurate breakdown with these sections:\n"
                        "### 1. Logic\nStep-by-step physical/conceptual reasoning and given values.\n"
                        "### 2. Formula\nExact equations needed with variable definitions and units.\n"
                        "### 3. Answer\nFinal option letter(s) or exact numerical answer with units."
                        + key_instruction
                    )
                    prompt_text = (
                        q_text_input.strip()
                        if q_text_input.strip()
                        else f"Solve Question {q_num_now} shown on this question paper page. Provide Logic, Formula, Answer, and Answer Key Verification."
                    )
                    contents = [prompt_text]
                    if send_entire_page:
                        contents.append(page_img)

                    try:
                        with st.spinner(f"Gemini is solving Q.{q_num_now}..."):
                            client = genai.Client(api_key=GEMINI_API_KEY)
                            resp = client.models.generate_content(
                                model=model_name,
                                contents=contents,
                                config=types.GenerateContentConfig(
                                    system_instruction=system_instruction
                                ),
                            )
                            answer_md = resp.text or "No response returned."

                        next_q = q_num_now + 1
                        next_page = find_page_for_question(
                            pdf_bytes,
                            next_q,
                            curr_page_now,
                            total_pages_now,
                        )
                        p_meta["last_q_num"] = next_q
                        p_meta["current_page"] = next_page
                        save_gh_json(
                            GITHUB_TOKEN,
                            GITHUB_REPO,
                            GITHUB_BRANCH,
                            PAPER_STATE_PATH,
                            paper_state,
                            paper_state_sha,
                            f"Auto-advance {chosen_paper} to Q.{next_q} (Page {next_page})",
                        )

                        tracker_data[solver_day]["pyq_solved_count"] = today_solved + 1
                        if tracker_data[solver_day]["pyq_solved_count"] >= target_qs:
                            tracker_data[solver_day]["gate_pyq"] = True
                        save_gh_json(
                            GITHUB_TOKEN,
                            GITHUB_REPO,
                            GITHUB_BRANCH,
                            TRACKER_PATH,
                            tracker_data,
                            tracker_sha,
                            f"Increment PYQ count for {solver_day}",
                        )

                        pyq_logs.insert(
                            0,
                            {
                                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M"),
                                "day": solver_day,
                                "paper": chosen_paper,
                                "page": curr_page_now,
                                "q_num": q_num_now,
                                "official_key": official_display or official_ans or "",
                                "prompt": prompt_text,
                                "solution": answer_md,
                            },
                        )
                        save_gh_json(
                            GITHUB_TOKEN,
                            GITHUB_REPO,
                            GITHUB_BRANCH,
                            PYQ_LOG_PATH,
                            pyq_logs,
                            pyq_logs_sha,
                            f"Log {solver_day} Q.{q_num_now} solution",
                        )
                        st.rerun()
                    except Exception as e:
                        st.error(f"Error: {e}")

            st.divider()
            st.markdown("#### 🧾 Recent Solved Questions")
            for idx, item in enumerate(pyq_logs[:10]):
                key_badge = f" · Key: `{item['official_key']}`" if item.get("official_key") else ""
                with st.expander(
                    f"{item['day']} · Q.{item['q_num']} (Page {item['page']}){key_badge} — {item['paper']}",
                    expanded=(idx == 0),
                ):
                    st.markdown(item["solution"])
                    if st.button("📌 Copy Formula to Vault", key=f"copy_f_{idx}"):
                        day_digits = int(item["day"].split()[-1])
                        save_formula_entry_gh(
                            GITHUB_TOKEN,
                            GITHUB_REPO,
                            GITHUB_BRANCH,
                            day_num=day_digits,
                            entry_date=date.today(),
                            subject=f"PYQ Q.{item['q_num']} ({item['paper']})",
                            text=item["solution"],
                        )
                        st.success("Saved to Formula Vault!")

# ==========================================
# SECTION 3: FORMULA VAULT & CONSOLIDATED PDF
# ==========================================
elif nav_page == "📐 Formula Vault & PDF":
    st.subheader("End-of-Day Formula Sheet Uploader & Multi-Day Consolidated PDF")

    left_f, right_f = st.columns([1, 1.2])

    with left_f:
        st.markdown("### 1️⃣ Upload End-of-Day Formula Sheet")
        f_day_num = st.number_input("Day Number (1 to 25):", min_value=1, max_value=25, value=1, key="f_day_num")
        f_date = st.date_input("Date:", value=date.today(), key="formula_date_input")
        f_subject = st.text_input(
            "Topic / Subject Covered Today:",
            placeholder="e.g., Mass Transfer & Bioreactor Design Formulas",
            key="f_subject",
        )
        f_notes = st.text_area(
            "Typed Key Formulas / Takeaways (Optional):",
            height=110,
            placeholder="Write any extra formulas or rules you learned today...",
            key="f_notes",
        )
        f_files = st.file_uploader(
            "Upload Formula Sheet Photos or PDF (PNG, JPG, PDF):",
            type=["png", "jpg", "jpeg", "pdf"],
            accept_multiple_files=True,
            key="end_of_day_formulas",
        )

        if st.button("💾 Save End-of-Day Formula Sheet", type="primary", key="btn_save_formula"):
            if not f_notes.strip() and not f_files:
                st.warning("Upload at least one image/PDF or type some notes before saving.")
            else:
                try:
                    with st.spinner("Saving formula sheet..."):
                        save_formula_entry_gh(
                            GITHUB_TOKEN,
                            GITHUB_REPO,
                            GITHUB_BRANCH,
                            day_num=f_day_num,
                            entry_date=f_date,
                            subject=f_subject,
                            text=f_notes,
                            uploaded_files=f_files,
                        )
                        day_key = f"Day {f_day_num}"
                        if day_key in tracker_data:
                            tracker_data[day_key]["gate_revision"] = True
                            save_gh_json(
                                GITHUB_TOKEN,
                                GITHUB_REPO,
                                GITHUB_BRANCH,
                                TRACKER_PATH,
                                tracker_data,
                                tracker_sha,
                                f"Mark formula sheet done for {day_key}",
                            )
                    st.success(f"Saved Formula Sheet for Day {f_day_num} ({f_date})!")
                    st.rerun()
                except Exception as e:
                    st.error(f"Upload error: {e}")

    with right_f:
        st.markdown("### 2️⃣ View & Download Consolidated Notes (Day X to Day Y)")
        r1, r2 = st.columns(2)
        with r1:
            start_day = st.number_input("From Day:", min_value=1, max_value=25, value=1, key="start_day_num")
        with r2:
            end_day = st.number_input("To Day:", min_value=1, max_value=25, value=25, key="end_day_num")

        if start_day > end_day:
            st.error("'From Day' cannot be greater than 'To Day'.")
        else:
            try:
                pdf_bytes, matched_entries = build_consolidated_pdf_gh(
                    GITHUB_TOKEN, GITHUB_REPO, GITHUB_BRANCH, start_day, end_day
                )
                if pdf_bytes:
                    st.success(
                        f"Found **{len(matched_entries)}** saved formula sheet(s) from **Day {start_day}** to **Day {end_day}**."
                    )
                    st.download_button(
                        label=f"⬇️ Download Consolidated PDF (Day {start_day}–Day {end_day})",
                        data=pdf_bytes,
                        file_name=f"GATE_Formulas_Day{start_day}_to_Day{end_day}.pdf",
                        mime="application/pdf",
                        type="primary",
                    )

                    st.markdown("#### 📖 Consolidated Notes Preview:")
                    preview_doc = fitz.open(stream=pdf_bytes, filetype="pdf")
                    for p_idx, page in enumerate(preview_doc):
                        pix = page.get_pixmap(dpi=140)
                        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                        st.image(img, caption=f"Page {p_idx + 1} of {len(preview_doc)}", use_container_width=True)
                else:
                    st.info(f"No formula sheets saved between Day {start_day} and Day {end_day} yet.")
            except Exception as e:
                st.error(f"Error building consolidated PDF: {e}")

# ==========================================
# SECTION 4: WEIGHT-LOSS COOKING STUDIO
# ==========================================
elif nav_page == "🍳 Weight-Loss Cooking Studio":
    st.subheader("🍳 High-Protein Weight-Loss Meal Generator (Scaled to Your Grams)")

    if "cook_dishes" not in st.session_state:
        st.session_state.cook_dishes = []
    if "cook_ingredient" not in st.session_state:
        st.session_state.cook_ingredient = ""
    if "cook_grams" not in st.session_state:
        st.session_state.cook_grams = 250
    if "cook_recipe_md" not in st.session_state:
        st.session_state.cook_recipe_md = ""
    if "selected_dish_name" not in st.session_state:
        st.session_state.selected_dish_name = ""

    with st.container(border=True):
        c1, c2 = st.columns([2, 1])
        with c1:
            selected_protein_preset = st.selectbox(
                "Pick a High-Protein Source:",
                PROTEIN_CATALOG,
                index=0,
                key="cook_protein_preset",
            )
        with c2:
            raw_grams = st.number_input(
                "Quantity You Have (grams):",
                min_value=20,
                max_value=5000,
                value=250,
                step=10,
                key="cook_raw_grams",
            )

        custom_source = ""
        if selected_protein_preset == "Custom (Type your own)":
            custom_source = st.text_input(
                "Enter Custom Protein / Food Source:",
                placeholder="e.g., Chicken breast, Prawns, Eggs, Paneer, Soya chunks",
                key="cook_custom_source",
            )

        c3, c4 = st.columns([2, 1])
        with c3:
            style_pref = st.text_input(
                "Cuisine / Cooking Style Preference (Optional):",
                placeholder="e.g., South Indian pepper roast, Pan-seared, Air fryer, High-protein bowl",
                key="cook_style_pref",
            )
        with c4:
            num_options = st.selectbox("Number of High-Protein Options:", [6, 8, 10], index=1, key="cook_num_options")

        effective_source = (
            custom_source.strip()
            if selected_protein_preset == "Custom (Type your own)"
            else selected_protein_preset
        )

        if st.button("🥗 Generate High-Protein Weight-Loss Options", type="primary", key="btn_gen_dishes"):
            if not GEMINI_API_KEY:
                st.error("GEMINI_API_KEY is missing in secrets.")
            elif not effective_source:
                st.warning("Select or type a high-protein food source first (e.g., Chicken Breast).")
            else:
                dish_prompt = (
                    f"Suggest {num_options} distinct, genuinely high-protein, calorie-controlled weight-loss dishes "
                    f"built around {raw_grams}g of {effective_source}. "
                    f"{f'Cooking/cuisine preference: {style_pref.strip()}. ' if style_pref.strip() else ''}"
                    "Prioritize high protein-to-calorie ratio and lean/low-oil preparation methods (e.g., dry spice roast, "
                    "tawa/pan-seared, air-fried, high-protein stir-fry with veggies, protein soup/broth, grilled skewers, "
                    "high-protein salad/grain bowl, or lean curry). Include protein boosters where helpful (such as egg whites, "
                    "Greek yogurt/curd marinade, lentils/sprouts, or tofu/paneer) so every option delivers strong protein.\n"
                    "Return ONLY a valid JSON array of objects, where each object has exact keys: "
                    '"name" (dish title), "style" (cooking method/flavor profile), '
                    '"calories" (estimated total kcal, e.g., "340 kcal"), '
                    '"protein" (estimated total protein in grams, e.g., "58g protein"), '
                    'and "summary" (1-sentence description).'
                )
                try:
                    with st.spinner(f"Generating {num_options} high-protein dishes for {raw_grams}g {effective_source}..."):
                        client = genai.Client(api_key=GEMINI_API_KEY)
                        resp = client.models.generate_content(
                            model=model_name,
                            contents=dish_prompt,
                            config=types.GenerateContentConfig(
                                response_mime_type="application/json"
                            ),
                        )
                        dishes_list = json.loads(resp.text)
                        st.session_state.cook_dishes = dishes_list
                        st.session_state.cook_ingredient = effective_source
                        st.session_state.cook_grams = int(raw_grams)
                        st.session_state.cook_recipe_md = ""
                except Exception as e:
                    st.error(f"Could not generate dish options: {e}")

    if st.session_state.cook_dishes:
        st.markdown(
            f"### 🍽️ High-Protein Weight-Loss Options for **{st.session_state.cook_grams}g {st.session_state.cook_ingredient}**"
        )

        cols = st.columns(2)
        for idx, dish in enumerate(st.session_state.cook_dishes):
            with cols[idx % 2]:
                with st.container(border=True):
                    st.markdown(f"**{idx + 1}. {dish.get('name', 'Dish')}**")
                    st.caption(
                        f"Style: {dish.get('style', '-')} · 💪 {dish.get('protein', '-')} · 🔥 {dish.get('calories', '-')}"
                    )
                    st.write(dish.get("summary", ""))

        st.divider()
        dish_names = [d.get("name", f"Dish {i+1}") for i, d in enumerate(st.session_state.cook_dishes)]
        chosen_dish = st.selectbox("Choose the Dish You Want to Cook:", dish_names, key="cook_chosen_dish")

        if st.button("👨‍🍳 Show Exact Ingredients & Step-by-Step Procedure", type="primary", key="btn_gen_recipe"):
            if not GEMINI_API_KEY:
                st.error("GEMINI_API_KEY is missing in secrets.")
            else:
                recipe_prompt = (
                    f"Give a complete, practical high-protein weight-loss recipe for '{chosen_dish}' scaled specifically to "
                    f"**{st.session_state.cook_grams}g of {st.session_state.cook_ingredient}**.\n\n"
                    "Structure your response into these exact sections:\n"
                    "### 1. Exact Ingredients & Quantities\n"
                    f"- Start with **{st.session_state.cook_grams}g {st.session_state.cook_ingredient}** and list every spice, aromatic, vegetable, protein booster, and oil/liquid with exact gram, teaspoon, tablespoon, or ml measurements scaled for {st.session_state.cook_grams}g (keep oil minimal for fat loss).\n"
                    "### 2. Step-by-Step Cooking Procedure\n"
                    "- Clear numbered steps from prep/marination to exact pan heat levels, cooking times, and doneness cues.\n"
                    "### 3. Macro & Calorie Breakdown\n"
                    "- Total protein (g), calories (kcal), carbs (g), and fats (g) for the entire batch, plus portioning tip."
                )
                try:
                    with st.spinner(f"Scaling recipe for {st.session_state.cook_grams}g {st.session_state.cook_ingredient}..."):
                        client = genai.Client(api_key=GEMINI_API_KEY)
                        resp = client.models.generate_content(
                            model=model_name,
                            contents=recipe_prompt,
                        )
                        st.session_state.selected_dish_name = chosen_dish
                        st.session_state.cook_recipe_md = resp.text or "No recipe generated."
                except Exception as e:
                    st.error(f"Error generating recipe: {e}")

    if st.session_state.cook_recipe_md:
        with st.container(border=True):
            st.markdown(
                f"## 📖 {st.session_state.selected_dish_name} ({st.session_state.cook_grams}g {st.session_state.cook_ingredient})"
            )
            st.markdown(st.session_state.cook_recipe_md)
