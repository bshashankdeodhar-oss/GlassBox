"""
Pre-seeds demo traces so that GlassBox immediately has rich historical runs ready for judges.
"""

from engine.scenarios import global_scenarios

def seed():
    print("Seeding clean run trace...")
    global_scenarios.run_clean_scenario("demo_clean_run")
    print("Seeding failure autopsy trace...")
    global_scenarios.run_failure_scenario("demo_failure_autopsy")
    print("Run the live 20-turn benchmark explicitly from Studio or run_benchmark.py.")
    print("Seeding complete! All traces persisted in server/traces/")

if __name__ == "__main__":
    seed()
