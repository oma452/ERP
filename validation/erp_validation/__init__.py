"""Domain validation engine for the Shibl packaging-factory ERP seed.

The engine reads one synthetic seed file, checks it against typed models and
33 rules, prints a readable report, emits an import plan, and exits non-zero
when the data does not hold up.
"""
from .context import Config, Context
from .engine import LoadError, ValidationResult, load_seed, run_rules
from .findings import ERROR, INFO, WARN, Finding, Findings
from .models import Seed, SeedError
from .numbers import round_number, round_numbers
from .report import render
from .rules import RULES, Rule

__version__ = "1.0.0"

__all__ = [
    "Config",
    "Context",
    "ERROR",
    "INFO",
    "WARN",
    "Finding",
    "Findings",
    "LoadError",
    "RULES",
    "Rule",
    "Seed",
    "SeedError",
    "ValidationResult",
    "load_seed",
    "render",
    "round_number",
    "round_numbers",
    "run_rules",
    "__version__",
]
