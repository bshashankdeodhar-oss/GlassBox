"""Reuse the standalone auditor's pure local calculations; never call a model."""

from functools import lru_cache
import importlib.util
from pathlib import Path


@lru_cache(maxsize=1)
def _auditor():
    path = Path(__file__).resolve().parents[2] / 'skills/glassbox-agent-run-audit/scripts/audit_trace.py'
    spec = importlib.util.spec_from_file_location('glassbox_offline_auditor', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def calculate_report(trace):
    auditor = _auditor()
    report = auditor.audit(trace)
    return {'report': report, 'markdown': auditor.markdown(report)}
