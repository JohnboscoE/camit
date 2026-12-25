# What we learned

Feedback for the OpenMinion team, most useful first. Each item links to its issue or evidence.

1. **Warn when instructions are cut.** Our coordinator agent lost its last rule, "else BLOCK", at character 640.
   The run completed normally, so it looked like a weak model. A warning when the `Agent` is created would
   have caught it. Helper agents are cut the same way, which is even harder to notice. (#811; [our audit](evidence/reports/examples_targets_payee_coordinator_v1.md))
2. **Send the `output_type` format to the model, or document that it is not sent.** (#853)
3. **Do not let the closure judge rewrite a structured reply.** Our first real-model run failed this way. Taking
   the result through a tool call avoided it. (#720; [offline repro](evidence/judge-rewrite-repro.txt))
4. **Keep recalled values when a turn continues, and tell the model what was cut.** Even `{"city": "Lagos"}` is
   lost. We posted a proposal with test cases. (#1126)
5. **Skip the database copy when there is nothing to migrate.** We proposed a fix and withdrew it after the
   maintainer's review. (#1125)
6. **The tool-result marker is a good pattern.** It tells the model exactly which field was cut. The same idea
   would help for instructions and replayed memory.

## What this changed in our own project

- Put the decision rule first in the instructions, then the details.
- Take structured results through a tool call, not the final reply.
- Store memory content as a JSON string.
- Let code produce the facts and let the model rank and explain them. In five scored real runs the
  model ranked every HIGH finding correctly each time, but gave the specific fix for all of them in only 2 of 5, even
  though the tool result contained it. So the report prints the exact fix from code.

## Limits of this work

- One framework and one real model. The Cortensor Portal was not tested.
- The network guard covers the audited Python process only, so audit only code you trust.
