"""The seven web calls to set up on the Sarvam agent. Prints them without the secret.

python agent/tools.py https://your-public-address
"""
import json
import sys

# load_caller and end_call get these from Sarvam. The other tools use the copies load_caller saved.
CONTEXT = {"on_start": {"caller": "system: user_identifier", "call_id": "system: interaction_id"},
           "run": {"caller": "variable: caller_ref", "call_id": "variable: call_ref"}}
CONTEXT["on_end"] = CONTEXT["on_start"]
DAY = "today, tomorrow, day_after, a weekday in English, or YYYY-MM-DD"
TIME = "24-hour HH:MM"
TOOLS = {
    "load_caller": ("on_start", "Find who is calling, and what is waiting for them.", {}),
    "save_errand": ("run", "Save a new errand, or add details to one that is not confirmed yet.", {
        "errand_id": "Leave empty for a new errand", "type": "repair, doctor, travel, reminder or other",
        "problem": "What is needed, in short English", "person": "Who it is for", "contact": "Who to call, in English letters",
        "destination": "Travel only", "day": DAY, "time": TIME, "target": "Price to try for, in rupees", "limit": "Highest price allowed, in rupees"}),
    "confirm_errand": ("run", "Confirm an errand after reading it back and hearing the answer.", {
        "errand_id": "Errand number", "caller_words": "The caller's exact answer"}),
    "list_errands": ("run", "List open errands and what is waiting for this caller.", {}),
    "update_errand": ("run", "Change a confirmed errand.", {
        "errand_id": "Errand number", "action": "quote, approve, reject, told_parent, done, not_done, did_not_come or cancel",
        "amount": "Price in rupees", "all_included": "true only if parts and visit charge are included", "day": DAY, "time": TIME}),
    "save_info": ("run", "Save a contact, or a message for the family.", {
        "kind": "contact or message", "name": "Contact name, in English letters", "trade": "Such as plumber", "phone": "10 digits",
        "text": "The message", "caller_words": "Their exact answer when asked if the number is right, or if you may pass the message on"}),
    "end_call": ("on_end", "Mark messages as heard.", {}),
}
if __name__ == "__main__":
    base = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "https://YOUR-PUBLIC-ADDRESS"
    for name, (runs, about, fields) in TOOLS.items():
        print(json.dumps({"name": name, "runs": runs, "description": about, "method": "POST", "url": f"{base}/tools/{name}",
                          "auth": "bearer token: TOOLS_SECRET from .env", "body": {**CONTEXT[runs], **fields}}, indent=2))
    print("\nFor load_caller, save the reply into variables: name -> caller_name, role -> caller_role, waiting, messages, say -> special_instruction, caller_ref, call_ref")
