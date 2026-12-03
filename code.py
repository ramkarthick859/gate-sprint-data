import base64
from datetime import date, datetime
import io
import json
import os
import re
import time

from fpdf import FPDF
import fitz  # PyMuPDF
from google import genai
from google.genai import types
from PIL import Image, ImageDraw
import requests
import streamlit as st

st.set_page_config(page_title="25-Day GATE & Fitness Sprint", layout="wide")

REPO_PREFIX = "gate_app_storage"
SAVED_PAPERS_DIR = f"{REPO_PREFIX}/saved_papers"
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

SUPERSCRIPT_MAP = {
    "0": "⁰",
    "1": "¹",
    "2": "²",
    "3": "³",
    "4": "⁴",
    "5": "⁵",
    "6": "⁶",
    "7": "⁷",
    "8": "⁸",
    "9": "⁹",
    "+": "⁺",
    "-": "⁻",
    "n": "ⁿ",
}

SUBSCRIPT_MAP = {
    "0": "₀",
    "1": "₁",
    "2": "₂",
    "3": "₃",
    "4": "₄",
    "5": "₅",
    "6": "₆",
    "7": "₇",
    "8": "₈",
    "9": "₉",
    "+": "₊",
    "-": "₋",
}

LATEX_SYMBOL_MAP = {
    r"\times": "×",
    r"\cdot": "·",
    r"\div": "÷",
    r"\pm": "±",
    r"\mp": "∓",
    r"\rightarrow": "→",
    r"\to": "→",
    r"\leftarrow": "←",
    r"\Rightarrow": "⇒",
    r"\Leftrightarrow": "⇔",
    r"\leq": "≤",
    r"\le": "≤",
    r"\geq": "≥",
    r"\ge": "≥",
    r"\neq": "≠",
    r"\ne": "≠",
    r"\approx": "≈",
    r"\propto": "∝",
    r"\infty": "∞",
    r"\int": "∫",
    r"\iint": "∬",
    r"\oint": "∮",
    r"\sum": "∑",
    r"\prod": "∏",
    r"\partial": "∂",
    r"\nabla": "∇",
    r"\alpha": "α",
    r"\beta": "β",
    r"\gamma": "γ",
    r"\Gamma": "Γ",
    r"\delta": "δ",
    r"\Delta": "Δ",
    r"\epsilon": "ε",
    r"\varepsilon": "ε",
    r"\zeta": "ζ",
    r"\eta": "η",
    r"\theta": "θ",
    r"\Theta": "Θ",
    r"\lambda": "λ",
    r"\Lambda": "Λ",
    r"\mu": "µ",
    r"\nu": "ν",
    r"\xi": "ξ",
    r"\pi": "π",
    r"\Pi": "Π",
    r"\rho": "ρ",
    r"\sigma": "σ",
    r"\Sigma": "Σ",
    r"\tau": "τ",
    r"\phi": "φ",
    r"\varphi": "φ",
    r"\Phi": "Φ",
    r"\psi": "ψ",
    r"\Psi": "Ψ",
    r"\omega": "ω",
    r"\Omega": "Ω",
    r"\degree": "°",
    r"\circ": "°",
}

PDF_UNICODE_REPLACEMENTS = {
    "∫": "integral ",
    "∬": "double-integral ",
    "∮": "contour-integral ",
    "∑": "sum ",
    "∏": "prod ",
    "√": "sqrt",
    "²": "^2",
    "³": "^3",
    "¹": "^1",
    "⁰": "^0",
    "⁴": "^4",
    "⁵": "^5",
    "⁶": "^6",
    "⁷": "^7",
    "⁸": "^8",
    "⁹": "^9",
    "₀": "_0",
    "₁": "_1",
    "₂": "_2",
    "₃": "_3",
    "₄": "_4",
    "₅": "_5",
    "₆": "_6",
    "₇": "_7",
    "₈": "_8",
    "₉": "_9",
    "×": " x ",
    "·": " * ",
    "÷": " / ",
    "±": "+/-",
    "∓": "-/+",
    "→": " -> ",
    "←": " <- ",
    "⇒": " => ",
    "⇔": " <=> ",
    "≤": "<=",
    "≥": ">=",
    "≠": "!=",
    "≈": "~=",
    "∝": " prop. to ",
    "∞": "infinity",
    "∂": "d",
    "∇": "del",
    "α": "alpha",
    "β": "beta",
    "γ": "gamma",
    "Γ": "Gamma",
    "δ": "delta",
    "Δ": "Delta",
    "ε": "epsilon",
    "ζ": "zeta",
    "η": "eta",
    "θ": "theta",
    "Θ": "Theta",
    "λ": "lambda",
    "Λ": "Lambda",
    "µ": "u",
    "μ": "u",
    "ν": "nu",
    "ξ": "xi",
    "π": "pi",
    "Π": "Pi",
    "ρ": "rho",
    "σ": "sigma",
    "Σ": "Sigma",
    "τ": "tau",
    "φ": "phi",
    "Φ": "Phi",
    "ψ": "psi",
    "Ψ": "Psi",
    "ω": "omega",
    "Ω": "Ohm",
    "°": " deg",
    "—": "-",
    "–": "-",
    "“": '"',
    "”": '"',
    "‘": "'",
    "’": "'",
    "•": "*",
}


def extract_formula_section(solution_md: str) -> str:
    """Extracts only the text under the Formula heading from a solution breakdown."""
    if not solution_md:
        return ""
    match = re.search(
        r"(?ims)^#{1,4}\s*(?:\d+\.\s*)?Formula(?:\s+Sheet)?\s*$\s*(.*?)(?=^#{1,4}\s+|\Z)",
        solution_md,
    )
    if match:
        return match.group(1).strip()
    return solution_md.strip()


def _replace_braced_group(text: str, macro: str, replacer) -> str:
    pattern = re.compile(rf"\\{macro}\s*\{{")
    while True:
        m = pattern.search(text)
        if not m:
            break
        start_brace = m.end() - 1
        depth = 0
        end_idx = None
        for idx in range(start_brace, len(text)):
            if text[idx] == "{":
                depth += 1
            elif text[idx] == "}":
                depth -= 1
                if depth == 0:
                    end_idx = idx
                    break
        if end_idx is None:
            break
        inner = text[start_brace + 1 : end_idx]
        text = text[: m.start()] + replacer(inner) + text[end_idx + 1 :]
    return text


def _replace_frac(text: str) -> str:
    pattern = re.compile(r"\\(?:d?frac)\s*\{")
    while True:
        m = pattern.search(text)
        if not m:
            break
        num_start = m.end() - 1
        depth = 0
        num_end = None
        for idx in range(num_start, len(text)):
            if text[idx] == "{":
                depth += 1
            elif text[idx] == "}":
                depth -= 1
                if depth == 0:
                    num_end = idx
                    break
        if num_end is None or num_end + 1 >= len(text) or text[num_end + 1] != "{":
            break
        den_start = num_end + 1
        depth = 0
        den_end = None
        for idx in range(den_start, len(text)):
            if text[idx] == "{":
                depth += 1
            elif text[idx] == "}":
                depth -= 1
                if depth == 0:
                    den_end = idx
                    break
        if den_end is None:
            break
        num_str = text[num_start + 1 : num_end].strip()
        den_str = text[den_start + 1 : den_end].strip()
        text = text[: m.start()] + f"({num_str})/({den_str})" + text[den_end + 1 :]
    return text


def format_formulas_readable(raw_text: str) -> str:
    """Converts raw LaTeX & markup in formula text into clear, human-readable formulas and symbols."""
    if not raw_text:
        return ""
    s = raw_text.replace("\r\n", "\n")

    s = re.sub(r"\$\$(.+?)\$\$", r"\1", s, flags=re.DOTALL)
    s = re.sub(r"(?<!\$)\$([^$\n]+?)\$(?!\$)", r"\1", s)

    for macro in ("text", "mathrm", "mathbf", "operatorname"):
        s = _replace_braced_group(s, macro, lambda inner: inner)

    s = _replace_braced_group(s, "sqrt", lambda inner: f"√({inner})")
    s = _replace_frac(s)
    s = re.sub(r"\\(?:left|right|big|Big|bigg|Bigg)\s*", "", s)

    for tex_cmd, sym in sorted(LATEX_SYMBOL_MAP.items(), key=lambda x: -len(x[0])):
        s = s.replace(tex_cmd, sym)

    def _sup_repl(m):
        grp = (m.group(1) or m.group(2) or "").strip()
        if all(ch in SUPERSCRIPT_MAP for ch in grp):
            return "".join(SUPERSCRIPT_MAP[ch] for ch in grp)
        return f"^({grp})" if len(grp) > 1 else f"^{grp}"

    s = re.sub(r"\^\s*(?:\{([^{}]+)\}|([A-Za-z0-9+\-]))", _sup_repl, s)

    def _sub_repl(m):
        grp = (m.group(1) or m.group(2) or "").strip()
        if all(ch in SUBSCRIPT_MAP for ch in grp):
            return "".join(SUBSCRIPT_MAP[ch] for ch in grp)
        return f"_({grp})" if len(grp) > 1 else f"_{grp}"

    s = re.sub(r"_\s*(?:\{([^{}]+)\}|([A-Za-z0-9+\-]))", _sub_repl, s)

    s = re.sub(r"\\([,;:!])", r"\1", s)
    s = re.sub(r"\\[a-zA-Z]+", "", s)
    s = s.replace("{", "").replace("}", "")
    s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
    s = re.sub(r"[ \t]{2,}", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def to_pdf_safe_text(text: str) -> str:
    """Converts readable formula/unit text into clean ASCII/Latin-1 text safe for FPDF."""
    cleaned = format_formulas_readable(text)
    for k, v in PDF_UNICODE_REPLACEMENTS.items():
        cleaned = cleaned.replace(k, v)
    return cleaned.encode("latin-1", "replace").decode("latin-1")


def render_formula_card_image(title: str, formula_text: str) -> bytes:
    """Renders a clean visual formula card image (PNG) for display in the Formula Vault."""
    readable = format_formulas_readable(formula_text)
    safe_img_txt = to_pdf_safe_text(readable)
    lines = []
    for para in safe_img_txt.splitlines():
        if not para.strip():
            lines.append("")
            continue
        words = para.split(" ")
        curr = ""
        for w in words:
            candidate = f"{curr} {w}".strip()
            if len(candidate) > 78:
                lines.append(curr)
                curr = w
            else:
                curr = candidate
        if curr:
            lines.append(curr)

    line_h = 26
    pad = 28
    width = 920
    height = max(140, pad * 2 + 44 + len(lines) * line_h)

    img = Image.new("RGB", (width, height), color=(248, 250, 252))
    draw = ImageDraw.Draw(img)
    draw.rectangle([8, 8, width - 8, height - 8], outline=(203, 213, 225), width=2)
    draw.text((pad, pad), to_pdf_safe_text(title)[:85], fill=(15, 23, 42))
    draw.line([(pad, pad + 32), (width - pad, pad + 32)], fill=(203, 213, 225), width=1)

    y = pad + 44
    for ln in lines:
        draw.text((pad, y), ln, fill=(30, 41, 59))
        y += line_h

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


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

    def _send(current_sha):
        payload = {
            "message": message,
            "content": base64.b64encode(content_bytes).decode("ascii"),
            "branch": branch,
        }
        if current_sha:
            payload["sha"] = current_sha
        return requests.put(url, headers=gh_headers(token), json=payload, timeout=30)

    resp = _send(sha)
    if resp.status_code in (409, 422):
        _, fresh_sha = gh_get_file(token, repo, branch, path)
        resp = _send(fresh_sha)

    if not resp.ok:
        detail = f"GitHub PUT failed ({resp.status_code}) for '{path}' on branch '{branch}': {resp.text[:300]}"
        print(detail)
        raise requests.exceptions.HTTPError(detail, response=resp)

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


def sync_saved_papers_from_gh(token: str, repo: str, branch: str, paper_state: dict, paper_state_sha):
    papers_dict = paper_state.setdefault("papers", {})
    gh_files = gh_list_dir(token, repo, branch, SAVED_PAPERS_DIR)
    changed = False

    for item in gh_files:
        name = item.get("name", "")
        path = item.get("path", "")
        if name.lower().endswith(".pdf") and name not in papers_dict:
            papers_dict[name] = {
                "gh_path": path,
                "current_page": 1,
                "last_q_num": 1,
                "total_pages": 1,
                "answer_key_raw": "",
            }
            changed = True

    if not paper_state.get("active_paper") and papers_dict:
        paper_state["active_paper"] = next(iter(papers_dict.keys()))
        changed = True

    if changed:
        paper_state_sha = save_gh_json(
            token,
            repo,
            branch,
            PAPER_STATE_PATH,
            paper_state,
            paper_state_sha,
            "Sync saved question papers from GitHub",
        )
    return paper_state, paper_state_sha


def generate_with_fallback(
    client: genai.Client,
    primary_model: str,
    contents,
    config=None,
    fallback_model: str = "gemini-3.5-flash",
    max_retries: int = 3,
):
    models_to_try = [primary_model]
    if fallback_model and fallback_model != primary_model:
        models_to_try.append(fallback_model)

    last_exc = None
    for mdl in models_to_try:
        for attempt in range(max_retries):
            try:
                if config is not None:
                    return client.models.generate_content(model=mdl, contents=contents, config=config)
                return client.models.generate_content(model=mdl, contents=contents)
            except Exception as exc:
                last_exc = exc
                err_str = str(exc)
                is_transient = "503" in err_str or "UNAVAILABLE" in err_str or "429" in err_str
                if not is_transient or attempt == max_retries - 1:
                    break
                time.sleep(1.5 * (2**attempt))

    raise last_exc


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


def page_contains_question(page_text: str, q_num: int) -> bool:
    if not page_text:
        return False
    patterns = [
        re.compile(rf"(?im)^\s*(?:Q\.?|Question)?\s*{q_num}\s*(?:[\.\):\-]|$)"),
        re.compile(rf"(?i)\bQ\.?\s*{q_num}\b"),
    ]
    return any(p.search(page_text) for p in patterns)


def find_page_for_question(pdf_bytes: bytes, q_num: int, fallback_page: int, total_pages: int) -> tuple[int, bool]:
    safe_fallback = max(1, min(int(fallback_page), max(1, int(total_pages))))
    try:
        doc = fitz.open(stream=pdf_bytes, filetype="pdf")
        num_pages = len(doc)
        if num_pages == 0:
            return 1, False
        start_idx = max(0, min(safe_fallback - 1, num_pages - 1))

        curr_txt = doc[start_idx].get_text("text") or ""
        if page_contains_question(curr_txt, q_num):
            return start_idx + 1, True

        for idx in range(start_idx + 1, num_pages):
            txt = doc[idx].get_text("text") or ""
            if page_contains_question(txt, q_num):
                return idx + 1, True

        for idx in range(0, start_idx):
            txt = doc[idx].get_text("text") or ""
            if page_contains_question(txt, q_num):
                return idx + 1, True
    except Exception:
        pass
    return safe_fallback, False


def save_formula_entry_gh(
    token: str,
    repo: str,
    branch: str,
    day_num: int,
    entry_date,
    subject: str,
    text: str,
    uploaded_files=None,
    auto_render_formula_image: bool = False,
    source_type: str = "scanned",
):
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    formula_folder = f"{REPO_PREFIX}/daily_formulas"
    image_paths = []
    img_counter = 0

    clean_source = "gemini" if source_type == "gemini" else "scanned"
    clean_subject = subject.strip() or (
        "Gemini Formula Sheet" if clean_source == "gemini" else "Scanned Formula Sheet"
    )
    readable_text = format_formulas_readable(text.strip())

    if auto_render_formula_image and readable_text:
        card_bytes = render_formula_card_image(f"Day {day_num} - {clean_subject}", readable_text)
        gh_card_path = f"{formula_folder}/day{day_num:02d}_{timestamp}_{clean_source}_card_{img_counter}.png"
        gh_put_file(
            token,
            repo,
            branch,
            gh_card_path,
            card_bytes,
            f"Add {clean_source} formula card image for Day {day_num}",
        )
        image_paths.append(gh_card_path)
        img_counter += 1

    if uploaded_files:
        for file in uploaded_files:
            ext = os.path.splitext(file.name)[1].lower()
            if ext == ".pdf":
                pdf_doc = fitz.open(stream=file.read(), filetype="pdf")
                for page in pdf_doc:
                    pix = page.get_pixmap(dpi=160)
                    gh_img_path = f"{formula_folder}/day{day_num:02d}_{timestamp}_{clean_source}_{img_counter}.png"
                    gh_put_file(
                        token,
                        repo,
                        branch,
                        gh_img_path,
                        pix.tobytes("png"),
                        f"Add {clean_source} formula image for Day {day_num}",
                    )
                    image_paths.append(gh_img_path)
                    img_counter += 1
            else:
                img = Image.open(file).convert("RGB")
                buf = io.BytesIO()
                img.save(buf, format="PNG")
                gh_img_path = f"{formula_folder}/day{day_num:02d}_{timestamp}_{clean_source}_{img_counter}.png"
                gh_put_file(
                    token,
                    repo,
                    branch,
                    gh_img_path,
                    buf.getvalue(),
                    f"Add {clean_source} formula image for Day {day_num}",
                )
                image_paths.append(gh_img_path)
                img_counter += 1

    entry_meta = {
        "day_num": int(day_num),
        "day_label": f"Day {day_num}",
        "date": str(entry_date),
        "subject": clean_subject,
        "source_type": clean_source,
        "text": readable_text,
        "images": image_paths,
    }
    meta_path = f"{formula_folder}/day{day_num:02d}_{timestamp}_{clean_source}.json"
    save_gh_json(
        token,
        repo,
        branch,
        meta_path,
        entry_meta,
        sha=None,
        commit_msg=f"Save {clean_source} formula entry for Day {day_num}",
    )


def build_consolidated_pdf_gh(
    token: str,
    repo: str,
    branch: str,
    start_day: int,
    end_day: int,
    source_type: str = "scanned",
):
    formula_folder = f"{REPO_PREFIX}/daily_formulas"
    items = gh_list_dir(token, repo, branch, formula_folder)
    meta_items = [it["path"] for it in items if it.get("name", "").endswith(".json")]

    target_source = "gemini" if source_type == "gemini" else "scanned"
    entries = []
    for m_path in meta_items:
        entry, _ = load_gh_json(token, repo, branch, m_path, None)
        if not entry:
            continue
        entry_src = entry.get("source_type")
        if not entry_src:
            entry_src = "gemini" if m_path.endswith("_gemini.json") else "scanned"
        if entry_src == target_source and start_day <= entry.get("day_num", 1) <= end_day:
            entries.append((m_path, entry))

    if not entries:
        return None, []

    entries.sort(key=lambda item: (item[1].get("day_num", 1), item[0]))

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)

    for _, entry in entries:
        pdf.add_page()
        pdf.set_font("Helvetica", "B", 15)
        src_label = "Gemini Formulas" if target_source == "gemini" else "Scanned Formulas"
        title_line = f"[{src_label}] {entry['day_label']} ({entry.get('date', '')}) - {entry['subject']}"
        pdf.cell(0, 10, to_pdf_safe_text(title_line), ln=True)
        pdf.ln(3)

        if entry.get("text"):
            pdf.set_font("Helvetica", "", 11)
            pdf.multi_cell(0, 7, to_pdf_safe_text(entry["text"]))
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
    paper_state, paper_state_sha = sync_saved_papers_from_gh(
        GITHUB_TOKEN, GITHUB_REPO, GITHUB_BRANCH, paper_state, paper_state_sha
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
        tracker_sha = save_gh_json(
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
    st.dataframe(overview_rows, width="stretch", hide_index=True)

# ==========================================
# SECTION 2: QUESTION PAPER + GEMINI SOLVER
# ==========================================
elif nav_page == "🤖 PYQ Paper & Gemini Solver":
    st.subheader("PYQ Solver (Question Paper + Answer Key)")

    if "last_uploaded_pdf_key" not in st.session_state:
        st.session_state.last_uploaded_pdf_key = None
    if "last_uploaded_key_token" not in st.session_state:
        st.session_state.last_uploaded_key_token = None
    if "q_text_match_status" not in st.session_state:
        st.session_state.q_text_match_status = {}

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
                        gh_pdf_path = f"{SAVED_PAPERS_DIR}/{safe_name}"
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
                        else:
                            paper_state["papers"][safe_name]["gh_path"] = gh_pdf_path
                            paper_state["papers"][safe_name]["total_pages"] = len(doc)

                        paper_state["active_paper"] = safe_name
                        paper_state_sha = save_gh_json(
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
                            paper_state_sha = save_gh_json(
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
                        paper_state_sha = save_gh_json(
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
        st.info("Upload your GATE PYQ PDF above once. It will resume where you left off.")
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
                paper_state_sha = save_gh_json(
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
        gh_pdf_path = p_meta.get("gh_path", f"{SAVED_PAPERS_DIR}/{chosen_paper}")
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

        doc_tmp = fitz.open(stream=pdf_bytes, filetype="pdf")
        if int(p_meta.get("total_pages", 1)) <= 1 and len(doc_tmp) > 1:
            p_meta["total_pages"] = len(doc_tmp)
            paper_state_sha = save_gh_json(
                GITHUB_TOKEN,
                GITHUB_REPO,
                GITHUB_BRANCH,
                PAPER_STATE_PATH,
                paper_state,
                paper_state_sha,
                f"Record page count for {chosen_paper}",
            )

        q_num_now = int(p_meta.get("last_q_num", 1))
        curr_page_now = int(p_meta.get("current_page", 1))
        total_pages_now = max(1, int(p_meta.get("total_pages", len(doc_tmp) or 1)))
        curr_page_now = max(1, min(curr_page_now, total_pages_now))

        with st.container(border=True):
            jmp_c1, jmp_c2, jmp_c3 = st.columns([1.4, 2, 1])
            with jmp_c1:
                if st.button("🎯 Go to Subject Section (Q.11)", type="secondary", key=f"go_subj_{chosen_paper}"):
                    subj_q = 11
                    found_pg, matched = find_page_for_question(pdf_bytes, subj_q, curr_page_now, total_pages_now)
                    p_meta["last_q_num"] = subj_q
                    p_meta["current_page"] = found_pg
                    st.session_state.q_text_match_status[f"{chosen_paper}_{subj_q}"] = matched
                    paper_state_sha = save_gh_json(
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
                    found_pg, matched = find_page_for_question(pdf_bytes, target_q, curr_page_now, total_pages_now)
                    p_meta["last_q_num"] = target_q
                    p_meta["current_page"] = found_pg
                    st.session_state.q_text_match_status[f"{chosen_paper}_{target_q}"] = matched
                    paper_state_sha = save_gh_json(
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
        curr_page_now = max(1, min(int(p_meta.get("current_page", 1)), total_pages_now))

        today_solved = int(tracker_data[solver_day].get("pyq_solved_count", 0))
        st.progress(min(today_solved / target_qs, 1.0))
        st.caption(
            f"**Current Question:** **Q.{q_num_now}** · **Page:** **{curr_page_now}**/{total_pages_now} · "
            f"Answer Key Parsed: **{len(parsed_key_map)} Qs** · "
            f"**{solver_day} Solved:** {today_solved} / {target_qs}"
        )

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
                found_pg, matched = find_page_for_question(pdf_bytes, prev_q, curr_page_now, total_pages_now)
                p_meta["last_q_num"] = prev_q
                p_meta["current_page"] = found_pg
                st.session_state.q_text_match_status[f"{chosen_paper}_{prev_q}"] = matched
                step_updated = True
                step_msg = f"Move {chosen_paper} to Q.{prev_q} (Page {p_meta['current_page']})"
        with step_c4:
            if st.button("⏭️ Next Question", key=f"next_q_{chosen_paper}"):
                next_q = q_num_now + 1
                found_pg, matched = find_page_for_question(pdf_bytes, next_q, curr_page_now, total_pages_now)
                p_meta["last_q_num"] = next_q
                p_meta["current_page"] = found_pg
                st.session_state.q_text_match_status[f"{chosen_paper}_{next_q}"] = matched
                step_updated = True
                step_msg = f"Move {chosen_paper} to Q.{next_q} (Page {p_meta['current_page']})"

        if step_updated:
            paper_state_sha = save_gh_json(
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
        curr_page_now = max(1, min(int(p_meta.get("current_page", 1)), total_pages_now))

        match_state = st.session_state.q_text_match_status.get(f"{chosen_paper}_{q_num_now}")
        if match_state is False:
            st.warning(
                f"Could not confirm **Q.{q_num_now}** in the PDF's text layer (showing **Page {curr_page_now}**). "
                "Use **Next Page / Previous Page** or **🚨 Emergency Override** if Q."
                f"{q_num_now} is on another page before solving."
            )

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
                        st.session_state.q_text_match_status[f"{chosen_paper}_{int(em_q)}"] = True
                        paper_state_sha = save_gh_json(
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

            disp_pix = page_obj.get_pixmap(dpi=150)
            page_img = Image.frombytes("RGB", [disp_pix.width, disp_pix.height], disp_pix.samples)
            st.image(page_img, caption=f"{chosen_paper} — Page {curr_page_now}", width="stretch")

            fast_pix = page_obj.get_pixmap(dpi=115)
            gemini_page_img = Image.frombytes("RGB", [fast_pix.width, fast_pix.height], fast_pix.samples)

        with right_col:
            st.markdown(f"#### ⚡ Gemini Breakdown for Q.{q_num_now}")
            official_entry = parsed_key_map.get(q_num_now)
            official_ans = official_entry["key"] if official_entry else ""
            official_display = get_key_display(parsed_key_map, q_num_now)

            if official_display:
                st.info(f"🔑 Answer Key for **Q.{q_num_now}**: **`{official_display}`**")
            else:
                st.caption(f"No answer key entry found for Q.{q_num_now}.")

            st.caption(f"🖼️ Solving directly from PDF Page {curr_page_now} image for **Q.{q_num_now}**.")

            q_text_input = st.text_area(
                "Optional extra note / pasted question:",
                height=75,
                placeholder=f"Leave blank — app solves Q.{q_num_now} from Page {curr_page_now}...",
                key="txt_q_prompt",
            )

            act_c1, act_c2 = st.columns(2)
            with act_c1:
                solve_clicked = st.button(
                    f"🚀 Solve Q.{q_num_now}",
                    type="primary",
                    width="stretch",
                    key="btn_solve_q",
                )
            with act_c2:
                advance_clicked = st.button(
                    f"⏭️ Advance to Q.{q_num_now + 1}",
                    width="stretch",
                    key="btn_advance_q",
                )

            doubt_input = st.text_area(
                f"❓ Ask a Doubt on Q.{q_num_now}:",
                height=75,
                placeholder=f"Ask why an option is wrong, clarify a formula, or ask a follow-up on Q.{q_num_now}...",
                key="txt_q_doubt",
            )
            ask_doubt_clicked = st.button(
                f"💬 Ask Doubt on Q.{q_num_now}",
                width="stretch",
                key="btn_ask_doubt",
            )

            if advance_clicked:
                next_q = q_num_now + 1
                next_page, matched = find_page_for_question(
                    pdf_bytes,
                    next_q,
                    curr_page_now,
                    total_pages_now,
                )
                p_meta["last_q_num"] = next_q
                p_meta["current_page"] = next_page
                st.session_state.q_text_match_status[f"{chosen_paper}_{next_q}"] = matched
                paper_state_sha = save_gh_json(
                    GITHUB_TOKEN,
                    GITHUB_REPO,
                    GITHUB_BRANCH,
                    PAPER_STATE_PATH,
                    paper_state,
                    paper_state_sha,
                    f"Advance {chosen_paper} to Q.{next_q} (Page {next_page})",
                )
                st.rerun()

            if solve_clicked:
                if not GEMINI_API_KEY:
                    st.error("GEMINI_API_KEY is missing in secrets.")
                else:
                    key_line = (
                        f"Official key for Q.{q_num_now}: `{official_display}`. "
                        "Verify MSQ options (`B;C`) or NAT range (`0.69 to 0.71`) and state MATCH or DIFFER."
                        if official_display
                        else "No official key provided."
                    )
                    system_instruction = (
                        f"Concise GATE tutor. Look at the PDF page image and solve ONLY Question {q_num_now} "
                        "(ignore other questions on the same page). Use short bullets under:\n"
                        "### 1. Logic\n### 2. Formula\n### 3. Answer\n### 4. Key Check\n"
                        + key_line
                    )
                    base_instruction = (
                        q_text_input.strip()
                        if q_text_input.strip()
                        else f"Solve ONLY Question {q_num_now} from Page {curr_page_now} concisely."
                    )
                    contents = [base_instruction, gemini_page_img]

                    try:
                        with st.spinner(f"Gemini is solving Q.{q_num_now}..."):
                            client = genai.Client(api_key=GEMINI_API_KEY)
                            fallback = (
                                "gemini-3.5-flash"
                                if model_name == "gemini-3.5-flash-lite"
                                else "gemini-3.5-flash-lite"
                            )
                            resp = generate_with_fallback(
                                client,
                                primary_model=model_name,
                                contents=contents,
                                config=types.GenerateContentConfig(
                                    system_instruction=system_instruction
                                ),
                                fallback_model=fallback,
                            )
                            answer_md = resp.text or "No response returned."

                        tracker_data[solver_day]["pyq_solved_count"] = today_solved + 1
                        if tracker_data[solver_day]["pyq_solved_count"] >= target_qs:
                            tracker_data[solver_day]["gate_pyq"] = True
                        tracker_sha = save_gh_json(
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
                                "prompt": base_instruction,
                                "solution": answer_md,
                            },
                        )
                        pyq_logs_sha = save_gh_json(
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

            if ask_doubt_clicked:
                if not GEMINI_API_KEY:
                    st.error("GEMINI_API_KEY is missing in secrets.")
                elif not doubt_input.strip():
                    st.warning("Type your doubt in the 'Ask a Doubt' box first.")
                else:
                    prev_sol_context = ""
                    for entry in pyq_logs:
                        if entry.get("q_num") == q_num_now and entry.get("paper") == chosen_paper:
                            prev_sol_context = f"\nPrevious breakdown for Q.{q_num_now}:\n{entry.get('solution', '')}\n"
                            break

                    doubt_system = (
                        f"Concise GATE tutor answering a student's doubt on Question {q_num_now} from Page {curr_page_now}. "
                        "Reference the PDF page image directly and answer the doubt clearly with short bullets."
                    )
                    doubt_prompt = (
                        f"Student doubt on Q.{q_num_now}: {doubt_input.strip()}\n"
                        f"{prev_sol_context}"
                        f"{f'Official Key: {official_display}' if official_display else ''}"
                    )
                    try:
                        with st.spinner(f"Answering your doubt on Q.{q_num_now}..."):
                            client = genai.Client(api_key=GEMINI_API_KEY)
                            fallback = (
                                "gemini-3.5-flash"
                                if model_name == "gemini-3.5-flash-lite"
                                else "gemini-3.5-flash-lite"
                            )
                            resp = generate_with_fallback(
                                client,
                                primary_model=model_name,
                                contents=[doubt_prompt, gemini_page_img],
                                config=types.GenerateContentConfig(
                                    system_instruction=doubt_system
                                ),
                                fallback_model=fallback,
                            )
                            doubt_ans = resp.text or "No response returned."

                        pyq_logs.insert(
                            0,
                            {
                                "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M"),
                                "day": solver_day,
                                "paper": chosen_paper,
                                "page": curr_page_now,
                                "q_num": q_num_now,
                                "official_key": official_display or official_ans or "",
                                "prompt": f"Doubt: {doubt_input.strip()}",
                                "solution": f"### Doubt Clarification (Q.{q_num_now})\n**Question:** {doubt_input.strip()}\n\n{doubt_ans}",
                            },
                        )
                        pyq_logs_sha = save_gh_json(
                            GITHUB_TOKEN,
                            GITHUB_REPO,
                            GITHUB_BRANCH,
                            PYQ_LOG_PATH,
                            pyq_logs,
                            pyq_logs_sha,
                            f"Log {solver_day} Q.{q_num_now} doubt clarification",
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
                    st.markdown(format_formulas_readable(item["solution"]))
                    if st.button("📌 Copy Formula to Vault", key=f"copy_f_{idx}"):
                        day_digits = int(item["day"].split()[-1])
                        only_formula = extract_formula_section(item["solution"])
                        save_formula_entry_gh(
                            GITHUB_TOKEN,
                            GITHUB_REPO,
                            GITHUB_BRANCH,
                            day_num=day_digits,
                            entry_date=date.today(),
                            subject=f"PYQ Q.{item['q_num']} ({item['paper']}) Formula",
                            text=only_formula,
                            auto_render_formula_image=True,
                            source_type="gemini",
                        )
                        st.success("Saved Gemini Formula section & formula card image to Formula Vault!")

# ==========================================
# SECTION 3: FORMULA VAULT & CONSOLIDATED PDF
# ==========================================
elif nav_page == "📐 Formula Vault & PDF":
    st.subheader("End-of-Day Formula Sheet Uploader & Two Consolidated PDFs")

    left_f, right_f = st.columns([1, 1.3])

    with left_f:
        st.markdown("### 1️⃣ Upload Scanned / End-of-Day Formula Sheet")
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
            placeholder="Write formulas with units/symbols (e.g., Flux J = -D dC/dx [mol/m^2.s])...",
            key="f_notes",
        )
        add_formula_pic = st.checkbox(
            "Include visual formula card picture in vault",
            value=True,
            key="chk_formula_pic",
        )
        f_files = st.file_uploader(
            "Upload Scanned Formula Sheet Photos or PDF (PNG, JPG, PDF):",
            type=["png", "jpg", "jpeg", "pdf"],
            accept_multiple_files=True,
            key="end_of_day_formulas",
        )

        if st.button("💾 Save Scanned Formula Sheet", type="primary", key="btn_save_formula"):
            if not f_notes.strip() and not f_files:
                st.warning("Upload at least one image/PDF or type some notes before saving.")
            else:
                try:
                    with st.spinner("Saving scanned formula sheet..."):
                        save_formula_entry_gh(
                            GITHUB_TOKEN,
                            GITHUB_REPO,
                            GITHUB_BRANCH,
                            day_num=f_day_num,
                            entry_date=f_date,
                            subject=f_subject,
                            text=f_notes,
                            uploaded_files=f_files,
                            auto_render_formula_image=bool(add_formula_pic and f_notes.strip()),
                            source_type="scanned",
                        )
                        day_key = f"Day {f_day_num}"
                        if day_key in tracker_data:
                            tracker_data[day_key]["gate_revision"] = True
                            tracker_sha = save_gh_json(
                                GITHUB_TOKEN,
                                GITHUB_REPO,
                                GITHUB_BRANCH,
                                TRACKER_PATH,
                                tracker_data,
                                tracker_sha,
                                f"Mark formula sheet done for {day_key}",
                            )
                    st.success(f"Saved Scanned Formula Sheet for Day {f_day_num} ({f_date})!")
                    st.rerun()
                except Exception as e:
                    st.error(f"Upload error: {e}")

    with right_f:
        st.markdown("### 2️⃣ Two Separate Consolidated PDFs (Day X to Day Y)")
        r1, r2 = st.columns(2)
        with r1:
            start_day = st.number_input("From Day:", min_value=1, max_value=25, value=1, key="start_day_num")
        with r2:
            end_day = st.number_input("To Day:", min_value=1, max_value=25, value=25, key="end_day_num")

        if start_day > end_day:
            st.error("'From Day' cannot be greater than 'To Day'.")
        else:
            try:
                gemini_pdf_bytes, gemini_entries = build_consolidated_pdf_gh(
                    GITHUB_TOKEN, GITHUB_REPO, GITHUB_BRANCH, start_day, end_day, source_type="gemini"
                )
                scanned_pdf_bytes, scanned_entries = build_consolidated_pdf_gh(
                    GITHUB_TOKEN, GITHUB_REPO, GITHUB_BRANCH, start_day, end_day, source_type="scanned"
                )

                pdf_col1, pdf_col2 = st.columns(2)

                with pdf_col1:
                    with st.container(border=True):
                        st.markdown("#### 🤖 Gemini Formulas PDF")
                        if gemini_pdf_bytes:
                            st.success(
                                f"**{len(gemini_entries)}** Gemini formula sheet(s) (Day {start_day}–Day {end_day})."
                            )
                            st.download_button(
                                label=f"⬇️ Download Gemini PDF (Day {start_day}–{end_day})",
                                data=gemini_pdf_bytes,
                                file_name=f"GATE_Gemini_Formulas_Day{start_day}_to_Day{end_day}.pdf",
                                mime="application/pdf",
                                type="primary",
                                width="stretch",
                                key="dl_gemini_formula_pdf",
                            )
                        else:
                            st.info(f"No Gemini formulas saved for Day {start_day}–Day {end_day}.")

                with pdf_col2:
                    with st.container(border=True):
                        st.markdown("#### 📷 Scanned Formulas PDF")
                        if scanned_pdf_bytes:
                            st.success(
                                f"**{len(scanned_entries)}** scanned formula sheet(s) (Day {start_day}–Day {end_day})."
                            )
                            st.download_button(
                                label=f"⬇️ Download Scanned PDF (Day {start_day}–{end_day})",
                                data=scanned_pdf_bytes,
                                file_name=f"GATE_Scanned_Formulas_Day{start_day}_to_Day{end_day}.pdf",
                                mime="application/pdf",
                                type="primary",
                                width="stretch",
                                key="dl_scanned_formula_pdf",
                            )
                        else:
                            st.info(f"No scanned formulas saved for Day {start_day}–Day {end_day}.")

                preview_choice = st.radio(
                    "Preview Consolidated PDF:",
                    ["Gemini Formulas PDF", "Scanned Formulas PDF"],
                    horizontal=True,
                    key="formula_pdf_preview_choice",
                )
                active_preview_pdf = (
                    gemini_pdf_bytes if preview_choice == "Gemini Formulas PDF" else scanned_pdf_bytes
                )

                if active_preview_pdf:
                    st.markdown(f"#### 📖 {preview_choice} Preview:")
                    preview_doc = fitz.open(stream=active_preview_pdf, filetype="pdf")
                    for p_idx, page in enumerate(preview_doc):
                        pix = page.get_pixmap(dpi=140)
                        img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
                        st.image(img, caption=f"Page {p_idx + 1} of {len(preview_doc)}", width="stretch")

            except Exception as e:
                st.error(f"Error building consolidated PDFs: {e}")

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
                        fallback = (
                            "gemini-3.5-flash"
                            if model_name == "gemini-3.5-flash-lite"
                            else "gemini-3.5-flash-lite"
                        )
                        resp = generate_with_fallback(
                            client,
                            primary_model=model_name,
                            contents=dish_prompt,
                            config=types.GenerateContentConfig(
                                response_mime_type="application/json"
                            ),
                            fallback_model=fallback,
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
                        fallback = (
                            "gemini-3.5-flash"
                            if model_name == "gemini-3.5-flash-lite"
                            else "gemini-3.5-flash-lite"
                        )
                        resp = generate_with_fallback(
                            client,
                            primary_model=model_name,
                            contents=recipe_prompt,
                            fallback_model=fallback,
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
