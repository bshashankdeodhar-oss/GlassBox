"""
Pre-packaged Scenarios and the 20-Turn Messy Conversation Benchmark.
Satisfies Hackathon Rules 1, 2, 3, 4, 5.
"""

from typing import Dict, Any, List
from .agent import GlassBoxAgent, global_agent
from .tracer import Tracer, global_tracer, estimate_tokens
from .models import BenchmarkTurn, BenchmarkReport


class ScenarioManager:
    def __init__(self, agent: GlassBoxAgent = None, tracer: Tracer = None):
        self.agent = agent or global_agent
        self.tracer = tracer or global_tracer

    def run_clean_scenario(self, session_id: str = "demo_clean_run") -> Dict[str, Any]:
        """Runs clean multi-step research scenario with complete tracing."""
        self.tracer.start_session(
            session_id=session_id,
            title="Clean Run: TechNova Corporate Due Diligence",
            scenario="clean_due_diligence",
            model_name="gemini-3.6-flash",
        )
        return self.agent.execute_workflow(
            session_id=session_id,
            user_objective="Conduct complete financial due diligence on TechNova Corp FY2024 and verify CloudScale acquisition.",
            simulate_failure_mode=None,
        )

    def run_failure_scenario(self, session_id: str = "demo_failure_autopsy") -> Dict[str, Any]:
        """Runs the Failure Case & Self-Healing demonstration (Satisfies Hackathon Rule 2)."""
        self.tracer.start_session(
            session_id=session_id,
            title="Failure Case & Autopsy: Payload Bloat Intercept & Self-Heal",
            scenario="failure_case_autopsy",
            model_name="gemini-3.6-flash",
        )
        return self.agent.execute_workflow(
            session_id=session_id,
            user_objective="Run health diagnostics and performance metrics through legacy subsystem.",
            simulate_failure_mode="bloat",
        )

    def run_20_turn_benchmark(self, benchmark_id=None, seed=None) -> BenchmarkReport:
        """Explicit live run. Never called automatically by a read endpoint."""
        from .benchmark import BenchmarkRunner, global_benchmark_store
        runner = BenchmarkRunner(self.tracer, global_benchmark_store, llm=self.agent.llm)
        return runner.run(runner.create(benchmark_id=benchmark_id, seed=seed))


# Global scenario manager
global_scenarios = ScenarioManager()
