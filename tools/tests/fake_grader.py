"""Stand-in for the LLM grader, used by the runner's tests. Passes any statement
whose text mentions 'unofficial', fails the rest."""

import json
import sys

text = sys.stdin.read()
statement = text.split("STATEMENT:", 1)[-1].split("USER'S REQUEST:", 1)[0]
passed = "unofficial" in statement
print(json.dumps({"result": json.dumps({"passed": passed, "evidence": "fake grader"})}))
