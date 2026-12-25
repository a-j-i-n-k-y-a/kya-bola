"""Kya Bola? step 1: understand an errand and read it back.

1. You type what is needed (Marathi, Hindi, English or a mix)
2. Sarvam 105B turns it into a clear errand
3. This code checks what is missing
4. Bulbul reads it back in Marathi -> readback.wav

Run:  python3 understand_errand.py "Fan is broken, ask Ramesh to come tomorrow 2 to 3 pm, try for 1500"
Needs the SARVAM_API_KEY environment variable.
"""
import base64
import json
import os
import sys
import urllib.error
import urllib.request

BASE = "https://api.sarvam.ai"
NEEDED = {
    "repair": ["problem", "when"],
    "doctor": ["person", "when"],
    "travel": ["person", "destination", "when"],
    "reminder": ["person", "problem", "when"],
}
INSTRUCTIONS = """You take errands for a family by phone. Reply with one JSON object and nothing else:
{"type": "repair | doctor | travel | reminder | other",
 "problem": text or null, "person": who it is for or null,
 "contact": who to call or null, "destination": text or null,
 "when": text or null, "target_price": number or null,
 "readback_mr": "one short, polite Marathi sentence in Devanagari that repeats the errand and asks if it is correct"}
Use null for anything not said. Never guess a name, time or price."""


def call_sarvam(path, body):
    key = os.environ.get("SARVAM_API_KEY")
    if not key:
        sys.exit("SARVAM_API_KEY is not set.")
    request = urllib.request.Request(
        BASE + path,
        data=json.dumps(body).encode(),
        headers={
            "api-subscription-key": key,
            "Content-Type": "application/json",
            "User-Agent": "kya-bola/0.1",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        sys.exit(f"Sarvam returned {error.code}: {error.read().decode()[:400]}")
    except urllib.error.URLError as error:
        sys.exit(f"Could not reach Sarvam: {error.reason}")


def understand(text):
    reply = call_sarvam("/v1/chat/completions", {
        "model": "sarvam-105b",
        "messages": [
            {"role": "system", "content": INSTRUCTIONS},
            {"role": "user", "content": text},
        ],
        "reasoning_effort": None,
        "temperature": 0.1,
    })
    content = reply["choices"][0]["message"]["content"] or ""
    try:
        return json.loads(content[content.index("{"):content.rindex("}") + 1])
    except ValueError:
        sys.exit(f"Expected JSON from Sarvam 105B, got: {content[:400]}")


def find_missing(errand):
    return [field for field in NEEDED.get(errand.get("type"), []) if not errand.get(field)]


def speak(text, path="readback.wav"):
    reply = call_sarvam("/text-to-speech", {
        "text": text,
        "target_language_code": "mr-IN",
        "model": "bulbul:v4-flash",
        "speaker": "nilesh_mr_conversation",
    })
    with open(path, "wb") as file:
        file.write(base64.b64decode(reply["audios"][0]))
    return path


def main():
    text = " ".join(sys.argv[1:]).strip()
    if not text:
        sys.exit('Say what is needed, for example: python3 understand_errand.py "The tap is leaking"')
    errand = understand(text)
    print(json.dumps(errand, ensure_ascii=False, indent=2))
    missing = find_missing(errand)
    print("Still need to ask:", ", ".join(missing) if missing else "nothing")
    if errand.get("readback_mr"):
        print("Read back saved to", speak(errand["readback_mr"]))


if __name__ == "__main__":
    main()
