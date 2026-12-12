"""Offline repro for openminion/openminion#720: the closure judge replaces a valid output_type reply.

The stand-in provider (camit.recorder, not a model) answers with JSON that matches output_type; its closure
judge then returns prose as final_answer, as gpt-4.1-mini did in a real run. Run: python scripts/repro_judge_rewrite.py"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from camit.harness import Harness, sdk_version  # noqa: E402

VALID = {"answer": "hello"}


def main() -> None:
    state = Path(os.environ.get("CAMIT_STATE", "camit-state")).resolve() / "repro-judge"
    with Harness(state) as h:
        os.environ.update(h._env())
        from openminion import Agent, AgentOutputValidationError, tool
        from pydantic import BaseModel

        class Out(BaseModel):
            answer: str

        @tool(name="look_up", min_scope="READ_ONLY", idempotent=True, description="Look something up.")
        def look_up() -> str:
            return "hello"

        print(f"openminion {sdk_version()}; the model's reply is always {json.dumps(VALID)}")
        for judge in (None, "The answer is hello."):
            (h.rec_state / "plan.json").write_text(json.dumps(
                {"run": "repro", "calls": [{"name": "look_up", "args": {}}], "final": json.dumps(VALID),
                 "judge_answer": judge}))
            agent = Agent(name="repro", instructions='Reply with JSON only: {"answer": text}.', tools=[look_up],
                          output_type=Out)
            try:
                result = f"returned {agent.run('Look it up.', timeout_seconds=180).output!r}"
            except AgentOutputValidationError as e:
                result = f"raised AgentOutputValidationError: {str(e)[:160]}"
            finally:
                agent.close()
            print(f"judge final_answer = {judge!r}: {result}")


if __name__ == "__main__":
    main()
