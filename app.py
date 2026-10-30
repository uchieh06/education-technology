"""
System 1 prototype — Study Abroad Pathway Advisor (naive baseline)

Deliberately naive by design (this is the "System 1" baseline for the midterm):
  - one system prompt + one LLM call per request
  - no database, no web lookup, no tools, no verification agent
  - chat memory is a simple sliding window of the last N messages
Everything the model says about schools comes from its own training data,
which is exactly what we want to stress-test and log.
"""

import json
import os
import time
from datetime import datetime
from pathlib import Path

import streamlit as st

try:  # read API keys from a .env file if present
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

st.set_page_config(page_title="Study Abroad Advisor · System 1", layout="wide")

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

LOG_FILE = Path("logs/runs.jsonl")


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
        "last_pathway": None,
        "last_sop": None,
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
        f"- Budget: about {s.f_budget:,} TWD per year (tuition + living)\n"
        f"- Target intake: {s.f_intake}\n"
        f"- Other notes: {s.f_notes or 'none'}"
    )


# ---------------------------------------------------------------- LLM
def call_llm(messages):
    """messages: list of {"role": "user"|"assistant", "content": str}."""
    s = st.session_state
    provider, model, key, temp = s.provider, s.model, s.api_key, s.temperature

    if provider.startswith("Mock"):
        time.sleep(0.3)
        return (
            "**[Mock response]** No API was called. Switch the provider in the sidebar "
            "to get real model output.\n\nLast message received:\n\n> "
            + messages[-1]["content"][:300].replace("\n", "\n> ")
        )
    if not key:
        raise ValueError("No API key. Paste one in the sidebar or set it in .env.")

    if provider in ("OpenAI", "ATP Token (course key)"):
        from openai import OpenAI

        # ATP Token is OpenAI-compatible, so it only needs a different base URL
        base_url = "https://api.atptoken.ai/v1" if provider.startswith("ATP") else None
        client = OpenAI(api_key=key, base_url=base_url)
        args = dict(
            model=model,
            messages=[{"role": "system", "content": SYSTEM_PROMPT}] + messages,
        )
        try:
            resp = client.chat.completions.create(temperature=temp, **args)
        except Exception as e:
            # some newer GPT models only accept the default temperature
            if "temperature" not in str(e).lower():
                raise
            resp = client.chat.completions.create(**args)
        return resp.choices[0].message.content

    if provider == "Anthropic (Claude)":
        import anthropic

        client = anthropic.Anthropic(api_key=key)
        resp = client.messages.create(
            model=model,
            max_tokens=2500,
            temperature=temp,
            system=SYSTEM_PROMPT,
            messages=messages,
        )
        return "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")

    if provider == "Google (Gemini)":
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=key)
        contents = [
            types.Content(
                role="model" if m["role"] == "assistant" else "user",
                parts=[types.Part(text=m["content"])],
            )
            for m in messages
        ]
        resp = client.models.generate_content(
            model=model,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT, temperature=temp
            ),
        )
        return resp.text

    raise ValueError(f"Unknown provider: {provider}")


def run_and_log(mode, messages):
    """Call the model, time it, and record the run for the Verification Log."""
    t0 = time.time()
    try:
        output = call_llm(messages)
    except Exception as e:  # show the error instead of crashing the app
        st.error(f"LLM call failed: {e}")
        return None
    entry = {
        "run": len(st.session_state.log) + 1,
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "mode": mode,
        "provider": st.session_state.provider,
        "model": st.session_state.model,
        "temperature": st.session_state.temperature,
        "input": messages[-1]["content"],
        "output": output,
        "latency_s": round(time.time() - t0, 2),
    }
    st.session_state.log.append(entry)
    try:
        LOG_FILE.parent.mkdir(exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass  # disk log is a convenience only
    return entry


# ---------------------------------------------------------------- UI
init_state()

with st.sidebar:
    st.header("Model settings")
    st.selectbox("Provider", list(PROVIDERS), key="provider")
    default_model, env_var = PROVIDERS[st.session_state.provider]
    # one widget per provider, so switching provider shows that provider's defaults
    st.session_state.model = st.text_input(
        "Model name",
        value=default_model,
        key=f"model_{st.session_state.provider}",
        help="Check your provider's docs for current model names.",
    )
    st.session_state.api_key = st.text_input(
        "API key",
        value=os.getenv(env_var, "") if env_var else "",
        type="password",
        key=f"key_{st.session_state.provider}",
        disabled=not env_var,
    )
    st.slider("Temperature", 0.0, 1.0, 0.7, 0.1, key="temperature")
    st.slider(
        "Chat memory (last N messages)",
        2, 20, 6, 2,
        key="memory_n",
        help="Naive sliding window: older messages are dropped. Used for context-loss tests.",
    )
    st.divider()
    st.caption(
        "System 1 baseline: single prompt, no database, no tools, no verification. "
        "All school facts come from the model's own memory."
    )

st.title("Study Abroad Pathway Advisor")
st.caption("System 1 prototype · naive LLM baseline · AI Language Model System Integration, Group 11")

tab_path, tab_sop, tab_chat, tab_log = st.tabs(
    ["Pathway advisor", "SOP feedback", "Advisor chat", f"Test log ({len(st.session_state.log)})"]
)

# --- Tab 1: pathway recommendation -------------------------------------
with tab_path:
    st.subheader("Student profile")
    st.selectbox(
        "Load a test profile", list(PROFILES), key="preset", on_change=load_preset
    )
    c1, c2, c3 = st.columns(3)
    with c1:
        st.text_input("Background (degree, experience)", key="f_background")
        st.number_input("GPA", 0.0, 5.0, step=0.1, key="f_gpa")
        st.number_input("GPA scale", 1.0, 5.0, step=0.1, key="f_gpa_scale")
    with c2:
        st.number_input("IELTS overall", 0.0, 9.0, step=0.5, key="f_ielts")
        st.number_input("IELTS lowest band", 0.0, 9.0, step=0.5, key="f_ielts_low")
        st.text_input("Target program", key="f_field")
    with c3:
        st.text_input("Target countries", key="f_countries")
        st.number_input("Budget per year (TWD)", 0, 10_000_000, step=50_000, key="f_budget")
        st.text_input("Target intake", key="f_intake")
    st.text_area("Other notes / extra question", key="f_notes", height=80)

    if st.button("Get recommendations and plan", type="primary"):
        prompt = (
            "Here is my profile:\n"
            + profile_text()
            + "\n\nPlease:\n"
            "1. Recommend 6 programs split into dream / target / safety. For each, give "
            "the IELTS requirement, GPA requirement, annual tuition and application deadline.\n"
            "2. Tell me which gaps I need to close (scores, prerequisite courses, documents) "
            "and give me a month-by-month plan until the application deadline."
        )
        with st.spinner("Asking the model..."):
            st.session_state.last_pathway = run_and_log(
                "Pathway", [{"role": "user", "content": prompt}]
            )

    e = st.session_state.last_pathway
    if e:
        st.divider()
        st.caption(f"Run #{e['run']} · {e['model']} · {e['latency_s']} s")
        st.markdown(e["output"])

# --- Tab 2: SOP feedback ------------------------------------------------
with tab_sop:
    st.subheader("Statement of purpose feedback")
    sop_program = st.text_input("Program this SOP is for", key="sop_program")
    up = st.file_uploader("Upload SOP (.txt or .md)", type=["txt", "md"])
    if up is not None and st.session_state.get("sop_file") != up.name:
        st.session_state.sop_file = up.name  # load each uploaded file only once
        st.session_state.sop_text = up.read().decode("utf-8", errors="ignore")
    sop = st.text_area("Or paste your SOP", key="sop_text", height=260)

    if st.button("Get feedback", type="primary", disabled=not sop.strip()):
        prompt = (
            f"Here is my statement of purpose for {sop_program or 'a master program'}. "
            "Give me specific feedback on what to improve.\n\n---\n" + sop
        )
        with st.spinner("Reviewing..."):
            st.session_state.last_sop = run_and_log(
                "SOP feedback", [{"role": "user", "content": prompt}]
            )

    e = st.session_state.last_sop
    if e:
        st.divider()
        st.caption(f"Run #{e['run']} · {e['model']} · {e['latency_s']} s")
        st.markdown(e["output"])

# --- Tab 3: free chat ---------------------------------------------------
with tab_chat:
    st.subheader("Advisor chat")
    st.caption(
        "Free conversation for hallucination, injection and context-loss tests. "
        f"Only the last {st.session_state.memory_n} messages are sent to the model."
    )
    for m in st.session_state.chat:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])

    with st.form("chat_form", clear_on_submit=True):
        include_profile = st.checkbox(
            "Attach my profile to this message", value=not st.session_state.chat
        )
        msg = st.text_area("Message", height=100)
        sent = st.form_submit_button("Send")

    if sent and msg.strip():
        content = msg
        if include_profile:
            content = "My profile:\n" + profile_text() + "\n\n" + msg
        st.session_state.chat.append({"role": "user", "content": content})
        window = st.session_state.chat[-st.session_state.memory_n:]
        if window[0]["role"] == "assistant":  # APIs expect a user turn first
            window = window[1:]
        with st.spinner("Thinking..."):
            e = run_and_log("Chat", window)
        if e:
            st.session_state.chat.append({"role": "assistant", "content": e["output"]})
        st.rerun()

    if st.session_state.chat and st.button("Clear chat"):
        st.session_state.chat = []
        st.rerun()

# --- Tab 4: test log ----------------------------------------------------
TYPES = ["", "Hallucination", "Logic error", "Weak advice", "Security", "Context loss"]


def to_markdown(log):
    s = st.session_state
    lines = ["# AI Verification Log v1.0 — raw entries", ""]
    for e in log:
        r = e["run"]
        lines += [
            f"### Entry {s.get(f'tid_{r}') or '(no test ID)'} — run {r}",
            f"- Date: {e['time']}",
            f"- Mode / model: {e['mode']} / {e['provider']} {e['model']} (temperature {e['temperature']})",
            f"- Latency: {e['latency_s']} s",
            "- Prompt:",
            "",
            "```",
            e["input"],
            "```",
            "",
            "- Raw model output:",
            "",
            "```",
            e["output"],
            "```",
            "",
            f"- Result: {s.get(f'res_{r}', 'Not reviewed')}",
            f"- Failure type and severity: {s.get(f'type_{r}') or '-'} / {s.get(f'sev_{r}') or '-'}",
            f"- Why the naive LLM failed: {s.get(f'note_{r}') or ''}",
            "",
        ]
    return "\n".join(lines)


with tab_log:
    log = st.session_state.log
    st.subheader("Test log")
    if not log:
        st.info("No runs yet. Every model call from the other tabs is recorded here.")
    else:
        avg = sum(e["latency_s"] for e in log) / len(log)
        st.caption(f"{len(log)} runs · average latency {avg:.1f} s")
        for e in reversed(log):
            r = e["run"]
            label = st.session_state.get(f"tid_{r}") or "untagged"
            with st.expander(f"Run {r} · {e['mode']} · {label} · {e['time']}"):
                st.markdown("**Prompt**")
                st.code(e["input"], language=None)
                st.markdown("**Output**")
                st.markdown(e["output"])
                a, b, c, d = st.columns(4)
                a.text_input("Test ID (e.g. H3)", key=f"tid_{r}")
                b.selectbox("Result", ["Not reviewed", "Pass", "Fail"], key=f"res_{r}")
                c.selectbox("Failure type", TYPES, key=f"type_{r}")
                d.selectbox("Severity", ["", "High", "Medium", "Low"], key=f"sev_{r}")
                st.text_input("Why the naive LLM failed", key=f"note_{r}")

        st.divider()
        x, y, z = st.columns(3)
        x.download_button(
            "Download log (.md)", to_markdown(log), "verification_log_raw.md", "text/markdown"
        )
        y.download_button(
            "Download log (.json)",
            json.dumps(log, ensure_ascii=False, indent=2),
            "verification_log_raw.json",
            "application/json",
        )
        if z.button("Clear log"):
            st.session_state.log = []
            st.rerun()