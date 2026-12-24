"""Natural-language query layer: question in, answer and SQL out.

The default path is a deterministic planner: intent and slot detection over a
fixed catalogue of question shapes, each with a parameterised SQL template. It
needs no model, no key and no network. A model adapter exists for text-to-SQL but
is off unless the operator turns it on with an environment variable.
"""
