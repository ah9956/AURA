class SimulationError(RuntimeError):
    """Base exception for simulation lifecycle and connection failures."""


class SumoNotInstalledError(SimulationError):
    """Raised when the SUMO executable or bundled TraCI tools are unavailable."""


class SimulationAlreadyRunningError(SimulationError):
    """Raised when a SUMO process is already active."""


class SimulationNotRunningError(SimulationError):
    """Raised when a simulation operation requires a running process."""


class SimulationConnectionError(SimulationError):
    """Raised when a SUMO process or TraCI connection fails."""

class SimulationIntelligenceUnavailableError(SimulationError):
    """Raised when an intelligence action is unsupported for the active scenario."""


class SumoConfigError(ValueError):
    """Raised when a SUMO configuration is invalid or incomplete."""


class CoordinateConversionError(ValueError):
    """Raised when coordinates cannot be validated or transformed."""
