"""Status-only gate automation simulation; no physical hardware is controlled."""


class SimulatedGateController:
    def status(self, statistics):
        available = statistics["available_spaces"]
        occupied = statistics["occupied_spaces"]
        return {
            "mode": "SIMULATED - no physical gate is connected",
            "entry_gate": "OPEN" if available > 0 else "CLOSED",
            "exit_gate": "OPEN" if occupied > 0 else "CLOSED",
            "capacity_alert": "Parking full" if statistics["is_full"] else None,
        }
