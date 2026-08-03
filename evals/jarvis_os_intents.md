# JARVIS OS intent eval map

Continuous validation: `tests/test_jarvis_os_evals.py`

| Intent | Required tools |
|--------|----------------|
| open app | windowControl |
| RAM / system load | systemInfo, processControl |
| find file | fileSearch, localFiles |
| explain screen | screenshot, screenUnderstand |
| run tests / git | shellRun |
| volume / play-pause / next track | mediaControl |
| type or paste into focused field | typeText (+ windowControl to focus first) |
| lock workstation | mediaControl (`lock`) or systemPower |
| sleep / hibernate / shutdown / restart | systemPower (shutdown/restart need confirm) |
| open Sound / Wi‑Fi / Firewall settings UI | systemSettings (opens UI only) |
| admin / firewall shell changes | shellRun with confirm=true after user approval |
