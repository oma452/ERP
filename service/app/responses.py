"""The one JSON response class every route uses.

Quantities and amounts are rounded to three decimals on the way out, so no
response can carry a binary-float tail such as 15.600000000000001. The engine
rounds its own report the same way, which is what keeps ``/validation`` identical
to the CLI's ``--json-out``.
"""
from __future__ import annotations

from typing import Any

from erp_validation.numbers import round_numbers
from fastapi.responses import JSONResponse


class RoundedJSONResponse(JSONResponse):
    def render(self, content: Any) -> bytes:
        return super().render(round_numbers(content))
