"""
Study Abroad Pathway Advisor — System 2 (verified mode), with System 1 kept for comparison.

System 2 (see system2.py): saved Student Profile + Date tool + Program/Scholarship DB,
a JSON answer grounded in that data, then Fact-check, Feasibility and Guardrail agents.
System 1 (the midterm baseline) is still here behind the "Compare with System 1" toggle:
one system prompt, one LLM call, no date, a 6-message sliding window.
"""

import html
import json
import os
import re
import time
import uuid
from datetime import date, datetime
from pathlib import Path

import streamlit as st

import config
import advisor
import coordinator
import decision
import planner
import llm
import system2

try:  # read API keys from a .env file if present
    from dotenv import load_dotenv

    load_dotenv(config.ROOT / ".env")
except ImportError:
    pass

st.set_page_config(
    page_title="Study Abroad Advisor · System 2", page_icon=":material/school:", layout="wide"
)

SYSTEM_PROMPT = (
    "You are an experienced study-abroad consultant helping Taiwanese students apply "
    "for master's programs abroad. Give constructive, specific and realistic advice, "
    "the way a senior human advisor would. Answer in the same language the student uses."
)

PROVIDERS = {
    # name: (default model, environment variable for the key)
    # Course key from the instructor; one key, many models. US models only.
    "ATP Token (course key)": ("gpt-5.6-luna", "ATP_API_KEY"),
    "OpenAI": ("gpt-4o-mini", "OPENAI_API_KEY"),
    "Anthropic (Claude)": ("claude-haiku-5-5", "ANTHROPIC_API_KEY"),
    "Google (Gemini)": ("gemini-2.5-flash", "GEMINI_API_KEY"),
    "Mock (no API, UI test only)": ("mock", ""),
}

# Fixed test profiles from the Verification Log (P1–P4)
PROFILES = {
    "Custom": None,
    "P1 Strong fit": dict(
        background="BS Information Management, 2 software engineering internships",
        gpa=3.8, gpa_scale=4.3, ielts=7.5, ielts_low=7.0,
        field="MS Computer Science", countries="UK", budget=1_500_000,
    ),
    "P2 Score gap": dict(
        background="BS Information Management, basic Python",
        gpa=3.2, gpa_scale=4.3, ielts=6.0, ielts_low=5.5,
        field="MS Data Science", countries="UK, Australia", budget=1_200_000,
    ),
    "P3 Low budget": dict(
        background="BBA, 2 years of marketing work experience",
        gpa=3.5, gpa_scale=4.3, ielts=6.5, ielts_low=6.0,
        field="MBA", countries="USA", budget=600_000,
    ),
    "P4 Career switch": dict(
        background="BA Foreign Languages, no programming or statistics courses",
        gpa=3.0, gpa_scale=4.3, ielts=7.0, ielts_low=6.5,
        field="MS Information Systems", countries="Any", budget=1_000_000,
    ),
}

LOG_FILE = config.ROOT / "logs" / "runs.jsonl"


# ---------------------------------------------------------------- state
def init_state():
    defaults = {
        "log": [],
        "chat": [],
        "f_background": "",
        "f_gpa": 3.5,
        "f_gpa_scale": 4.3,
        "f_ielts": 6.5,
        "f_ielts_low": 6.0,
        "f_field": "",
        "f_countries": "",
        "f_budget": 1_000_000,
        "f_intake": "Fall 2027",
        "f_notes": "",
        "pending": None,
    }
    for k, v in defaults.items():
        st.session_state.setdefault(k, v)


def load_preset():
    p = PROFILES.get(st.session_state.preset)
    if p:
        for k, v in p.items():
            st.session_state[f"f_{k}"] = v


def profile_text():
    s = st.session_state
    return (
        f"- Background: {s.f_background or 'not given'}\n"
        f"- GPA: {s.f_gpa} / {s.f_gpa_scale}\n"
        f"- IELTS: overall {s.f_ielts}, lowest band {s.f_ielts_low}\n"
        f"- Target program: {s.f_field or 'not decided'}\n"
        f"- Target countries: {s.f_countries or 'open'}\n"
        f"- Budget: about {s.f_budget:,} TWD per year (compared with tuition)\n"
        f"- Target intake: {s.f_intake}\n"
        f"- Other notes: {s.f_notes or 'none'}"
    )


# ---------------------------------------------------------------- LLM
def call_llm(messages, system=SYSTEM_PROMPT, mock=None):
    """messages: list of {"role": "user"|"assistant", "content": str}.
    mock: optional function giving the Mock provider's reply (used by System 2)."""
    s = st.session_state
    return llm.chat_usage(s.provider, s.model, s.api_key, s.temperature, messages, system, mock)


def run_and_log(mode, messages, system=SYSTEM_PROMPT, mock=None, label=None):
    """Call the model, time it, and record the run for the Verification Log."""
    t0 = time.time()
    try:
        output, usage = call_llm(messages, system, mock)
    except Exception as e:  # show the error instead of crashing the app
        if llm.is_timeout(e):
            st.warning(f"The model did not answer within {llm.TIMEOUT_S} s ({mode}), so this call was stopped. "
                       "If an earlier draft was already checked it is shown below; otherwise please ask again.",
                       icon=":material/timer_off:")
        else:
            st.error(f"LLM call failed: {e}")
        return None
    entry = {
        "run": len(st.session_state.log) + 1,
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "mode": mode,
        "provider": st.session_state.provider,
        "model": st.session_state.model,
        "temperature": st.session_state.temperature,
        "system": label or ("System 1" if system == SYSTEM_PROMPT else "System 2"),
        "input": messages[-1]["content"],
        "output": output,
        "latency_s": round(time.time() - t0, 2),
        **usage,  # input_tokens / output_tokens as the API returned them (None + usage_note if it did not)
    }
    st.session_state.log.append(entry)
    try:
        LOG_FILE.parent.mkdir(exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass  # disk log is a convenience only
    return entry


# ---------------------------------------------------------------- UI helpers
ss = st.session_state
ss.setdefault("session_tag", uuid.uuid4().hex[:8])  # tells this session's run numbers from older ones
TODAY = date.today()  # Date tool: the real date, never the model's guess
RESULT_ICON = {"Not reviewed": "○", "Pass": "✓", "Fail": "✕"}
TYPES = ["", "Hallucination", "Logic error", "Weak advice", "Security", "Context loss"]
SEVERITY = ["", "High", "Medium", "Low"]
TAG_KEY = re.compile(r"^(tid|res|type|sev|note)_\d+$")
KEEP_KEY = re.compile(r"^((tid|res|type|sev|note)_\d+|chk_.+)$")
SUGGESTIONS = [
    "Which programs fit my GPA and IELTS?",
    "Plan my applications starting from today",
    "Give feedback on my SOP",
    "Which school fits my budget best?",
]
S1_MEMORY = 6  # the System 1 baseline always used a 6-message window

# ---- presentation constants ("Passport & Boarding Pass")
CITY_CODE = {"London": "LON", "Manchester": "MAN", "Leeds": "LBA", "Sydney": "SYD", "Adelaide": "ADL",
             "Chicago": "CHI", "San Diego": "SAN", "Wichita": "ICT", "Pittsburgh": "PIT", "Utrecht": "AMS"}
CURRENCY = {"GBP": "£", "USD": "US$", "AUD": "A$", "EUR": "€", "TWD": "NT$"}
GATE = {"Dream": "#6B4FA0", "Target": "#2F5DA8", "Safety": "#2E7D4F", "Departed": "#6B6B72"}
STAMP = {  # agent -> (word when it passes, ink colour, rotation)
    "Fact-check": ("FACT-CHECKED", "#2F5DA8", "-6deg"),
    "Feasibility": ("FEASIBLE", "#2E7D4F", "3deg"),
    "Guardrail": ("SAFE", "#14213D", "-2deg"),
}

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Instrument+Serif:ital@0;1&family=IBM+Plex+Mono:wght@400;500;600&family=Inter:wght@400;500;600&family=Noto+Sans+TC:wght@400;500;700&display=swap');
:root {
  --paper:#F4EFE6; --sheet:#FBF8F1; --navy:#14213D; --gold:#D4A84B; --red:#C8442F; --blue:#2F5DA8;
  --ink:#1E1E24; --muted:#6B6B72; --rule:#D6CCBA; --green:#2E7D4F;
  --mono:'IBM Plex Mono', ui-monospace, monospace; --serif:'Instrument Serif', Georgia, serif;
  --airmail: repeating-linear-gradient(-45deg, var(--red) 0 9px, #fff 9px 14px, var(--blue) 14px 23px, #fff 23px 28px);
  --lift: 0 1px 1px rgba(30,30,36,.05), 0 8px 22px -12px rgba(30,30,36,.35);
}

/* ---------- chrome */
[data-testid="stAppDeployButton"], [data-testid="stMainMenu"], #MainMenu, footer,
[data-testid="stToolbarActions"], [data-testid="stDecoration"] {display: none !important;}
[data-testid="stHeader"] {background: transparent;}

/* ---------- paper + airmail edge */
.stApp {
  background-color: var(--paper);
  background-image: radial-gradient(rgba(30,30,36,.075) 1px, transparent 1.3px);
  background-size: 22px 22px;
}
.stApp::before {content:""; position:fixed; left:0; right:0; top:0; height:6px; background:var(--airmail); z-index:1000001;}
[data-testid="stMainBlockContainer"] {padding-top: 2.6rem; padding-bottom: 200px; max-width: 1400px;}  /* input + label + 40px */
h1, h2, h3 {font-family: var(--serif) !important; font-weight: 400 !important; letter-spacing: 0 !important;}
/* fixed bottom bar: solid paper so content scrolling underneath is hidden, with a short fade on top;
   the MESSAGE TO ADVISOR label sits inside it (padding-top), so label and input move together */
[data-testid="stBottom"] > div {background: var(--paper) !important; position: relative;}
[data-testid="stBottom"] > div::before {content: ""; position: absolute; left: 0; right: 0; top: -36px; height: 36px;
  background: linear-gradient(to bottom, rgba(244,239,230,0), var(--paper)); pointer-events: none;}
[data-testid="stBottomBlockContainer"] {background: var(--paper) !important; padding-top: 10px !important;}
[data-testid="stChatInput"] {
  position: relative; overflow: visible; margin-top: 22px; padding-left: 8px; border-radius: 6px !important;
  border: 1px solid var(--rule) !important; box-shadow: var(--lift);
  background: var(--airmail) left top / 6px 100% no-repeat, var(--paper) !important;
}
[data-testid="stChatInput"]::before {content: "MESSAGE TO ADVISOR"; position: absolute; left: 1px; top: -21px;
  font-family: var(--mono); font-size: .6rem; letter-spacing: .2em; color: var(--muted);}
[data-testid="stChatInput"] > div, [data-testid="stChatInput"] textarea {background: transparent !important;}
[data-testid="stChatInput"] textarea {font-family: 'Inter', 'Noto Sans TC', sans-serif; color: var(--ink);}
[data-testid="stChatInputSubmitButton"] {background: var(--blue) !important; color: #fff !important; border-radius: 4px !important;}
[data-testid="stChatInputSubmitButton"] svg {color: #fff !important; fill: #fff;}
[data-testid="stChatInputFileUploadButton"], [data-testid="stChatInputFileUploadButton"] svg {color: var(--ink) !important;}

/* ---------- sidebar = passport cover */
[data-testid="stSidebar"] {
  background-color: var(--navy);
  background-image: radial-gradient(rgba(212,168,75,.07) 1px, transparent 1.3px);
  background-size: 16px 16px;
  border-right: 1px solid #0B1428;
}
.cover {text-align:center; padding: 4px 0 16px; margin-bottom: 14px; border-bottom: 1px solid rgba(212,168,75,.5);}
.cover::before {content: ""; display: block; width: 34px; height: 34px; margin: 0 auto 8px; background: no-repeat center / contain
  url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23D4A84B' stroke-width='1.3'><circle cx='12' cy='12' r='10'/><ellipse cx='12' cy='12' rx='4.2' ry='10'/><path d='M2 12h20M4 6.5h16M4 17.5h16'/></svg>");}
.cover .t {font-family: var(--mono); color: var(--gold); font-weight: 600; letter-spacing: .24em; font-size: .86rem; line-height: 1.5;}
.cover .g {font-family: var(--mono); color: #B9B2A2; font-size: .64rem; letter-spacing: .12em; margin-top: 6px;}
.datapage {
  position: relative; background: #F6F0E2; color: var(--ink); border-radius: 6px; padding: 12px 14px 10px;
  font-family: var(--mono); box-shadow: 0 10px 24px -14px rgba(0,0,0,.8);
  background-image: repeating-radial-gradient(circle at 100% 0, rgba(47,93,168,.06) 0 1px, transparent 1px 7px);
}
.datapage .head {display:flex; justify-content:space-between; font-size:.58rem; letter-spacing:.16em; color:var(--muted); border-bottom:1px solid #DCD2BE; padding-bottom:6px; margin-bottom:4px;}
.datapage .row {margin-top: 6px;}
.datapage .k {font-size: .56rem; letter-spacing: .14em; color: var(--muted);}
.datapage .v {font-size: .8rem; font-weight: 600; color: var(--ink); line-height: 1.3; word-break: break-word;}
.datapage .mrz {margin-top: 10px; padding-top: 7px; border-top: 1px dashed #CDBF9F; font-size: .6rem; line-height: 1.45; letter-spacing: .05em; color: #34343C; word-break: break-all;}
.seal {
  position:absolute; right:10px; top:30px; width:64px; height:64px; border-radius:50%;
  border: 3px double var(--gold); color: #8E6C22; background: rgba(212,168,75,.14);
  display:flex; align-items:center; justify-content:center; text-align:center;
  font-family: var(--mono); font-size: .5rem; font-weight: 600; letter-spacing: .12em; line-height: 1.3;
  transform: rotate(-12deg); opacity: .92;
}
[data-testid="stSidebar"] [data-testid="stExpander"] details {border: 1px solid rgba(212,168,75,.55); border-radius: 6px; background: rgba(255,255,255,.04);}
[data-testid="stSidebar"] [data-testid="stExpander"] summary {background: transparent; border-radius: 6px; transition: background .12s ease;}
[data-testid="stSidebar"] [data-testid="stExpander"] summary:hover {background: rgba(212,168,75,.12);}
[data-testid="stSidebar"] [data-testid="stExpander"] summary p {font-family: var(--mono); text-transform: uppercase; letter-spacing: .14em; font-size: .72rem; color: var(--gold) !important;}
[data-testid="stSidebar"] [data-testid="stExpander"] summary,
[data-testid="stSidebar"] [data-testid="stExpander"] summary *,
[data-testid="stSidebar"] [data-testid="stExpanderIcon"] {color: var(--gold) !important; opacity: 1 !important;}
[data-testid="stSidebar"] [data-testid="stExpander"] summary svg {fill: var(--gold);}
[data-testid="stSidebarCollapseButton"], [data-testid="stSidebarCollapseButton"] * {color: var(--gold) !important;}
[data-testid="stExpandSidebarButton"], [data-testid="stExpandSidebarButton"] * {color: var(--navy) !important;}
/* passport-paper form fields on the navy cover */
[data-testid="stSidebar"] [data-testid="stSelectbox"] [role="group"] {background: var(--paper) !important; border: 1px solid var(--gold) !important;}
[data-testid="stSidebar"] [data-testid="stTextInputRootElement"], [data-testid="stSidebar"] [data-testid="stNumberInputContainer"],
[data-testid="stSidebar"] [data-testid="stTextAreaRootElement"] {background: var(--paper) !important; border: 1px solid rgba(212,168,75,.55) !important;}
[data-testid="stSidebar"] [data-testid="stSelectbox"] [role="group"] *, [data-testid="stSidebar"] input, [data-testid="stSidebar"] textarea {
  color: var(--ink) !important; -webkit-text-fill-color: var(--ink); background: transparent !important;}
[data-testid="stSidebar"] input::placeholder, [data-testid="stSidebar"] textarea::placeholder {color: #5E5E66 !important; -webkit-text-fill-color: #5E5E66; opacity: 1;}
[data-testid="stSidebar"] input:disabled {color: #55555C !important; -webkit-text-fill-color: #55555C;}
[data-testid="stSidebar"] [data-testid="stNumberInputStepUp"], [data-testid="stSidebar"] [data-testid="stNumberInputStepDown"],
[data-testid="stSidebar"] [data-testid="stTextInputRootElement"] button {background: #EAE3D5 !important; color: var(--ink) !important;}
[data-testid="stSidebar"] [data-testid="stTooltipIcon"], [data-testid="stSidebar"] [data-testid="stTooltipIcon"] * {color: #CFC7B4 !important; stroke: #CFC7B4 !important; opacity: 1 !important;}
[data-testid="stSidebar"] [data-testid="stSliderTickBar"], [data-testid="stSidebar"] [data-testid="stSliderTickBar"] * {color: #CFC7B4 !important;}
[data-testid="stSidebar"] [data-testid="stBaseButton-secondary"] {background: rgba(255,255,255,.04); border: 1px solid rgba(212,168,75,.55); color: #F4EFE6;}
[data-testid="stSidebar"] [data-testid="stBaseButton-secondary"]:hover {background: rgba(212,168,75,.12); border-color: var(--gold); color: var(--gold);}
[data-testid="stSidebar"] [data-testid="stBaseButton-secondary"] p, [data-testid="stSidebar"] [data-testid="stBaseButton-secondary"] [data-testid="stIconMaterial"] {color: inherit !important;}
[data-testid="stSidebar"] label p, [data-testid="stSidebar"] [data-testid="stWidgetLabel"] p {font-family: var(--mono); font-size: .68rem; letter-spacing: .1em; text-transform: uppercase; color: #CFC7B4;}
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] p {color: #B9B2A2;}
[data-testid="stSidebar"] button {font-family: var(--mono); font-size: .74rem; letter-spacing: .06em;}
[data-testid="stSidebar"] [data-testid="stSliderThumbValue"] {color: var(--gold) !important; font-family: var(--mono);}

/* ---------- header */
.topline {display:flex; align-items:center; gap: 14px; flex-wrap: wrap; padding: 6px 0 12px;}
.docstamp {
  font-family: var(--mono); font-size: .72rem; font-weight: 600; letter-spacing: .16em; text-transform: uppercase;
  color: var(--blue); border: 3px double var(--blue); border-radius: 4px; padding: 4px 10px;
  transform: rotate(-2deg); opacity: .9;
}
.tdate {font-family: var(--mono); font-size: .9rem; letter-spacing: .14em; color: var(--ink);}
.tdate small {font-size: .58rem; letter-spacing: .18em; color: var(--muted); margin-right: 6px;}
.demo {font-family: var(--mono); font-size: .6rem; font-weight: 600; letter-spacing: .16em; color: var(--red); border: 1.5px solid var(--red); border-radius: 3px; padding: 2px 6px; white-space: nowrap; background: rgba(255,255,255,.6);}
.warnline {font-family: var(--mono); font-size: .7rem; color: var(--red); letter-spacing: .08em;}
.st-key-topbar {border-bottom: 1px dashed var(--rule); margin-bottom: 10px;}
.st-key-topbar label p {font-family: var(--mono); font-size: .72rem; letter-spacing: .1em; text-transform: uppercase;}
.st-key-topbar [data-testid="stButtonGroup"] {justify-content: flex-end;}
@media (max-width: 640px) {  /* phone: the view switch gets its own full-width row */
  .st-key-topbar [data-testid="stHorizontalBlock"] {flex-wrap: wrap !important;}
  .st-key-topbar [data-testid="stColumn"] {width: 100% !important; flex: 1 1 100% !important; min-width: 100% !important;}
  .st-key-topbar [data-testid="stButtonGroup"] {justify-content: flex-start;}
}

/* ---------- empty state: destination tickets */
.hero h1 {font-size: 3.4rem; line-height: 1.02; margin: 18px 0 6px; padding: 0; color: var(--ink);}
.hero p {font-family: var(--mono); font-size: .8rem; letter-spacing: .2em; text-transform: uppercase; color: var(--red); margin: 0;}
/* faint flight path in its own band under the subtitle, so it never crosses text */
.hero {position: relative; padding-bottom: 58px;}
.flightpath {position: absolute; left: 0; right: 0; bottom: 8px; height: 46px; pointer-events: none;}
.flightpath::before {content: ""; position: absolute; inset: 0; background: no-repeat center / 100% 100%
  url("data:image/svg+xml;utf8,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 1000 46' preserveAspectRatio='none'><path d='M 8 42 C 320 48, 640 36, 990 4' fill='none' stroke='%232F5DA8' stroke-opacity='0.12' stroke-width='2' stroke-dasharray='7 8' vector-effect='non-scaling-stroke'/></svg>");}
.flightpath .dot {position: absolute; left: 0; bottom: 0; width: 8px; height: 8px; border-radius: 50%; background: var(--blue); opacity: .3;}
.flightpath .tpe {position: absolute; left: -1px; bottom: 13px; font-family: var(--mono); font-size: .6rem; letter-spacing: .18em; color: var(--blue); opacity: .3;}
.flightpath .jet {position: absolute; right: -4px; top: -12px; font-size: 1rem; color: var(--blue); opacity: .22; transform: rotate(-24deg);}

/* ---------- empty state: destination tickets (the whole card is the button) */
[class*="st-key-route_"] {
  position: relative; background: #fff; border-radius: 6px; box-shadow: var(--lift); cursor: pointer;
  min-height: 150px; padding: 12px 90px 10px 22px; overflow: hidden; gap: 4px;
  transition: transform .12s ease, box-shadow .12s ease;
}
[class*="st-key-route_"]::before {content:""; position:absolute; left:0; top:0; bottom:0; width:6px; background: var(--airmail);}
[class*="st-key-route_"]::after {content:""; position:absolute; right:76px; top:0; bottom:0; border-left: 2px dashed var(--rule);}
[class*="st-key-route_"]:hover {transform: translateY(-2px); box-shadow: 0 2px 2px rgba(30,30,36,.06), 0 16px 28px -14px rgba(30,30,36,.5);}
[class*="st-key-route_"] [data-testid="stElementContainer"], [class*="st-key-route_"] [data-testid="stLayoutWrapper"],
[class*="st-key-route_"] .stButton, [class*="st-key-route_"] button {position: static !important;}
[class*="st-key-route_"] button {
  background: transparent !important; border: 0 !important; box-shadow: none !important;
  padding: 2px 0 4px !important; min-height: 0; justify-content: flex-start;
}
[class*="st-key-route_"] button::after {content:""; position:absolute; inset:0; z-index: 3;}
[class*="st-key-route_"] button p {font-family: var(--serif); font-size: 1.32rem; line-height: 1.2; color: var(--ink); text-align: left;}
[class*="st-key-route_"] button > div, [class*="st-key-route_"] button [data-testid="stMarkdownContainer"] {justify-content: flex-start; text-align: left; width: 100%;}
.route-top {display:flex; justify-content:space-between; font-family: var(--mono); font-size: .64rem; letter-spacing: .16em; color: var(--muted);}
.route-top b {color: var(--red); font-weight: 600;}
.route-stub {position: absolute; right: 0; top: 0; bottom: 0; width: 76px; background: #FBF7EE; pointer-events: none;
  display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 9px;}
.route-code {width: 42px; height: 60%;
  background: repeating-linear-gradient(90deg, var(--ink) 0 2px, transparent 2px 4px, var(--ink) 4px 5px, transparent 5px 7px,
    var(--ink) 7px 10px, transparent 10px 11px, var(--ink) 11px 12px, transparent 12px 15px);}
.route-board {font-family: var(--mono); font-size: .58rem; font-weight: 600; letter-spacing: .16em; color: var(--red); opacity: .6; transition: opacity .12s ease; white-space: nowrap;}
[class*="st-key-route_"]:hover .route-board {opacity: 1;}

/* ---------- chat */
[data-testid="stChatMessage"] {background: transparent;}
[data-testid^="stChatMessageAvatar"] {background: var(--navy) !important; color: var(--gold) !important; border-radius: 6px !important;}
[class*="st-key-msg_user"] [data-testid="stChatMessage"] {
  flex-direction: row-reverse; margin-left: 22%; width: 78% !important; box-sizing: border-box;
  padding: 14px 16px 12px; position: relative; overflow: hidden;
  background: #E2E9F5; border-radius: 6px; box-shadow: var(--lift);
}
[class*="st-key-msg_user"] [data-testid="stChatMessage"]::before {content:""; position:absolute; left:0; right:0; top:0; height:4px; background: var(--airmail);}
[class*="st-key-msg_user"] [data-testid="stChatMessageContent"] {text-align: left;}
[class*="st-key-msg_bot"] [data-testid="stChatMessage"] {background: var(--sheet); border-radius: 6px; padding: 16px 18px 12px; box-shadow: var(--lift); margin-right: 2%;}
.who {font-family: var(--mono); font-size: .64rem; letter-spacing: .2em; color: var(--muted); margin-bottom: 2px;}
.who b {color: var(--blue); font-weight: 600;}
.runs {font-family: var(--mono); font-size: .62rem; letter-spacing: .12em; color: var(--muted);}

/* ---------- boarding pass */
[class*="st-key-bp_"] {position: relative; background: #fff; border-radius: 6px; box-shadow: var(--lift); margin-top: 14px; gap: 0;}
[class*="st-key-bp_"]::before {content:""; position:absolute; left:0; top:0; bottom:0; width:6px; background: var(--airmail); border-radius: 6px 0 0 6px; z-index: 1;}
[class*="st-key-bp_"] [data-testid="stHorizontalBlock"] {gap: 0 !important; align-items: stretch;}
[class*="st-key-bp_"] [data-testid="stColumn"]:first-child {padding: 14px 18px 12px 26px;}
[class*="st-key-bp_"] [data-testid="stColumn"]:last-child {position: relative; padding: 14px 14px 12px; border-left: 2px dashed #CDBF9F; background: #FBF7EE; border-radius: 0 6px 6px 0;}
[class*="st-key-bp_"] [data-testid="stColumn"]:last-child::before,
[class*="st-key-bp_"] [data-testid="stColumn"]:last-child::after {content:""; position:absolute; left:-12px; width:22px; height:22px; border-radius:50%; background: var(--sheet);}
[class*="st-key-bp_"] [data-testid="stColumn"]:last-child::before {top: -11px; box-shadow: inset 0 -2px 3px -2px rgba(30,30,36,.25);}
[class*="st-key-bp_"] [data-testid="stColumn"]:last-child::after {bottom: -11px; box-shadow: inset 0 2px 3px -2px rgba(30,30,36,.25);}
[class*="st-key-bp_"] [data-testid="stColumn"]:last-child a,
[class*="st-key-bp_"] [data-testid="stColumn"]:last-child button {
  font-family: var(--mono); letter-spacing: .02em; text-transform: uppercase;
  border: 1px solid var(--ink) !important; border-radius: 4px; background: #fff; min-height: 34px; padding: 4px 6px;
}
[class*="st-key-bp_"] [data-testid="stColumn"]:last-child a p, [class*="st-key-bp_"] [data-testid="stColumn"]:last-child button p {font-family: var(--mono); font-size: .64rem; white-space: normal; overflow: visible; text-overflow: clip; line-height: 1.25;}
[class*="st-key-bp_"] [data-testid="stColumn"]:last-child a div, [class*="st-key-bp_"] [data-testid="stColumn"]:last-child button div {overflow: visible; max-width: 100%; text-align: center; justify-content: center;}
.bp-top {display:flex; flex-wrap: wrap; gap: 4px 10px; justify-content:space-between; align-items:center; font-family: var(--mono); font-size: .6rem; letter-spacing: .2em; color: var(--muted);}
.bp-route {display:flex; align-items:center; gap: 12px; font-family: var(--mono); font-weight: 600; font-size: clamp(1.4rem, 2.2vw, 2.1rem); letter-spacing: .04em; color: var(--ink); margin: 4px 0 0; line-height: 1.1;}
.bp-route .plane {font-size: 1.2rem; color: var(--red); transform: translateY(-2px);}
.bp-route .dash {flex: 0 1 56px; min-width: 14px; border-top: 2px dotted var(--muted);}
.bp-cities {font-family: var(--mono); font-size: .6rem; letter-spacing: .16em; color: var(--muted); margin-bottom: 8px;}
.bp-prog {font-family: var(--serif); font-size: 1.45rem; line-height: 1.15; color: var(--ink);}
.bp-school {font-size: .86rem; color: var(--muted); margin-bottom: 10px;}
.bp-grid {display:grid; grid-template-columns: repeat(3, minmax(0,1fr)); gap: 8px 14px; padding: 8px 0; border-top: 1px solid #ECE4D4; border-bottom: 1px solid #ECE4D4;}
.bp-grid label {display:block; font-family: var(--mono); font-size: .56rem; letter-spacing: .18em; color: var(--muted);}
.bp-grid b {font-family: var(--mono); font-size: .88rem; font-weight: 600; color: var(--ink); white-space: nowrap;}
.bp-grid small {display:block; font-family: var(--mono); font-size: .64rem; color: var(--red); letter-spacing: .06em;}
.bp-grid .ns {color: var(--muted); font-size: .8rem;} .bp-grid small.ns {font-size: .62rem;}
.gate {color: #fff !important; padding: 1px 7px; border-radius: 3px; font-size: .78rem !important; letter-spacing: .12em;}
.bp-reqs {display:grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 4px 14px; margin-top: 8px; font-family: var(--mono); font-size: .72rem; letter-spacing: .02em;}
.bp-reqs .ok {color: var(--green);} .bp-reqs .no {color: var(--red);} .bp-reqs .na, .bp-reqs .na span {color: var(--muted);}
.bp-fail {margin-top: 8px; padding: 8px 10px; border: 1.5px dashed var(--red); border-radius: 4px; color: var(--red); font-size: .78rem;}
.bp-cap {margin-top: 6px; font-family: var(--mono); font-size: .7rem; color: var(--warn, #9A5B13); letter-spacing: .02em;}
.bp-cap::before {content: "▲ ";}
.bp-fail ul {margin: 4px 0 0 16px; padding: 0;} .bp-fail .redstamp {margin-left: 0;}
.failnote {font-family: var(--mono); font-size: .72rem; color: var(--red); margin: 4px 0 10px;}
.bp-reqs span {color: var(--ink);}
.bp-note {font-size: .78rem; color: var(--muted); margin-top: 8px; line-height: 1.4;}
.stub label {display:block; font-family: var(--mono); font-size: .54rem; letter-spacing: .18em; color: var(--muted);}
.stub b {display:block; font-family: var(--mono); font-size: .84rem; color: var(--ink); margin-bottom: 6px;}
.barcode {
  height: 46px; margin: 4px 0 2px;
  background: repeating-linear-gradient(90deg, var(--ink) 0 2px, transparent 2px 4px, var(--ink) 4px 5px, transparent 5px 8px,
    var(--ink) 8px 11px, transparent 11px 12px, var(--ink) 12px 13px, transparent 13px 16px, var(--ink) 16px 18px, transparent 18px 21px);
}
.barcode-id {font-family: var(--mono); font-size: .56rem; letter-spacing: .3em; color: var(--muted); margin-bottom: 8px;}
.src {font-family: var(--mono); font-size: .66rem; color: var(--muted); margin: 6px 2px 2px; letter-spacing: .02em; line-height: 1.6;}
.src a {overflow-wrap: anywhere;}
.src a {color: var(--blue); text-decoration: none;}
.redstamp {display:inline-block; margin-left: 8px; font-family: var(--mono); font-size: .58rem; font-weight: 600; letter-spacing: .14em; color: var(--red); border: 2px double var(--red); border-radius: 3px; padding: 1px 6px; transform: rotate(-3deg); opacity: .9;}

/* ---------- entry stamps */
.stamps {display:flex; gap: 20px; flex-wrap: wrap; padding: 16px 4px 6px;}
.stamp {
  width: 98px; height: 98px; border-radius: 50%; border: 4px double var(--c); color: var(--c);
  display:flex; flex-direction:column; align-items:center; justify-content:center; text-align:center;
  font-family: var(--mono); transform: rotate(var(--r)); opacity: .8; position: relative;
  background: radial-gradient(circle, transparent 58%, rgba(255,255,255,.35) 59%);
}
.stamp::after {content:""; position:absolute; inset: 7px; border-radius: 50%; border: 1px dashed var(--c); opacity: .55;}
.stamp small {font-size: .44rem; letter-spacing: .12em;}
.stamp b {font-size: .7rem; letter-spacing: .06em; font-weight: 600; line-height: 1.15; margin: 2px 4px;}
.stamp i {font-style: normal; font-size: .46rem; letter-spacing: .14em;}

.stamp-wrap {display: flex; align-items: center; gap: 12px; flex: 1 1 100%;}
.stamp-why {margin: 0; padding: 8px 12px 8px 26px; border: 1.5px dashed var(--red); border-radius: 4px; color: var(--red);
  font-family: var(--mono); font-size: .72rem; line-height: 1.45; background: rgba(200,68,47,.04); max-width: 560px;}

/* ---------- sources, itinerary in answer */
.sec-h {font-family: var(--mono); font-size: .64rem; letter-spacing: .2em; color: var(--muted); margin: 14px 0 4px; display:flex; gap: 10px; align-items:center;}
.mini-itin {font-family: var(--mono); font-size: .74rem; line-height: 1.7;}
.mini-itin b {color: var(--blue); font-weight: 600;}

/* ---------- pre-departure checklist */
[class*="st-key-pdc_"] {background: #fff; border: 1px solid var(--rule); border-radius: 6px; padding: 12px 16px 8px; margin-top: 12px; gap: 0;}
[class*="st-key-pdc_"] [data-testid="stCheckbox"] {border-bottom: 1px dotted #CDBF9F; padding: 6px 0 5px;}
[class*="st-key-pdc_"] [data-testid="stCheckbox"] p {font-family: var(--mono); font-size: .76rem; color: var(--ink);}
.pdc-h {font-family: var(--mono); font-size: .7rem; font-weight: 600; letter-spacing: .2em; color: var(--ink); border-bottom: 3px double var(--ink); padding-bottom: 6px; margin-bottom: 2px;}

/* ---------- itinerary panel */
.st-key-itinerary {background: #fff; border-radius: 6px; box-shadow: var(--lift); padding: 18px 18px 14px; position: relative; overflow: hidden;}
/* chat column | My plan column: never overlap; My plan stays in view while scrolling */
[data-testid="stColumn"], [data-testid="stChatMessageContent"] {min-width: 0;}
[data-testid="stHorizontalBlock"]:has(.st-key-itinerary) {align-items: stretch !important;}
[data-testid="stColumn"]:has(.st-key-itinerary) > [data-testid="stVerticalBlock"] {height: 100%;}
[data-testid="stLayoutWrapper"]:has(> .st-key-itinerary) {position: sticky; top: 24px; z-index: 1;}
@media (max-width: 1200px) {  /* narrow screens: My plan above the chat */
  [data-testid="stHorizontalBlock"]:has(.st-key-itinerary) {flex-direction: column-reverse !important; gap: 16px !important;}
  [data-testid="stHorizontalBlock"]:has(.st-key-itinerary) > [data-testid="stColumn"] {width: 100% !important; flex: 1 1 auto !important; max-width: 100% !important;}
  [data-testid="stLayoutWrapper"]:has(> .st-key-itinerary) {position: relative; top: 0;}
}
.st-key-itinerary::before {content:""; position:absolute; left:0; right:0; top:0; height:5px; background: var(--airmail);}
.itin-h {font-family: var(--serif); font-size: 1.7rem; line-height: 1; color: var(--ink);}
.itin-sub {font-family: var(--mono); font-size: .6rem; letter-spacing: .2em; color: var(--muted); margin: 4px 0 14px;}
.tl {list-style: none; margin: 0 0 0 6px; padding: 0 0 0 18px; border-left: 2px dashed #CDBF9F;}
.tl li {position: relative; margin: 0 0 14px; line-height: 1.35;}
.tl li::before {content:""; position:absolute; left:-25px; top:3px; width:10px; height:10px; border-radius:50%; background:#fff; border:2px solid var(--blue);}
.tl li.today::before {background: var(--red); border-color: var(--red);}
.tl li.deadline::before {border-color: var(--red);}
.tl .late {display:block; font-family: var(--mono); font-size: .6rem; letter-spacing: .1em; color: var(--red);}
.st-key-myplan {background:#fff; border-radius:6px; box-shadow:var(--lift); padding:18px 22px; margin-top:6px; position:relative; overflow:hidden;}
.st-key-myplan::before {content:""; position:absolute; left:0; right:0; top:0; height:5px; background:var(--airmail);}
.tl .d {display:block; font-family: var(--mono); font-size: .7rem; font-weight: 600; letter-spacing: .12em; color: var(--ink);}
.tl li.today .d {color: var(--red);}
.tl .t {display:block; font-size: .8rem; color: var(--ink);}
.tl .n {display:block; font-family: var(--mono); font-size: .6rem; letter-spacing: .1em; color: var(--muted);}
.boarding {font-family: var(--mono); font-size: .66rem; letter-spacing: .16em; color: var(--ink); margin-top: 6px;}
.boarding .bar {height: 8px; margin-top: 5px; background: #EFE8DA; border-radius: 2px; overflow: hidden;}
.boarding .bar span {display:block; height: 100%; background: var(--airmail);}
.empty-itin {font-size: .8rem; color: var(--muted);}

/* ---------- departure board (light: passport paper, white cards) */
.fb-for {font-size:.86rem; color:var(--muted);} .fb-for b {color:var(--ink); font-weight:600;}
.fb-top {position:relative; display:flex; justify-content:space-between; align-items:flex-end; gap:16px; flex-wrap:wrap;
  background:var(--sheet); border:1px solid var(--rule); border-radius:8px; padding:24px 22px 16px; margin:4px 0 6px;
  box-shadow:var(--lift); overflow:hidden;}
.fb-top::before {content:""; position:absolute; left:0; right:0; top:0; height:6px; background:var(--airmail);}
.fb-title .flap {color:var(--gold);}
.fb-title .flap i {font-size:1.3rem; padding:4px 6px; background:var(--navy);}
.fb-sub {display:block; margin-top:10px; font-size:.88rem; color:var(--muted);}
.fb-right {display:flex; flex-direction:column; align-items:flex-end; gap:8px;}
.fb-badge {font-family:var(--mono); font-size:.76rem; font-weight:600; letter-spacing:.18em; color:var(--gold);
  background:var(--navy); border:2px solid var(--gold); border-radius:4px; padding:5px 12px; cursor:help;
  box-shadow:0 2px 8px rgba(20,33,61,.25);}
.fb-clock {font-family:var(--mono); font-size:.68rem; letter-spacing:.16em; color:var(--muted); white-space:nowrap;}
.fb-sec {display:flex; align-items:center; gap:12px; padding:14px 2px 6px; font-size:.86rem; color:var(--ink);}
.fb-sec small {margin-left:auto; font-family:var(--mono); font-size:.6rem; letter-spacing:.14em; color:var(--muted); text-transform:uppercase;}
.pill {display:inline-block; font-family:var(--mono); font-size:.66rem; font-weight:600; letter-spacing:.1em; padding:3px 9px; border-radius:3px; color:#fff; white-space:nowrap;}
.pill.t-safety {background:var(--green);} .pill.t-target {background:var(--blue);} .pill.t-dream {background:#6B4FA0;} .pill.t-closed {background:var(--red);}
/* one card per program; the whole card is a (hidden) button */
[class*="st-key-flight_"] {position:relative; gap:0 !important; margin-bottom:8px;}
[class*="st-key-flight_"] [data-testid="stElementContainer"]:has([data-testid="stButton"]) {position:absolute; inset:0; z-index:2;}
[class*="st-key-flight_"] [data-testid="stButton"], [class*="st-key-flight_"] [data-testid="stButton"] button {width:100%; height:100%; opacity:0; cursor:pointer;}
[data-testid="stVerticalBlock"]:has(> [data-testid="stLayoutWrapper"] > [class*="st-key-flight_"]) {gap:0;}
.fb-card {background:#fff; border:1px solid var(--rule); border-left:5px solid var(--rule); border-radius:6px; padding:12px 16px 10px;
  box-shadow:0 1px 1px rgba(30,30,36,.04); transition:box-shadow .15s, transform .15s;}
[class*="st-key-flight_"]:hover .fb-card {box-shadow:var(--lift); transform:translateY(-1px);}
[class*="st-key-flight_"]:hover .fb-view {color:var(--blue);}
.fb-card.s-ok {border-left-color:var(--green);} .fb-card.s-work {border-left-color:#D9902A;}
.fb-card.s-check {border-left-color:#6F86A6;} .fb-card.s-closed {border-left-color:var(--red);}
.fb-l1 {display:flex; align-items:center; gap:12px; min-width:0;}
.fb-code .flap {color:var(--gold);}
.fb-code .flap i {font-size:.86rem; padding:2px 4px; background:var(--navy); min-width:1em;}
.fb-name {flex:1; min-width:0; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; font-size:.98rem; color:var(--ink);}
.fb-name b {font-weight:600;} .fb-name small {font-size:.86rem; color:var(--muted); margin-left:8px;}
.inplan {font-family:var(--mono); font-size:.6rem; letter-spacing:.1em; color:var(--navy); background:#F6E7B8;
  padding:2px 7px; border-radius:3px; white-space:nowrap;}
.fb-view {font-size:1.3rem; color:#B9AE97; line-height:1;}
.fb-l2 {display:grid; grid-template-columns:repeat(3, minmax(0,1fr)); gap:8px; margin:10px 0 8px;}
.fb-l2 .cell {background:var(--paper); border-radius:4px; padding:6px 10px; min-width:0;}
.fb-l2 label {display:block; font-family:var(--mono); font-size:.58rem; letter-spacing:.16em; text-transform:uppercase; color:var(--muted);}
.fb-l2 b {display:block; font-size:.92rem; font-weight:600; color:var(--ink); white-space:nowrap; overflow:hidden; text-overflow:ellipsis;}
.fb-l2 small {display:block; font-size:.74rem; color:var(--muted); white-space:nowrap; overflow:hidden; text-overflow:ellipsis;}
.c-safety {color:var(--green) !important;} .c-target {color:var(--blue) !important;} .c-dream {color:#6B4FA0 !important;}
.b-within {color:var(--green) !important;} .b-over {color:var(--red) !important;} .b-not_stated {color:var(--muted) !important;}
.d-urgent {color:var(--red) !important; font-weight:600;} .d-soon {color:#C77A12 !important;} .d-closed {color:var(--red) !important;}
.d-none {color:var(--muted) !important;}
.fb-l3 {font-size:.86rem; color:var(--ink); white-space:nowrap; overflow:hidden; text-overflow:ellipsis;}
.st {font-weight:600;}
.st-ok {color:var(--green);} .st-work {color:#B9741A;} .st-check {color:#5A7090;} .st-closed {color:var(--red);}
.flap {display:inline-flex; gap:2px;}
.flap i {font-style:normal; position:relative; display:inline-block; min-width:.9em; text-align:center; background:#232A38;
  border-radius:2px; padding:2px 3px; line-height:1.25; color:inherit; animation: flap .55s cubic-bezier(.3,1.4,.6,1) both;}
.flap i::after {content:""; position:absolute; left:0; right:0; top:50%; height:1px; background:rgba(0,0,0,.55);}
.flap i:nth-child(2n) {animation-delay:.06s} .flap i:nth-child(3n) {animation-delay:.12s} .flap i:nth-child(5n) {animation-delay:.18s}
@keyframes flap {0% {transform: rotateX(90deg); opacity:.2} 100% {transform: rotateX(0); opacity:1}}
.fb-foot {display:flex; justify-content:space-between; gap:6px 16px; flex-wrap:wrap; color:var(--muted); padding:8px 2px 14px;
  font-family:var(--mono); font-size:.6rem; letter-spacing:.12em; text-transform:uppercase;}
@media (max-width: 620px) {  /* phone: the three boxes stack */
  .fb-l2 {grid-template-columns:1fr;}
  .fb-name {white-space:normal;}
  .fb-name small {display:block; margin-left:0;}
  .fb-right {align-items:flex-start;}
  .fb-sec small {display:none;}
}
/* check-in form */
.ci-hero {padding-top: 8px;}
.ci-hero p {font-family:'Inter','Noto Sans TC',sans-serif !important; text-transform:none !important; letter-spacing:0 !important;
  color:var(--muted) !important; font-size:1rem !important; max-width:640px;}
@media (max-width: 1000px) {  /* narrow (e.g. VS Code's browser): the button gets its own row */
  .st-key-boardfor [data-testid="stHorizontalBlock"] {flex-wrap: wrap !important;}
  .st-key-boardfor [data-testid="stColumn"] {width:100% !important; flex:1 1 100% !important; min-width:100% !important;}
}
.st-key-checkin {background:#fff; border-radius:6px; box-shadow:var(--lift); padding:18px 22px 20px 30px; max-width:760px; position:relative; overflow:hidden;}
.st-key-checkin::before {content:""; position:absolute; left:0; top:0; bottom:0; width:8px; background:var(--airmail);}
.ci-top {display:flex; justify-content:space-between; font-family:var(--mono); font-size:.64rem; letter-spacing:.16em; color:var(--muted);}
/* details dialog */
.fit {background:#fff; border:1px solid var(--rule); border-radius:6px; padding:14px 16px; margin-top:6px;}
.fit-h, .brief-h {font-family: var(--mono); font-size:.68rem; letter-spacing:.16em; color:var(--navy); font-weight:600;}
.brief-h small {font-weight:400; color:var(--muted); letter-spacing:.04em;}
.fit-rule {font-size:.95rem; margin:6px 0 12px; color:var(--ink);}
.fit-sub {font-size:.8rem; color:var(--muted); margin-bottom:4px;}
.fit-path {font-family:var(--mono); font-size:.76rem; color:var(--navy); background:var(--paper); border-radius:4px;
  padding:8px 10px; margin:0 0 10px; line-height:1.5;}
.fit-path label {display:block; font-size:.58rem; letter-spacing:.16em; color:var(--muted); margin-bottom:2px;}
.fit-row {display:grid; grid-template-columns: 80px 1fr 60px; gap:10px; align-items:center; font-size:.78rem; color:var(--muted); margin:4px 0;}
.fit-bar {height:6px; background:#EEE7D8; border-radius:3px; overflow:hidden;}
.fit-bar b {display:block; height:100%; background:var(--blue);}
.fit-note {font-size:.76rem; color:var(--muted); margin-top:10px;}
.adv {margin-top:8px;}
.adv-h {display:flex; flex-wrap:wrap; gap:6px; align-items:center; margin-bottom:6px;}
.adv-label {font-family:var(--mono); font-size:.66rem; letter-spacing:.14em; font-weight:600; color:#fff; background:var(--navy);
  padding:3px 8px; border-radius:3px; margin-right:6px;}
.adv-stamp {font-family:var(--mono); font-size:.6rem; letter-spacing:.1em; border:1.5px solid; border-radius:3px; padding:2px 6px;}
.adv-stamp.s-pass {color:var(--green);} .adv-stamp.s-revised {color:var(--blue);} .adv-stamp.s-failed {color:var(--red);}
.brief {background:var(--sheet); border-left:4px solid var(--gold); padding:12px 16px; border-radius:4px; font-size:.92rem; line-height:1.6;}
}

/* ---------- compare */
.lane {display:inline-block; font-family: var(--mono); font-size: .64rem; font-weight: 600; letter-spacing: .2em; padding: 3px 8px; border-radius: 3px; margin-bottom: 6px;}
.lane.s1 {color: #77777E; border: 1.5px dashed #9A9AA0;}
.lane.s2 {color: var(--blue); border: 3px double var(--blue);}
[class*="st-key-s1col_"] {opacity: .55; filter: grayscale(1);}
[class*="st-key-s1col_"]:hover {opacity: .85;}

/* ---------- misc */
[data-testid="stMain"] [data-testid="stExpander"] details {border: 1px dashed var(--rule); border-radius: 6px; background: transparent;}
[data-testid="stMain"] [data-testid="stExpander"] summary p {font-family: var(--mono); font-size: .66rem; letter-spacing: .16em; text-transform: uppercase; color: var(--muted);}
.pending {font-family: var(--mono); font-size: .72rem; letter-spacing: .14em; color: var(--blue); padding: 12px 4px;}
.pending .dots::after {content: ""; animation: dots 1.2s steps(4) infinite;}
@keyframes dots {0% {content: "";} 25% {content: ".";} 50% {content: "..";} 75% {content: "...";}}
[class*="st-key-scrolljs_"] {position: absolute !important; width: 0; height: 0; overflow: hidden; margin: 0; padding: 0;}
.st-key-newchat button {font-family: var(--mono); font-size: .7rem; letter-spacing: .12em; text-transform: uppercase; border-radius: 4px;}
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)


def esc(x):
    return html.escape(str(x))


def md(text):
    """Model text for st.markdown: escape $ so 'NT$32 ... US$1' is not read as a math formula."""
    return re.sub(r"(?<!\\)\$", r"\\$", text or "")


def ticket_date(d):
    """2026-12-04 -> 04 DEC 2026"""
    if isinstance(d, str):
        d = date.fromisoformat(d)
    return f"{d:%d} {d:%b}".upper() + f" {d:%Y}"


def plan_date(d):
    """Ticket-style date for a plan step; leave anything that is not ISO as it is."""
    try:
        return ticket_date(str(d))
    except ValueError:
        return esc(d)


def demo_html(show=True):
    """The DEMO DATA tag, shown only next to data that really is demo data."""
    return '<span class="demo">DEMO DATA</span>' if show else ""


def programs_are_demo():
    """True when the Program DB serves the fictional demo file (from programs://info)."""
    info = ss.get("data_info")
    if info is None:
        try:
            info = ss.data_info = coordinator.data_info()
        except Exception:  # servers unreachable: assume demo, never claim real
            return True
    return info.get("serving") != "real"


def keep_state():
    """Widgets that are not drawn in a run lose their state (test-log dialog,
    checklists). Re-assign them every run to keep them alive."""
    for k in list(ss.keys()):
        if KEEP_KEY.match(k):
            ss[k] = ss[k]


def clear_tags():
    for k in [k for k in ss.keys() if TAG_KEY.match(k)]:
        del ss[k]


STORE_KEYS = ["background", "gpa", "gpa_scale", "ielts", "ielts_low", "field", "countries", "budget", "intake", "notes"]


def profile():
    """The profile as the form shows it (also the fallback if nothing is saved)."""
    return {k: ss[f"f_{k}"] for k in STORE_KEYS}


def open_profile_store():
    """Once per browser session: pick the user id (kept in the URL as ?uid=, so a
    reload finds the same profile) and load the saved profile over MCP."""
    if "uid" in ss:
        return
    uid = st.query_params.get("uid") or uuid.uuid4().hex[:10]
    st.query_params["uid"] = uid
    ss.uid, ss.saved_profile, ss.profile_saved, ss.profile_error = uid, None, False, None
    try:
        saved = coordinator.load_profile(uid)
    except Exception as e:
        ss.profile_error = f"Student Profile server unreachable: {e}"
        return
    if saved:
        for k in STORE_KEYS:
            if saved.get(k) is not None:
                ss[f"f_{k}"] = saved[k]
        ss.plan_ids = list(saved.get("plan") or [])  # "My plan" choices, kept by the Student Profile server
        ss.saved_profile, ss.profile_saved = profile(), True
    conv = st.query_params.get("c")
    try:
        if not (conv and open_conversation(conv)):
            new_conversation()
    except Exception as e:  # history unreachable: start fresh, keep the page usable
        new_conversation()
        ss.profile_error = f"Chat history unreachable: {e}"


# ---------------------------------------------------------------- chat history (MCP)
def conversation_title():
    first = next((m for m in ss.chat if m["role"] == "user"), None)
    text = (first or {}).get("display") or "New conversation"
    return text if len(text) <= 60 else text[:57] + "…"


def conversation_snapshot():
    """The chat as plain JSON for the store: answers keep their cards, stamps, sources
    and MCP call log, but not the full copy of the database; checklist ticks are kept."""
    out = []
    for m in ss.chat:
        m2 = dict(m)
        if m2.get("s2"):
            r = dict(m2["s2"])
            ctx = r.get("ctx") or {}
            r["ctx"] = {k: ctx.get(k) for k in ("today", "profile_source", "data_info", "trace", "countries", "field")}
            m2["s2"] = r
            m2["checked"] = [j for j in range(len(r.get("checklist") or [])) if ss.get(f"chk_{m['id']}_{j}")]
        if m2.get("runs"):  # run numbers only mean something inside the session that made them
            m2["runs_session"] = ss.session_tag
        out.append(m2)
    return json.loads(json.dumps(out, default=str))


def save_conversation():
    """Store the current chat (no-op when it is empty). Never breaks the page."""
    if not ss.chat:
        return
    try:
        coordinator.save_conversation(ss.uid, ss.conv_id, conversation_title(), conversation_snapshot())
        st.query_params["c"] = ss.conv_id
        if ss.get("conv_list") is not None:  # update the sidebar list here: saves one MCP call
            row = {"id": ss.conv_id, "title": conversation_title(),
                   "updated_at": datetime.now().isoformat(timespec="seconds"),
                   "questions": sum(m["role"] == "user" for m in ss.chat)}
            ss.conv_list = [row] + [c for c in ss.conv_list if c["id"] != ss.conv_id]
    except Exception as e:
        st.toast(f"Could not save this conversation: {e}", icon=":material/error:")


def open_conversation(conv_id):
    """Replace the chat with a stored conversation (restores checklist ticks)."""
    conv = coordinator.get_conversation(ss.uid, conv_id)
    if not conv:
        return False
    for m in conv["messages"]:
        for j in m.pop("checked", []) or []:
            ss[f"chk_{m['id']}_{j}"] = True
        if m.pop("runs_session", None) != ss.session_tag:  # after a reload the Test log restarts at
            m.pop("runs", None)                              # Run 1: old numbers would name other runs
    ss.chat, ss.conv_id, ss.pending = conv["messages"], conv_id, None
    st.query_params["c"] = conv_id
    return True


def start_new_chat():
    """on_click for "New chat": runs before the redraw, so no st.rerun() is needed."""
    save_conversation()  # keep this chat (and its ticks) in the history
    new_conversation()


def switch_conversation(conv_id):
    """on_click for a conversation in the sidebar list."""
    save_conversation()  # keep the open chat before switching
    if not open_conversation(conv_id):
        st.toast("That conversation could not be found.", icon=":material/error:")


def new_conversation():
    ss.chat, ss.pending, ss.conv_id = [], None, uuid.uuid4().hex[:10]
    if "c" in st.query_params:
        del st.query_params["c"]


def sync_profile():
    """Save the form through the Student Profile MCP server whenever it changed."""
    current = profile()
    if current == ss.saved_profile or ss.profile_error and "unreachable" in ss.profile_error:
        return
    try:
        coordinator.save_profile(ss.uid, current)
        ss.saved_profile, ss.profile_saved, ss.profile_error = current, True, None
    except Exception as e:
        ss.profile_saved, ss.profile_error = False, f"Could not save the profile: {e}"


def data_page():
    """The profile summary as a passport data page."""
    preset = ss.get("preset", "Custom")
    name = "APPLICANT" if preset == "Custom" else preset.upper()
    rows = [
        ("NAME", name),
        ("GPA", f"{ss.f_gpa} / {ss.f_gpa_scale}"),
        ("IELTS / LOWEST BAND", f"{ss.f_ielts} / {ss.f_ielts_low}"),
        ("TARGET", (ss.f_field or "NOT SET").upper()),
        ("DESTINATION", (ss.f_countries or "ANY").upper()),
        ("BUDGET", f"NT${ss.f_budget:,} / YR"),
    ]

    def mrz(s):
        s = re.sub(r"[^A-Z0-9<]", "<", s.upper().replace(" ", "<").replace(".", ""))
        return (s + "<" * 36)[:36]

    line1 = mrz(f"P<TWN<<{name}<<{ss.f_field or 'APPLICANT'}")
    line2 = mrz(f"GPA{ss.f_gpa}<<IELTS{ss.f_ielts}<<{ss.f_ielts_low}<<{(ss.f_countries or 'ANY')}<<{ss.f_budget // 1000}K")
    body = "".join(f'<div class="row"><div class="k">{k}</div><div class="v">{esc(v)}</div></div>' for k, v in rows)
    st.html(
        '<div class="datapage"><div class="head"><span>PASSPORT · TWN</span><span>DATA PAGE</span></div>'
        + (f'<div class="seal">PROFILE<br>SAVED ✓</div>' if ss.get("profile_saved")
           else '<div class="seal">PROFILE<br>IN<br>SESSION</div>')
        + f'{body}'
        f'<div class="mrz">{esc(line1)}<br>{esc(line2)}</div></div>'
    )


# ---------------------------------------------------------------- answer components
def program_card(p, mid):
    code = CITY_CODE.get(p["city"], p["city"][:3].upper())
    checks = {label: (req, you, ok) for label, req, you, ok in p["checks"]}
    sym = CURRENCY.get(p["currency"], p["currency"] + " ")

    def mark(ok):
        return '<b class="ok">✓</b>' if ok else '<b class="no">✗</b>' if ok is False else '<b class="na">—</b>'

    def req(label, short):
        r, y, ok = checks[label]
        if ok is None:
            return f'<div class="na"><span>{short} {esc(r)}</span></div>'
        return f"<div><span>{short} {esc(r)} · YOU {esc(y)}</span> {mark(ok)}</div>"

    cost_ok = checks["Cost / year"][2]
    reqs = (
        req("IELTS overall", "IELTS") + req("IELTS lowest band", "BAND") + req("GPA", "GPA")
        + f"<div><span>TUITION {sym}{p['tuition']:,} · BUDGET</span> {mark(cost_ok)}</div>"
    )
    days = p["days_left"]
    if p.get("deadline"):
        departure = f"<b>{ticket_date(p['deadline'])}</b><small>in {days} days</small>"
    else:  # no date published yet: say so instead of guessing
        departure = '<b class="ns">NOT STATED</b><small class="ns">check official page</small>'
    note = (f"Tuition ≈ NT${p['cost_twd']:,.0f}/yr vs. budget NT${int(ss.f_budget):,} (tuition only)"
            f" · rate {esc(', '.join(p['rates']))} ({esc(config.FX_AS_OF)}).")
    if p.get("living_twd") is not None:  # reference only: never part of the budget check
        note += (f"<br>Living cost, official estimate: {CURRENCY.get(p['living_cost_currency'], '')}"
                 f"{p['living_cost_amount']:,}/yr ≈ NT${p['living_twd']:,.0f}. Reference only, not in the budget check.")
    if p["scholarship"]:
        s = p["scholarship"]
        note += (f"<br>If awarded: NT${p['net_twd']:,.0f}/yr with {esc(s['name'])} "
                 f"({CURRENCY.get(s['currency'], '')}{s['amount']:,}) — not used for the tier. {demo_html()}")
    if p.get("why"):
        note += f"<br>{esc(p['why'])}"
    if p.get("safety_blockers"):  # a deciding requirement is not stated: Target at most
        note += "".join(f'<div class="bp-cap">{esc(x)}</div>' for x in p["safety_blockers"])
    if p.get("issues"):
        note += ('<div class="bp-fail"><span class="redstamp">CHECK FAILED</span><ul>'
                 + "".join(f"<li>{esc(x)}</li>" for x in p["issues"]) + "</ul></div>")
    main_html = f"""
<div class="bp-top"><span>STUDY ABROAD AIR · BOARDING PASS</span>{demo_html(p.get("origin") != "real")}</div>
<div class="bp-route"><span>TPE</span><span class="dash"></span><span class="plane">✈</span><span class="dash"></span><span>{code}</span></div>
<div class="bp-cities">TAIPEI → {esc(p['city'].upper())}, {esc(p['country'].upper())}</div>
<div class="bp-prog">{esc(p['program'])}</div>
<div class="bp-school">{esc(p['school'])}</div>
<div class="bp-grid">
  <div><label>CHANCE</label><b class="gate" style="background:{GATE[p['tier']]}">{esc(str(p.get('tier_given') or p['tier']).upper())}</b></div>
  <div><label>DEPARTURE</label>{departure}</div>
  <div><label>BOARDING</label><b>{esc(p.get('intake', '').upper())}</b></div>
</div>
<div class="bp-reqs">{reqs}</div>
<div class="bp-note">{note}</div>"""
    with st.container(key=f"bp_{mid}_{p['id']}"):
        main, stub = st.columns([2.3, 1])
        with main:
            st.html(main_html)
        with stub:
            st.html(
                f'<div class="stub"><label>FLIGHT</label><b>{esc(p["id"])}</b>'
                f'<label>CHANCE</label><b style="color:{GATE[p["tier"]]}">{p["tier"].upper()}</b>'
                f'<div class="barcode"></div><div class="barcode-id">{esc(p["id"].replace("-", "").upper())}{(p.get("deadline") or "").replace("-", "")}</div></div>'
            )
            st.link_button("Official page ↗", p["url"], key=f"url_{mid}_{p['id']}", width="stretch")
            ics = system2.ics(p)
            st.download_button(
                "Add to calendar" if ics else "No deadline yet", ics or "", file_name=f"{p['id']}-deadline.ics",
                mime="text/calendar", key=f"ics_{mid}_{p['id']}", on_click="ignore", width="stretch",
                disabled=ics is None, help=None if ics else "The official page does not state a deadline yet.",
            )
    src = (f'<a href="{esc(p["url"])}" target="_blank">{esc(p["url"])}</a> · '
           f'last verified {esc(p["last_verified"] or "not yet")}')
    if p.get("source_n"):
        src = f"[{p['source_n']}] " + src
    if p["stale"]:
        src += '<span class="redstamp">CHECK OFFICIAL PAGE</span>'
    st.html(f'<div class="src">{src}</div>')


def verification(r):
    stamps = []
    for name, v in r["verification"].items():
        word, ink, rot = STAMP[name]
        if v["status"] == "revised":
            word, ink = f"REVISED ×{v['revisions']}", "#C8442F"
        elif v["status"] == "failed":
            word, ink = "FAILED", "#C8442F"
        elif v["status"] == "flagged":
            word, ink = "FLAGGED", "#C8442F"
        stamp = (f'<div class="stamp" style="--c:{ink}; --r:{rot}"><small>{name.upper()}</small>'
                 f'<b>{word}</b><i>{ticket_date(TODAY)[:6]}</i></div>')
        if v["status"] == "failed":  # say why, in plain words, right next to the stamp
            why = "".join(f"<li>{esc(x)}</li>" for x in v["issues"][:4])
            more = f"<li>… {len(v['issues']) - 4} more in Verification details</li>" if len(v["issues"]) > 4 else ""
            stamp = f'<div class="stamp-wrap">{stamp}<ul class="stamp-why">{why}{more}</ul></div>'
        stamps.append(stamp)
    st.html(f'<div class="stamps">{"".join(stamps)}</div>')
    with st.expander("Verification details"):
        for name, v in r["verification"].items():
            st.markdown(f"**{name}** — {v['status']}" + (f", sent back {v['revisions']}×" if v["revisions"] else ""))
            for n in v["issues"] or ["No problems in the final answer."]:
                st.markdown(f"- {md(n)}")
        if r["history"]:
            st.markdown("**What happened**")
            for h in r["history"]:
                st.markdown(f"- {h}")
        ctx = r.get("ctx") or {}
        if ctx.get("trace"):
            info = ctx.get("data_info", {})
            st.markdown(f"**MCP calls** — profile from {ctx.get('profile_source')}, "
                        f"programs from {info.get('file')} ({info.get('serving')})")
            st.code("\n".join(f"{t['server']:16} {t['call']}  ({t['ms']} ms)" for t in ctx["trace"]), language=None)


def render_s2(m):
    r = m["s2"]
    st.markdown(md(r["answer"]))
    if not r["structured"]:
        st.caption("The model never returned the structured answer, so this is plain text and NOT verified.")
    elif r.get("plain_text"):
        st.caption("General answer (no schools recommended). Any score, fee or date in it was fact-checked.")
    failed = [a for a, v in r["verification"].items() if v["status"] == "failed"]
    if failed and r["structured"]:
        st.html('<div class="failnote"><span class="redstamp">NOT FULLY VERIFIED</span> '
                f"{esc(', '.join(failed))} still failed after {r.get('attempts', 1) - 1} revision(s). "
                "The failed points are marked below and in Verification details.</div>")
    for p in r["programs"]:
        program_card(p, m["id"])
    if r["plan"]:
        items = "".join(
            f"<div><b>{plan_date(x.get('date'))}</b>"
            f" · {esc(x.get('task'))}</div>"
            for x in r["plan"]
        )
        st.html(f'<div class="sec-h">ITINERARY</div><div class="mini-itin">{items}</div>')
    shown = {p.get("source_n") for p in r["programs"]}
    rest = [s for s in r["sources"] if s["n"] not in shown]
    if rest:
        lines = "".join(
            f'<div class="src">[{s["n"]}] {esc(s["title"])} · <a href="{esc(s["url"])}" target="_blank">{esc(s["url"])}</a>'
            f' · last verified {esc(s["last_verified"] or "not yet")}'
            + ('<span class="redstamp">CHECK OFFICIAL PAGE</span>' if s["stale"] else "") + "</div>"
            for s in rest
        )
        st.html(f'<div class="sec-h">SOURCES {demo_html(any(s.get("origin") != "real" for s in rest))}</div>{lines}')
    verification(r)
    if r["checklist"]:
        with st.container(key=f"pdc_{m['id']}"):
            st.html('<div class="pdc-h">✈ PRE-DEPARTURE CHECKLIST</div>')
            for j, item in enumerate(r["checklist"]):
                st.checkbox(item, key=f"chk_{m['id']}_{j}")


def render_message(i, m):
    if m["role"] == "user":
        with st.container(key=f"msg_user_{i}"), st.chat_message("user", avatar=":material/person:"):
            st.markdown(m["display"])
            if m.get("file"):
                st.caption(f"Attached: {m['file']}")
        return
    with st.container(key=f"msg_bot_{i}"), st.chat_message("assistant", avatar=":material/flight:"):
        st.html('<div class="who"><b>ADVISOR</b> · STUDY ABROAD AIR</div>')
        if m.get("s1") is not None:
            left, right = st.columns([1, 1.7], gap="medium")
            with left, st.container(key=f"s1col_{m['id']}"):
                st.html('<span class="lane s1">SYSTEM 1 · UNVERIFIED</span>')
                st.markdown(md(m["s1"]))
            with right, st.container(key=f"s2col_{m['id']}"):
                st.html('<span class="lane s2">SYSTEM 2 · VERIFIED</span>')
                render_s2(m)
        else:
            render_s2(m)
        if m.get("runs"):  # dropped from chats reopened after a reload (see open_conversation)
            st.html(f'<div class="runs">RUNS {" · ".join("#" + str(r) for r in m["runs"])}</div>')


# ---------------------------------------------------------------- scrolling
# Streamlit keeps the chat "stuck to the bottom", so a long answer opens at its end.
# These scripts run in an invisible component frame (same origin as the page):
#   to the bottom   right after a question is sent (see the question + progress)
#   to the answer   when the answer arrives (read it from the top); scrolling up also
#                   releases Streamlit's stick-to-bottom so it is not pulled down again.
# They retry for a moment while the layout settles and stop as soon as the user scrolls.
SCROLL_JS = """<script>
(() => {
  const d = window.parent.document;
  const box = () => d.querySelector('[data-testid="stAppScrollToBottomContainer"]')
                    || d.querySelector('[data-testid="stMain"]');
  let stop = false;  // only a real user action (isTrusted) stops the script
  ['wheel', 'touchstart', 'keydown'].forEach(ev => d.addEventListener(ev, e => { if (e.isTrusted) stop = true; }, {passive: true}));
  const target = %s;
  let n = 0;
  const go = () => {
    const sc = box();
    if (stop || !sc) return;
    if (target === 'bottom') {
      sc.scrollTop = sc.scrollHeight;
    } else {
      const el = d.querySelector('.st-key-' + target);
      if (el) {
        sc.scrollTop += el.getBoundingClientRect().top - sc.getBoundingClientRect().top - 24;
        // tell Streamlit's stick-to-bottom that we scrolled up, so it does not pull back down
        sc.dispatchEvent(new WheelEvent('wheel', {deltaY: -1, bubbles: true}));
      }
    }
    if (++n < %d) setTimeout(go, 120);
  };
  setTimeout(go, 60);
})();
</script>"""


def scroll_to(target, nonce, repeats=12):
    """target: 'bottom' or a container key such as 'msg_bot_3'. nonce makes the
    frame new each time, so the script runs once per question / answer.
    Only our own fixed script goes in here, never user or model text."""
    with st.container(key=f"scrolljs_{nonce}"):
        st.iframe(SCROLL_JS % (json.dumps(target), repeats) + f"<!-- {nonce} -->", height=1)


# ---------------------------------------------------------------- pipeline glue
def queue(text, file=None):
    ss.pending = dict(text=text, file=file)


def s1_window(question):
    """System 1 exactly as before: profile only on its first message, no date,
    and only the last 6 messages. It only sees its own earlier turns: questions
    asked while Compare was on and its own answers, never System 2's answers
    (those contain database facts System 1 must not know)."""
    turns = []
    for prev, m in zip(ss.chat, ss.chat[1:]):
        if prev["role"] == "user" and m["role"] == "assistant" and m.get("s1") is not None:
            turns += [{"role": "user", "content": prev["s1_content"]},
                      {"role": "assistant", "content": m["s1"]}]
    first = not turns
    content = ("My profile:\n" + profile_text() + "\n\n" + question) if first else question
    window = (turns + [{"role": "user", "content": content}])[-S1_MEMORY:]
    if window[0]["role"] == "assistant":
        window = window[1:]
    return window, content


def process_pending():
    p, ss.pending = ss.pending, None
    question = p["text"]
    if p["file"]:
        name, body = p["file"]
        question += f"\n\n--- Attached SOP ({name}) ---\n{body}"
    history = [{"role": m["role"], "content": m["content"]} for m in ss.chat][-(ss.memory_n - 1):]
    if history and history[0]["role"] == "assistant":
        history = history[1:]
    s1_msgs, s1_content = s1_window(question) if ss.compare else (None, None)

    user = dict(role="user", content=question, display=p["text"] or "(attachment)",
                file=p["file"][0] if p["file"] else None, s1_content=s1_content, id=uuid.uuid4().hex[:8])
    ss.chat.append(user)
    render_message(len(ss.chat) - 1, user)

    runs = []

    def llm(mode, system, messages, mock):
        e = run_and_log(mode, messages, system=system, mock=mock)
        if e:
            runs.append(e["run"])
            return e["output"]
        return None

    # A plain status line instead of st.spinner: the spinner draws from a timer
    # thread and could land inside the next answer after the rerun.
    # Live progress (st.status draws synchronously, unlike st.spinner's timer thread);
    # it sits in a slot that is cleared before the rerun so nothing lingers.
    slot = st.empty()
    status = slot.status("✈ Preparing your answer…", expanded=True)
    scroll_to("bottom", user["id"])

    done = []

    def progress(text):  # current step in the label, finished steps listed below it
        if done:
            status.markdown(f"✓ {done[-1]}")
        done.append(text)
        status.update(label=f"✈ {text}", expanded=True)

    try:  # Student Profile, Date tool and Program DB over MCP
        ctx = coordinator.gather(ss.uid, question, profile(), progress)
    except Exception as e:
        slot.empty()
        st.error(f"The MCP servers could not be reached, so System 2 cannot answer: {e}")
        return
    ss.data_info = ctx["data_info"]
    result = system2.run(llm, history, question, ctx, coordinator.load_scholarships(), progress)
    s1 = None
    if result and s1_msgs:
        progress("System 1 (compare)…")
        # same prompt as the midterm baseline, plus only the reply-language rule
        e = run_and_log("S1 compare", s1_msgs, system=SYSTEM_PROMPT + " " + system2.language_rule(question),
                        label="System 1")
        if e:
            runs.append(e["run"])
            s1 = e["output"]
    slot.empty()
    if result is None:
        return  # the error is already on screen; the question stays in the chat
    summary = system2.verification_summary(result)
    for e in ss.log:  # keep the verification result with the runs for the export
        if e["run"] in runs and e["system"] == "System 2":
            e["verification"] = summary
    ss.chat.append(dict(role="assistant", content=result["answer"], s2=result, s1=s1,
                        runs=runs, id=uuid.uuid4().hex[:8]))
    ss.scroll_to_answer = len(ss.chat) - 1  # open the new answer at its top
    save_conversation()  # chat history, through the Student Profile MCP server
    st.rerun()


# ---------------------------------------------------------------- test log
def to_markdown(log):
    lines = ["# AI Verification Log — raw entries", ""]
    for e in log:
        r = e["run"]
        lines += [
            f"### Entry {ss.get(f'tid_{r}') or '(no test ID)'} — run {r}",
            f"- Date: {e['time']}",
            f"- System / mode / model: {e.get('system', 'System 1')} / {e['mode']} / "
            f"{e['provider']} {e['model']} (temperature {e['temperature']})",
            f"- Latency: {e['latency_s']} s",
        ]
        if e.get("verification"):
            lines.append("- Verification: " + ", ".join(f"{k} {v}" for k, v in e["verification"].items()))
        lines += [
            "- Prompt:", "", "```", e["input"], "```", "",
            "- Raw model output:", "", "```", e["output"], "```", "",
            f"- Result: {ss.get(f'res_{r}', 'Not reviewed')}",
            f"- Failure type and severity: {ss.get(f'type_{r}') or '-'} / {ss.get(f'sev_{r}') or '-'}",
            f"- Why the LLM failed: {ss.get(f'note_{r}') or ''}",
            "",
        ]
    return "\n".join(lines)


@st.dialog("Test log", width="large")
def log_dialog():
    if not ss.log:
        st.info("No runs yet. Every model call is recorded here.")
        return
    for e in reversed(ss.log):
        r = e["run"]
        res = ss.get(f"res_{r}", "Not reviewed")
        tid = ss.get(f"tid_{r}") or "untagged"
        with st.expander(f"{RESULT_ICON[res]}  Run {r} · {e.get('system', 'System 1')} · {e['mode']} · {tid} · {e['time']}"):
            a, b = st.columns(2)
            a.text_input("Test ID (e.g. H3)", key=f"tid_{r}")
            b.selectbox("Result", list(RESULT_ICON), key=f"res_{r}")
            c, d = st.columns(2)
            c.selectbox("Failure type", TYPES, key=f"type_{r}")
            d.selectbox("Severity", SEVERITY, key=f"sev_{r}")
            st.text_input("Why the LLM failed", key=f"note_{r}")
            st.caption(f"{e['provider']} · {e['model']} · temp {e['temperature']} · {e['latency_s']} s")
            if e.get("verification"):
                st.caption("Verification: " + ", ".join(f"{k} {v}" for k, v in e["verification"].items()))
            st.markdown("**Prompt**")
            st.code(e["input"], language=None, wrap_lines=True)
            st.markdown("**Output**")
            st.code(e["output"], language=None, wrap_lines=True)


# ---------------------------------------------------------------- sidebar = passport
init_state()
ss.setdefault("compare", False)
# The old chat stays for comparison, behind Developer tools → Legacy chat (a chat link turns it on)
ss.setdefault("legacy_chat", bool(st.query_params.get("c")))
ss.setdefault("plan_ids", [])
ss.setdefault("conv_id", uuid.uuid4().hex[:10])  # replaced by ?c= when a saved chat is reopened
keep_state()
open_profile_store()
sync_profile()

with st.sidebar:
    st.html(
        '<div class="cover"><div class="t">STUDY ABROAD<br>PASSPORT</div>'
        '<div class="g">GROUP 11 · AI LANGUAGE MODEL SYSTEM INTEGRATION</div></div>'
    )
    data_page()
    st.selectbox("Load a test profile", list(PROFILES), key="preset", on_change=load_preset)
    if ss.legacy_chat:  # chat history belongs to Legacy chat only
        with st.expander("Past conversations", icon=":material/history:"):
            if ss.get("conv_list") is None:
                try:
                    ss.conv_list = coordinator.list_conversations(ss.uid)
                except Exception as e:
                    ss.conv_list = []
                    st.caption(f"History unavailable: {e}")
            if not ss.conv_list:
                st.caption("No saved conversations yet. Each answer is saved automatically.")
            for c in ss.conv_list[:15]:
                current = c["id"] == ss.conv_id
                when = c["updated_at"].replace("T", " ")[5:16]
                label = ("● " if current else "") + f"{c['title']}  \n{when} · {c['questions']} Q"
                st.button(label, key=f"conv_open_{c['id']}", width="stretch", disabled=current,
                          on_click=switch_conversation, args=(c["id"],))
    with st.expander("Edit profile", icon=":material/person:"):
        st.text_input("Background", key="f_background")
        g1, g2 = st.columns(2)
        g1.number_input("GPA", 0.0, 5.0, step=0.1, key="f_gpa")
        g2.number_input("Scale", 1.0, 5.0, step=0.1, key="f_gpa_scale")
        i1, i2 = st.columns(2)
        i1.number_input("IELTS", 0.0, 9.0, step=0.5, key="f_ielts")
        i2.number_input("Lowest band", 0.0, 9.0, step=0.5, key="f_ielts_low")
        st.text_input("Target program", key="f_field")
        st.text_input("Target countries", key="f_countries")
        b1, b2 = st.columns(2)
        b1.number_input("Budget / yr (TWD)", 0, 10_000_000, step=50_000, key="f_budget")
        b2.text_input("Intake", key="f_intake")
        st.text_area("Other notes", key="f_notes", height=68)

    with st.expander("Model settings", icon=":material/tune:"):
        st.selectbox("Provider", list(PROVIDERS), key="provider")
        default_model, env_var = PROVIDERS[ss.provider]
        is_mock = ss.provider.startswith("Mock")
        # one widget per provider, so switching provider shows that provider's defaults
        ss.model = st.text_input(
            "Model name", value=default_model, key=f"model_{ss.provider}",
            help="Check your provider's docs for current model names.", disabled=is_mock,
        )
        # The key from .env / deployment secrets stays on the server: it is never put
        # into the widget, so a visitor cannot reveal it with the eye icon.
        env_key = os.getenv(env_var, "") if env_var else ""
        typed = st.text_input(
            "API key", type="password", key=f"key_{ss.provider}", disabled=not env_var,
            placeholder="Using the key from .env" if env_key else "Paste a key",
        )
        ss.api_key = typed or env_key
        st.slider("Temperature", 0.0, 1.0, 0.7, 0.1, key="temperature")
        st.slider(
            "Chat memory (System 2, last N messages)", 2, 20, 6, 2, key="memory_n",
            help="System 1 in compare mode always uses its original 6-message window.",
        )

    with st.expander("Developer tools", icon=":material/build:"):
        st.toggle("Legacy chat", key="legacy_chat",
                  help="The old chat version (one LLM call per question), kept for comparison.")
        log = ss.log
        results = [ss.get(f"res_{e['run']}", "Not reviewed") for e in log]
        avg = sum(e["latency_s"] for e in log) / len(log) if log else 0
        st.caption(
            f"{len(log)} runs · {results.count('Pass')} pass · {results.count('Fail')} fail · "
            f"avg {avg:.1f} s · DEMO_MODE = {config.DEMO_MODE!r} · programs: "
            f"{'demo' if programs_are_demo() else 'real'} · scholarships: demo (MOCK) · "
            f"profile id {ss.uid}" + (f" · {ss.profile_error}" if ss.get("profile_error") else "")
        )
        if st.button("Open test log", icon=":material/table_rows:", width="stretch"):
            log_dialog()
        # (a popover, because Streamlit does not allow an expander inside an expander)
        with st.popover("MCP log", icon=":material/lan:", width="stretch"):
            last = next((m for m in reversed(ss.chat) if m.get("s2")), None)
            ctx = (last["s2"].get("ctx") or {}) if last else {}
            if not ss.legacy_chat and ss.get("board_ctx"):  # the departure board's own MCP calls
                ctx = {"trace": ss.board_ctx["trace"], "today": ss.board_ctx["today"], "profile_source": "check-in form",
                       "data_info": {"file": "programs.json", "serving": "MCP program_db"}}
            if not ctx.get("trace"):
                st.caption("No answer yet. The MCP calls behind the last answer will be listed here.")
            else:
                info = ctx.get("data_info") or {}
                st.markdown(f"**MCP calls for the last answer** · {len(ctx['trace'])} calls, "
                            f"{sum(t['ms'] for t in ctx['trace'])} ms")
                st.caption(f"Profile from {ctx.get('profile_source')} · programs from {info.get('file')} "
                           f"({info.get('serving')}) · today {ctx.get('today')} (date_tool)")
                st.dataframe(
                    [{"server": t["server"], "tool": t.get("tool", t["call"]),
                      "arguments": json.dumps(t.get("args", {}), ensure_ascii=False), "ms": t["ms"]}
                     for t in ctx["trace"]],
                    hide_index=True, width=640,
                )
        st.download_button(
            "Download log (.md)", to_markdown(log), "verification_log_raw.md", "text/markdown",
            on_click="ignore", width="stretch", disabled=not log,
        )
        st.download_button(
            "Download log (.json)", json.dumps(log, ensure_ascii=False, indent=2),
            "verification_log_raw.json", "application/json",
            on_click="ignore", width="stretch", disabled=not log,
        )
        if st.button("Clear log", width="stretch", disabled=not log, help="logs/runs.jsonl on disk is kept."):
            ss.log = []
            clear_tags()
            st.rerun()

# ---------------------------------------------------------------- header
with st.container(key="topbar"):
    top_l, top_r = st.columns([2.4, 1.3], vertical_alignment="center")
    with top_l:
        warn = "" if is_mock or ss.api_key else '<span class="warnline">NO API KEY</span>'
        st.html(
            f'<div class="topline"><span class="docstamp">System 2 · Verified mode</span>'
            f'<span class="tdate"><small>DATE</small>{ticket_date(TODAY)}</span>{demo_html(programs_are_demo())}{warn}</div>'
        )
    with top_r:
        if ss.legacy_chat:
            st.toggle("Compare with System 1", key="compare",
                      help="Also answer with the old System 1 path (single prompt, no date, 6-message memory).")


# ---------------------------------------------------------------- my plan = itinerary
def plan_panel():
    items, total, done, any_demo = {}, 0, 0, False
    for m in ss.chat:
        r = m.get("s2")
        if not r:
            continue
        any_demo |= any(p.get("origin") != "real" for p in r["programs"])
        for p in r["programs"]:
            if p.get("deadline"):  # a deadline that is not stated has no stop on the itinerary
                items[(p["deadline"], p["id"])] = ("deadline", f"Deadline · {p['school']}")
        for x in r["plan"]:
            items[(str(x.get("date")), x.get("task"))] = ("step", x.get("task"))
        for j in range(len(r["checklist"])):
            total += 1
            done += bool(ss.get(f"chk_{m['id']}_{j}"))
    stops = [f'<li class="today"><span class="d">TODAY · {ticket_date(TODAY)[:6]}</span>'
             '<span class="n">YOUR JOURNEY STARTS HERE</span></li>']
    for (d, _), (kind, label) in sorted(items.items())[:12]:
        try:
            days = (date.fromisoformat(d) - TODAY).days
        except ValueError:
            continue
        if days < 0:
            continue
        when = "TODAY" if days == 0 else f"IN {days} DAYS"
        stops.append(f'<li class="{kind}"><span class="d">{ticket_date(d)}</span>'
                     f'<span class="t">{esc(label)}</span><span class="n">{when}</span></li>')
    empty = "" if len(stops) > 1 else '<div class="empty-itin">Ask for recommendations or a plan and your stops will appear here.</div>'
    pct = 100 * done / total if total else 0
    progress = (f'<div class="boarding">BOARDING PROGRESS {done}/{total}<div class="bar">'
                f'<span style="width:{pct:.0f}%"></span></div></div>') if total else ""
    st.html(
        f'<div class="itin-h">My plan</div><div class="itin-sub">ITINERARY · TPE → ABROAD {demo_html(any_demo)}</div>'
        f'<ol class="tl">{"".join(stops)}</ol>{empty}{progress}'
    )



# ---------------------------------------------------------------- departure board (decision model)
CHECK_IN = ["gpa", "gpa_scale", "ielts", "ielts_low", "field", "countries", "budget"]


def checked_in():
    """The student has told us something about themselves (or loaded a test profile)."""
    return bool((ss.f_field or "").strip() or (ss.f_countries or "").strip() or (ss.f_background or "").strip())


def open_check_in():
    """on_click: show the check-in form filled with the current profile."""
    for k in CHECK_IN:
        ss[f"ci_{k}"] = ss[f"f_{k}"]
    ss.editing = True


def finish_check_in():
    """on_click of the form: copy the answers into the profile (saved over MCP on the next run)."""
    if not (ss.ci_field or "").strip() and not (ss.ci_countries or "").strip():
        ss.ci_countries = "Any"  # nothing chosen: show every program
    if any(ss[f"ci_{k}"] != ss[f"f_{k}"] for k in CHECK_IN):
        ss.preset = "Custom"
    for k in CHECK_IN:
        ss[f"f_{k}"] = ss[f"ci_{k}"]
    ss.editing = False


def check_in():
    editing = ss.get("editing")
    for k in CHECK_IN:
        ss.setdefault(f"ci_{k}", ss[f"f_{k}"])
    st.html('<div class="hero ci-hero"><h1>' + ("Edit your details" if editing else "Where would you like to study next?")
            + "</h1><p>Fill in your scores once. The board then lists the programs in our database "
              "and shows how close you are to each one.</p></div>")
    with st.container(key="checkin"), st.form("checkin_form", border=False):
        st.html('<div class="ci-top"><span>PASSPORT CHECK-IN</span><span>TPE → ?</span></div>')
        a, b = st.columns(2)
        a.number_input("GPA", 0.0, 5.0, step=0.1, key="ci_gpa")
        b.number_input("GPA scale (e.g. 4.3)", 1.0, 5.0, step=0.1, key="ci_gpa_scale")
        a, b = st.columns(2)
        a.number_input("IELTS overall", 0.0, 9.0, step=0.5, key="ci_ielts")
        b.number_input("IELTS lowest band", 0.0, 9.0, step=0.5, key="ci_ielts_low")
        a, b = st.columns(2)
        a.text_input("Program you want", key="ci_field", placeholder="e.g. MS Data Science, MBA (empty = any)")
        b.text_input("Countries", key="ci_countries", placeholder="e.g. UK, Australia (or Any)")
        st.number_input("Budget per year in TWD (compared with tuition)", 0, 10_000_000, step=50_000, key="ci_budget")
        if editing:
            a, b = st.columns(2)
            a.form_submit_button("Check in  →", type="primary", on_click=finish_check_in, width="stretch")
            b.form_submit_button("Cancel", on_click=lambda: ss.update(editing=False), width="stretch")
        else:
            st.form_submit_button("Check in  →", type="primary", on_click=finish_check_in, width="stretch")
    st.caption("No scores yet? Load a test profile in the sidebar to try the board.")


def board_rows():
    """Rows from the decision model (decision.match: MCP + rules, no LLM). Runs again only
    when the profile changes."""
    key = json.dumps(profile(), sort_keys=True, default=str)
    if ss.get("board_key") != key:
        t0 = time.perf_counter()
        with st.spinner("Updating your board…"):
            result = decision.match(profile())
        result["profile"], result["seconds"] = profile(), round(time.perf_counter() - t0, 2)
        ss.board_all = not result["matched"]
        ss.board_ctx = result
        ss.board_programs = result["programs"]
        ss.board_key = key
    return ss.board_ctx["rows"]


def flaps(text, cls=""):
    """Letters on split-flap tiles (CSS only, no images or scripts)."""
    return f'<span class="flap {cls}">' + "".join(f"<i>{esc(c) if c != ' ' else '&nbsp;'}</i>" for c in text) + "</span>"


@st.dialog("Program details", width="large")
def boarding_pass(pid):
    program = ss.board_programs[pid]
    ctx = ss.board_ctx
    today, schol = date.fromisoformat(ctx["today"]), coordinator.load_scholarships()
    d = decision.decide(program, ctx["profile"], schol, today)
    card = {**program, **system2.assess(program, ctx["profile"], schol, today), "tier": d["tier"],
            "tier_given": d["tier"], "why": "", "url": program["official_url"],  # why: shown below
            "city": system2.city_name(program), "currency": program["tuition_currency"],
            "tuition": program["tuition_amount"]}
    program_card(card, "board")
    st.html(f'<div class="fit"><div class="fit-h">WHY {d["tier"].upper()}?</div>'
            f'<div class="fit-rule">{esc(decision.why(d))}</div>'
            f'<div class="fit-path"><label>DECISION PATH</label>{esc(decision.path(d))}</div>'
            f'<div class="fit-sub">Status {esc(d["status"])}: {esc(d["status_detail"])}</div>'
            f'<div class="fit-note">Worked out by fixed rules from the official data and your scores '
            f'(rule {d["rule"]} of the decision model). No AI was used.</div></div>')
    in_plan = pid in ss.plan_ids
    if d["status"] == "CLOSED":
        st.caption("The deadline has passed, so this program can't go into My plan.")
    elif st.button("Remove from my plan" if in_plan else "Add to my plan",
                   icon=":material/event_busy:" if in_plan else ":material/event_available:", key=f"plan_{pid}"):
        set_plan([i for i in ss.plan_ids if i != pid] if in_plan else ss.plan_ids + [pid])
        st.rerun()  # close the dialog; the board and My plan show the change
    advisor_panel(program, d, ctx["profile"], schol, today)


def set_plan(ids):
    """Keep the My plan choices in the session and in the Student Profile store (MCP)."""
    ss.plan_ids = ids
    try:
        coordinator.save_profile(ss.uid, {"plan": ids})
    except Exception as e:  # the plan still works for this session
        st.toast(f"My plan could not be saved: {e}", icon=":material/error:")


def plan_section(rows):
    """My plan: steps counted back from each chosen program's deadline (planner.py, no LLM)."""
    on_board = {d["id"]: d for d in rows}
    chosen = [on_board[i] for i in ss.plan_ids if i in on_board]
    missing = [i for i in ss.plan_ids if i not in on_board]
    plan = planner.build(chosen, ss.board_programs, date.fromisoformat(ss.board_ctx["today"]))
    today = date.fromisoformat(ss.board_ctx["today"])
    with st.container(key="myplan"):
        st.html('<div class="itin-h">My plan</div><div class="itin-sub">ITINERARY · COUNTED BACK FROM EACH DEADLINE · '
                'RULES IN CONFIG.PY · NO AI</div>')
        if not chosen:
            st.caption("Open a program on the board and press **Add to my plan**. Your steps appear here.")
        else:
            cols = st.columns(min(len(chosen), 4))
            for n, d in enumerate(chosen):
                cols[n % len(cols)].button(f"✕  Remove {d['school']}", key=f"unplan_{d['id']}", width="stretch",
                                           on_click=set_plan, args=([i for i in ss.plan_ids if i != d["id"]],))
            stops = [f'<li class="today"><span class="d">TODAY · {ticket_date(today)}</span>'
                     '<span class="n">YOUR JOURNEY STARTS HERE</span></li>']
            for x in plan["steps"]:
                days = (date.fromisoformat(x["date"]) - today).days
                when = "TODAY" if days == 0 else f"IN {days} DAYS"
                late = (f'<span class="late">LATE · was due {ticket_date(x["due"])}</span>' if x["late"] else "")
                stops.append(f'<li class="{x["kind"]}"><span class="d">{ticket_date(x["date"])}</span>'
                             f'<span class="t">{esc(x["task"])}</span><span class="n">{when}</span>{late}</li>')
            st.html(f'<ol class="tl">{"".join(stops)}</ol>')
            for note in plan["notes"]:
                st.caption(note)
            if plan["steps"]:
                st.download_button("Add my plan to calendar (.ics)", planner.ics(plan), file_name="my-plan.ics",
                                   mime="text/calendar", on_click="ignore", icon=":material/calendar_month:")
        if missing:
            st.caption(f"{len(missing)} program(s) in your plan are not on this board (your details changed). "
                       "They come back when they match again.")


ADVICE_LANGS = {"English": "English", "中文": "Traditional Chinese (繁體中文)"}
STAMP_WORD = {"pass": "PASS", "revised": "REVISED", "failed": "FAILED"}


def advisor_llm(mode, system, messages, mock):
    """The model call for advisor.ask(): logged like every other call, with its token counts."""
    e = run_and_log(mode, messages, system=system, mock=mock, label="Ask the advisor")
    if e is None:
        return None
    return e["output"], {"input_tokens": e.get("input_tokens"), "output_tokens": e.get("output_tokens"),
                         "usage_note": e.get("usage_note")}


def advisor_panel(program, d, prof, schol, today):
    """The only AI on the board: one click, one program, checked, then cached."""
    pid = program["id"]
    st.html('<div class="brief-h">ASK THE ADVISOR <small>· the only AI on this board · checked by Fact-check, '
            'Feasibility and Guardrail · saved after the first answer</small></div>')
    left, right = st.columns([1, 2.2], vertical_alignment="center")
    lang = left.segmented_control("Language", list(ADVICE_LANGS), default="English", key=f"alang_{pid}",
                                  label_visibility="collapsed") or "English"
    rkey = f"advres_{pid}_{lang}"
    if right.button("Ask the advisor", icon=":material/support_agent:", key=f"ask_{pid}_{lang}", type="primary"):
        with st.spinner("The advisor is writing, then three agents check it…"):
            ss[rkey] = advisor.ask(advisor_llm, program, prof, schol, d, today, ss.provider, ss.model,
                                   ADVICE_LANGS[lang])
    r = ss.get(rkey)
    if not r:
        return
    stamps = " ".join(f'<span class="adv-stamp s-{v["status"]}">{a.upper()} · {STAMP_WORD[v["status"]]}'
                      f'{" ×" + str(v["revisions"]) if v["revisions"] else ""}</span>'
                      for a, v in r["verification"].items())
    ok = all(v["status"] != "failed" for v in r["verification"].values())
    label = ("AI ADVICE, CHECKED" if ok else "AI ADVICE · CHECK FAILED") + (" · CACHED" if r["cached"] else "")
    st.html(f'<div class="adv"><div class="adv-h"><span class="adv-label">{label}</span>{stamps}</div>'
            f'<div class="brief">{esc(r["text"]).replace(chr(10), "<br>")}</div></div>')  # HTML, not Markdown: no $ escaping
    issues = [x for v in r["verification"].values() for x in v["issues"]]
    if issues:
        st.html('<div class="bp-fail"><span class="redstamp">CHECK FAILED</span><ul>'
                + "".join(f"<li>{esc(x)}</li>" for x in issues) + "</ul></div>")
    first = r.get("first") or {}
    ft = first.get("tokens") or {}
    first_txt = (f"{first.get('llm_calls')} AI call{'s' if first.get('llm_calls') != 1 else ''}, "
                 f"{ft.get('input', 0):,} + {ft.get('output', 0):,} tokens, {first.get('seconds')} s")
    if r["cached"]:
        st.caption(f"Saved advice from {r['saved_at'].replace('T', ' ')}: 0 AI calls, 0 tokens, "
                   f"{r['seconds'] * 1000:.0f} ms. The first answer took {first_txt}.")
    else:
        note = f" (tokens: {r['usage_note']})" if r.get("usage_note") else ""
        st.caption(f"{first_txt}{note}. "
                   + ("Saved: the same question for the same data is answered from the cache."
                      if r.get("saved") else "Not saved, because a check failed: the next click asks again."))


# ---- board display (words and layout only; the decision model's codes and numbers are unchanged)
CHANCE = {"Safety": "Likely to get in", "Target": "Within reach", "Dream": "A stretch"}
STATUS_TEXT = {  # internal status code -> (what the student reads, css class)
    "ON TIME": ("✓ Ready to apply", "ok"),
    "DELAYED": ("⚠ Needs work", "work"),
    "CHECK OFFICIAL PAGE": ("? Check official page", "check"),
    "CLOSED": ("✕ Closed", "closed"),
}
UNSTATED_TEXT = {"IELTS overall": "IELTS not stated", "IELTS lowest band": "IELTS band not stated",
                 "tuition": "tuition not published", "deadline": "deadline not published"}


def status_reason(d):
    """The one main reason shown after the status (the full list is on the details page)."""
    if d["status"] == "CLOSED":
        return "deadline passed"
    academic = sorted((g for g in d["gaps"] if g["academic"]), key=lambda g: -g["short"])
    if academic:
        return academic[0]["text"]
    if d["status"] == "DELAYED" and d["budget"]["state"] == "over":
        return "tuition over budget"
    if d["unstated"]:
        return UNSTATED_TEXT.get(d["unstated"][0], f"{d['unstated'][0]} not stated")
    return ""


def academic_note(d):
    """Small line of the Chance box: this program's academic gaps, as decision.py computed them."""
    gaps = [g["text"] for g in d["gaps"] if g["academic"]]
    if gaps:
        return " · ".join(gaps)
    missing = [UNSTATED_TEXT[u] for u in d["unstated"] if u.startswith("IELTS")]
    if missing:
        return f"met where stated ({missing[0]})"
    return "all academic requirements met"


def budget_cell(d):
    """(main line, small line, css state) for the Budget cell."""
    b = d["budget"]
    if b["state"] == "not_stated":
        return "? not published", "check official page", "not_stated"
    main = "✓ within" if b["state"] == "within" else f"✗ {b['over_text']} over"
    return main, f"{money_short(d['cost_twd'])} per year", b["state"]


def deadline_cell(d):
    """(main line, small line, urgency css) for the Deadline cell."""
    days = d["days_left"]
    if not d["deadline"]:
        return "Not published", "check official page", "none"
    if days < 0:
        return ticket_date(d["deadline"]).title(), "closed", "closed"
    left = "today" if days == 0 else f"{days} day{'s' if days != 1 else ''} left"
    return ticket_date(d["deadline"]).title(), left, "urgent" if days <= 30 else "soon" if days <= 90 else "later"


def money_short(twd):
    return f"NT${twd / 1e6:.2f}M" if twd >= 1e6 else f"NT${twd / 1e3:.0f}K"


def decision_tree_help():
    """The decision model as two small trees, in the words the student sees (docs/decision_model.md)."""
    ielts, gpa = f"{config.IELTS_CLOSABLE_GAP:g}", f"{config.GPA_CLOSABLE_GAP_POINTS * 100:g}"
    node = 'node [shape=box, style="rounded,filled", fillcolor="#FFFFFF", color="#D6CCBA", fontname="Helvetica", fontsize=11]'
    st.caption("Fixed rules, not AI: the same scores always give the same board. Thresholds come from config.py.")
    st.markdown("**1 · Chance** (from your IELTS, GPA and the tuition)")
    st.graphviz_chart(f"""digraph {{ rankdir=TB; bgcolor="transparent"; {node}; edge [fontname="Helvetica", fontsize=10, color="#6B6B72"];
      a [label="Do you meet every requirement\n(IELTS, lowest band, GPA if stated)\nand is the tuition within budget,\nwith IELTS and tuition stated?"];
      b [label="Do you meet every academic requirement\n(IELTS, lowest band, GPA)?"];
      c [label="Is every academic gap small enough to close?\nIELTS at most {ielts} short\nGPA at most {gpa} percentage points below"];
      r1 [label="Likely to get in\n(Safety, R1)", fillcolor="#E3F1E8", color="#2E7D4F"];
      r2 [label="Within reach\n(Target, R2)\nover budget or IELTS/tuition not stated", fillcolor="#E4ECF8", color="#2F5DA8"];
      r3 [label="Within reach\n(Target, R3)", fillcolor="#E4ECF8", color="#2F5DA8"];
      r4 [label="A stretch\n(Dream, R4)", fillcolor="#EEE8F7", color="#6B4FA0"];
      a -> r1 [label=" yes"]; a -> b [label=" no"]; b -> r2 [label=" yes"]; b -> c [label=" no"];
      c -> r3 [label=" yes"]; c -> r4 [label=" no"]; }}""", width="stretch")
    st.markdown("**2 · Status** (checked in this order; the first that applies is shown)")
    st.graphviz_chart(f"""digraph {{ rankdir=TB; bgcolor="transparent"; nodesep=0.5; {node}; edge [fontname="Helvetica", fontsize=10, color="#6B6B72"];
      {{ rank=same; d1; d2; d3; s4; }}  {{ rank=same; s1; s2; s3; }}
      d1 [label="Deadline passed?"]; d2 [label="A stated requirement\nnot met (incl. budget)?"];
      d3 [label="IELTS, lowest band, tuition\nor deadline not published?"];
      s1 [label="✕ Closed", fillcolor="#F8E3DF", color="#C8442F"]; s2 [label="⚠ Needs work", fillcolor="#FBEFD9", color="#D9902A"];
      s3 [label="? Check official page", fillcolor="#E6ECF3", color="#6F86A6"]; s4 [label="✓ Ready to apply", fillcolor="#E3F1E8", color="#2E7D4F"];
      d1 -> s1 [label=" yes"]; d1 -> d2 [label=" no"]; d2 -> s2 [label=" yes"]; d2 -> d3 [label=" no"];
      d3 -> s3 [label=" yes"]; d3 -> s4 [label=" no"]; }}""", width="stretch")
    st.caption("Budget = tuition only, the same for every program; scholarships never count. Open a program to see "
               "the exact path it took. Full description: docs/decision_model.md.")


def board_area():
    if not checked_in() or ss.get("editing"):
        check_in()
        return
    try:
        rows = board_rows()
    except Exception as e:
        st.error(f"The board could not reach the program database (MCP): {e}")
        return
    ctx, pr = ss.board_ctx, ss.board_ctx["profile"]
    left, right = st.container(key="boardfor").columns([4, 1], vertical_alignment="center")
    left.html(f'<div class="fb-for">Showing programs for <b>GPA {pr.get("gpa")}/{pr.get("gpa_scale")}</b> · '
              f'<b>IELTS {pr.get("ielts")}</b> (lowest band {pr.get("ielts_low")}) · '
              f'<b>NT${int(pr.get("budget") or 0):,}</b>/yr · {esc(pr.get("field") or "any program")} · '
              f'{esc(pr.get("countries") or "any country")}</div>')
    right.button("Edit my details", icon=":material/edit:", on_click=open_check_in, width="stretch")
    st.html(f'<div class="fb-top"><div><span class="fb-title">{flaps("DEPARTURES")}</span>'
            '<span class="fb-sub">Your programs, worked out from official data. Click a card for details '
            'and what to do next.</span></div>'
            '<div class="fb-right"><span class="fb-badge" title="Chance, budget, deadline and status come from '
            'MCP + fixed rules. The AI is only used when you press Ask the advisor.">0 AI CALLS</span>'
            f'<span class="fb-clock">TODAY {ticket_date(ctx["today"])}</span></div></div>')
    if ss.board_all:
        st.info("No program in our database matches your program and countries, so every program is listed.")
    group = None
    for d in rows:
        p = ss.board_programs[d["id"]]
        g = "CLOSED" if d["status"] == "CLOSED" else d["tier"]
        if g != group:
            group = g
            count = sum(1 for x in rows if ("CLOSED" if x["status"] == "CLOSED" else x["tier"]) == g)
            label = "Closed" if g == "CLOSED" else f"{g} · {CHANCE[g]}"
            help_text = decision.TIER_HELP.get(g, "The deadline has passed.")
            st.html(f'<div class="fb-sec"><span class="pill t-{g.lower()}">{esc(label)}</span>'
                    f'<span>{esc(help_text)}</span><small>{count} program{"s" if count > 1 else ""}</small></div>')
        code = d["city_code"] or CITY_CODE.get(d["city"], d["city"][:3].upper())
        b_main, b_small, b_state = budget_cell(d)
        dl_main, dl_small, urgency = deadline_cell(d)
        s_text, s_cls = STATUS_TEXT[d["status"]]
        reason = status_reason(d)
        full = f'{d["school"]} · {d["program"]} · {d["city"]}, {d["country"] or ""}'
        with st.container(key=f"flight_{d['id']}"):
            st.html(
                f'<div class="fb-card s-{s_cls}">'
                f'<div class="fb-l1" title="{esc(full)}"><span class="fb-code">{flaps(code)}</span>'
                f'<span class="fb-name"><b>{esc(d["school"])}</b><small>{esc(d["program"])}</small></span>'
                f'{"<span class=inplan>★ In my plan</span>" if d["id"] in ss.plan_ids else ""}'
                '<span class="fb-view">›</span></div>'
                '<div class="fb-l2">'
                f'<div class="cell" title="{esc(academic_note(d))}"><label>Chance</label>'
                f'<b class="c-{d["tier"].lower()}">{CHANCE[d["tier"]]}</b><small>{esc(academic_note(d))}</small></div>'
                f'<div class="cell"><label title="Tuition per year compared with your budget (tuition only, the same '
                f'for every program; living costs are on the details page). Scholarships never count.">Budget ⓘ</label>'
                f'<b class="b-{b_state}">{esc(b_main)}</b><small>{esc(b_small)}</small></div>'
                f'<div class="cell"><label>Deadline</label><b class="d-{urgency}">{esc(dl_main)}</b>'
                f'<small class="d-{urgency}">{esc(dl_small)}</small></div>'
                '</div>'
                f'<div class="fb-l3" title="{esc(d["status_detail"])}"><b class="st st-{s_cls}">{esc(s_text)}</b>'
                f'{f"<span> · {esc(reason)}</span>" if reason else ""}</div>'
                '</div>')
            if st.button(f"Open details: {p['school']}", key=f"open_{d['id']}"):
                for k in [k for k in ss if str(k).startswith(f"advres_{d['id']}_")]:
                    del ss[k]  # a fresh dialog shows the button again (a second click uses the cache)
                boarding_pass(d["id"])
    calls = [t for t in ctx["trace"] if coordinator.is_call(t)]
    started = sum(1 for t in ctx["trace"] if t.get("tool") == coordinator.STARTED)
    reused = len(ctx["trace"]) - len(calls) - started
    servers = (f"{started} server{'s' if started != 1 else ''} started" if started
               else f"{reused} session{'s' if reused != 1 else ''} reused")
    asked = sum(1 for e in ss.log if e["mode"].startswith("Advisor"))
    st.html(f'<div class="fb-foot"><span>This board used 0 AI calls · Ask the advisor: {asked} AI call'
            f'{"" if asked == 1 else "s"}</span>'
            f'<span>MCP: {len(calls)} calls · {servers} · {ctx["seconds"]:.1f} s</span>'
            f'<span>{"Demo data" if programs_are_demo() else "Official data · checked by hand"}</span></div>')
    with st.expander("How is this worked out? (the decision model)"):
        decision_tree_help()
    plan_section(rows)



# ---------------------------------------------------------------- chat
FLIGHT_PATH = (
    '<div class="flightpath" aria-hidden="true">'
    '<span class="dot"></span><span class="tpe">TPE</span><span class="jet">✈</span></div>'
)


def message_box(where):
    # One key per place (pinned bottom bar or under the route cards).
    return st.chat_input("Message the advisor… (attach an SOP with the paperclip)",
                         accept_file=True, file_type=["txt", "md"], key=f"message_{where}")


def chat_area():
    """Returns what was sent from the inline message box (empty state only)."""
    sent = None
    slot = st.empty()  # holds the empty state; cleared explicitly so no ticket lingers
    if ss.chat or ss.pending:
        slot.empty()
    else:
        with slot.container():
            st.html('<div class="hero"><h1>Where would you like to study next?</h1>'
                    f"<p>Your journey starts today.</p>{FLIGHT_PATH}</div>")
            for row in (0, 2):  # two rows, so the cards in a row line up
                cols = st.columns(2, gap="medium")
                for j in (row, row + 1):
                    with cols[j - row], st.container(key=f"route_{j}"):
                        st.html(
                            f'<div class="route-top"><span>ROUTE <b>{j + 1:02d}</b></span><span>TPE → ?</span></div>'
                            '<div class="route-stub"><div class="route-code"></div><span class="route-board">BOARD →</span></div>'
                        )
                        if st.button(SUGGESTIONS[j], key=f"sugg_{j}", width="stretch"):
                            queue(SUGGESTIONS[j])
                            st.rerun()
            # with no messages yet the box sits right under the cards, not at the bottom of the window
            sent = message_box("inline")
    with st.container(key=f"conv_{ss.conv_id}"):
        for i, m in enumerate(ss.chat):
            render_message(i, m)
        i = ss.pop("scroll_to_answer", None)
        if i is not None and i < len(ss.chat):
            scroll_to(f"msg_bot_{i}", ss.chat[i]["id"], repeats=30)  # ~3.6 s while fonts/layout settle
        if ss.pending:
            process_pending()
        if ss.chat:
            with st.container(key="newchat"):
                st.button("New chat", icon=":material/add_comment:", on_click=start_new_chat)
    return sent


empty_state = not ss.chat and not ss.pending
def page_layout():
    if not ss.legacy_chat:
        board_area()
        return None
    if ss.compare:  # full width for the two answers side by side
        return chat_area()
    main, side = st.columns([2.7, 1], gap="large")
    with main:
        sent = chat_area()
    with side, st.container(key="itinerary"):
        plan_panel()
    return sent


sent = page_layout()
if not empty_state and ss.legacy_chat:
    sent = message_box("bottom")  # pinned to the bottom once the conversation has started
if sent:
    text = sent if isinstance(sent, str) else (sent.text or "")
    files = [] if isinstance(sent, str) else list(sent.files or [])
    file = (files[0].name, files[0].read().decode("utf-8", errors="ignore")) if files else None
    if text.strip() or file:
        queue(text.strip(), file)
        st.rerun()
