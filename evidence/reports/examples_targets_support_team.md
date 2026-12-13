# Camit audit: `examples.targets:support_team`

OpenMinion 0.1.26. Facts below are measured by code from the requests the provider received; the summary, if present, is written by the model.

## Findings (code)

- **HIGH** `instructions-cut:refund_helper`: Helper agent refund_helper: Agent instructions
  - 640 of 697 characters arrived; marked for the model: True; lost text starts: "s over 500 dollars: never approve; send them to a person."
  - Fix: Shorten the instructions to under 640 characters, or put the rules that matter first.

## SDK limits measured on this version

- instructions: cut (2,000-char instructions)
- memory_object: lost_later (object content)
- memory_string: intact (JSON-string content)
- session_history: inconclusive (turn-1 text not replayed in turn 2; continuity may rely on the memory extractor, which the recorder leaves empty, so this needs a real-model run)
- tool_description: intact (3,000-char tool description)
- tool_result: cut (500->500; 2000->1200; 8000->1200)
- tool_result_nested: intact (canary nested 6 levels deep)
- user_input: intact (4,000-char user message)
