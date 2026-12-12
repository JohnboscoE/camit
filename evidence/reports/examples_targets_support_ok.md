# Camit audit: `examples.targets:support_ok`

OpenMinion 0.1.26. Facts below are measured by code from the requests the provider received; the summary, if present, is written by the model.

## Findings (code)

- **HIGH** `output-schema-not-sent`: output_type fields ['answer', 'sources'] appear in no request of the run: the model is never told the reply format it is validated against.
  - Fix: Describe the exact JSON reply format in the instructions (within the instructions limit), or validate the reply yourself.
- **INFO** `exposure-tool-result-cap`: Any tool output longer than 1200 characters reaches the model cut (marked).
  - Fix: Keep tool outputs under 1200 characters; save long results to a file and return a short summary.

## SDK limits measured on this version

- instructions: cut (2,000-char instructions)
- memory_object: lost_later (object content)
- memory_string: intact (JSON-string content)
- session_history: inconclusive (turn-1 text not replayed in turn 2; continuity may rely on the memory extractor, which the recorder leaves empty, so this needs a real-model run)
- tool_description: intact (3,000-char tool description)
- tool_result: cut (500->500; 2000->1200; 8000->1200)
- tool_result_nested: intact (canary nested 6 levels deep)
- user_input: intact (4,000-char user message)
