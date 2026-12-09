"""The model call, shared by the app (System 1 and System 2) and scripts/run_tests.py.

Moved here unchanged from app.py so the test harness can call the same code
without Streamlit. Keys are passed in, never printed or logged.
"""

import time

TIMEOUT_S = 60  # per model call; the SDKs' own automatic retries are off, so a call never waits longer


def is_timeout(error):
    """True for the timeout errors of the OpenAI, Anthropic and Google SDKs."""
    names = {type(e).__name__ for e in (error, getattr(error, "__cause__", None)) if e}
    return any("Timeout" in n for n in names) or "timed out" in str(error).lower()


def chat(provider, model, key, temp, messages, system, mock=None):
    """messages: list of {"role": "user"|"assistant", "content": str}.
    mock: optional function giving the Mock provider's reply (used by System 2)."""

    if provider.startswith("Mock"):
        time.sleep(0.3)
        if mock:
            return mock()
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
        client = OpenAI(api_key=key, base_url=base_url, timeout=TIMEOUT_S, max_retries=0)
        args = dict(
            model=model,
            messages=[{"role": "system", "content": system}] + messages,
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

        client = anthropic.Anthropic(api_key=key, timeout=TIMEOUT_S, max_retries=0)
        resp = client.messages.create(
            model=model,
            max_tokens=2500,
            temperature=temp,
            system=system,
            messages=messages,
        )
        return "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")

    if provider == "Google (Gemini)":
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=TIMEOUT_S * 1000))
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
                system_instruction=system, temperature=temp
            ),
        )
        return resp.text

    raise ValueError(f"Unknown provider: {provider}")
