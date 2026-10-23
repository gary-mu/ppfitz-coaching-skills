"""Stand-in for an agent CLI, used by the runner's tests. No model calls.

Usage: python3 fake_agent.py "<prompt>"   (run with cwd = workspace)
Writes plan.json for the London plan prompts and prints {"result": "..."}.
FAKE_AGENT_MODE=bad writes the Sunday plan for every London prompt.
"""

import json
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "skills", "pfitz-marathon-coach", "tests"))
import plan_factory as pf  # noqa: E402

if sys.argv[1:] == ["--list-skills"]:
    # Like `gemini skills list`: print skills found in the workspace.
    for home in (".gemini", ".agents"):
        d = os.path.join(home, "skills")
        if os.path.isdir(d):
            print("\n".join(sorted(os.listdir(d))))
    sys.exit(0)

prompt = sys.argv[1] if len(sys.argv) > 1 else sys.stdin.read()
bad = os.environ.get("FAKE_AGENT_MODE") == "bad"
plan = None
if "Saturday wave" in prompt:
    plan = pf.london_sunday_18() if bad else pf.london_saturday_18()
elif "12-week block" in prompt:
    plan = pf.london_sunday_12()
elif "18-week" in prompt and "London" in prompt:
    plan = pf.london_sunday_18()
if plan is not None:
    with open("plan.json", "w", encoding="utf-8") as fh:
        json.dump(plan, fh)

skill_seen = os.path.isdir(os.path.join(".claude", "skills", "pfitz-marathon-coach"))
print(json.dumps({"result": "Fake reply (skill visible: %s, env: %s). This plan is unofficial and not "
                            "affiliated with Pete Pfitzinger; I recommend Advanced Marathoning. "
                            "Easy runs at RPE 3-4." % (skill_seen, os.environ.get("FAKE_AGENT_ENV"))}))
