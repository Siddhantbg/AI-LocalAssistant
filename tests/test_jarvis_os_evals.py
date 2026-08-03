"""Eval-style fixtures for JARVIS OS desktop intents (documented cases).

These are not full LLM evals; they verify tool selection catalog contains
the tools needed for core OS intents listed in ROADMAP.md.
"""

from jarvis.tools.registry import BUILTIN_TOOLS


INTENTS = {
    "open_app": ["windowControl"],
    "ram_query": ["systemInfo", "processControl"],
    "find_file": ["fileSearch", "localFiles"],
    "explain_screen": ["screenshot", "screenUnderstand"],
    "run_tests": ["shellRun"],
    "volume_media": ["mediaControl"],
    "type_into_app": ["typeText", "windowControl"],
    "lock_pc": ["mediaControl", "systemPower"],
    "sleep_shutdown": ["systemPower"],
    "open_settings": ["systemSettings"],
}


def test_os_intent_tools_present():
    for intent, tools in INTENTS.items():
        for t in tools:
            assert t in BUILTIN_TOOLS, f"{intent} requires {t}"
