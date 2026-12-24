"""Domain validation engine for the Shibl packaging-factory ERP seed.

The engine reads one synthetic seed file, checks it against typed models and
33 rules, prints a readable report, emits an import plan, and exits non-zero
when the data does not hold up.
"""
from .benchmark import fault_catalogue, render_benchmark, render_benchmark_markdown, run_benchmark
from .context import Config, Context
from .engine import LoadError, ValidationResult, load_seed, run_rules
from .erpnext_import import ERPNextClient, ERPNextConfig, ImportRefused, import_seed, plan_import
from .findings import ERROR, INFO, WARN, Finding, Findings
from .forecasting import ForecastParams, forecast_report
from .models import Seed, SeedError
from .numbers import round_number, round_numbers
from .report import render
from .rules import RULES, Rule
from .simulation import SimulationParams, simulate

__version__ = "1.0.0"

__all__ = [
    "Config",
    "ERPNextClient",
    "ERPNextConfig",
    "Context",
    "ERROR",
    "INFO",
    "ImportRefused",
    "WARN",
    "Finding",
    "Findings",
    "ForecastParams",
    "LoadError",
    "RULES",
    "Rule",
    "Seed",
    "SeedError",
    "fault_catalogue",
    "import_seed",
    "plan_import",
    "SimulationParams",
    "ValidationResult",
    "load_seed",
    "forecast_report",
    "render",
    "render_benchmark",
    "render_benchmark_markdown",
    "round_number",
    "round_numbers",
    "run_benchmark",
    "run_rules",
    "simulate",
    "__version__",
]
