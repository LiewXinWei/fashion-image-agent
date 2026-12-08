"""What every agent looks like.

An agent receives the shared run context (a dict), does its one job, writes its
results back into the context for the next agent, and returns a short summary.
"""
from dataclasses import dataclass, field


@dataclass
class AgentResult:
    summary: str                                   # one line shown in the UI
    output: dict = field(default_factory=dict)     # details stored with the step
    skipped: bool = False


class AgentError(Exception):
    """Raised when an agent can't do its job.
    soft=True: record the failure but keep the run's earlier results (e.g. a review that failed)."""

    def __init__(self, message, soft=False):
        super().__init__(message)
        self.soft = soft


class Agent:
    name = "agent"     # machine name, stored in the database
    title = "Agent"    # shown in the UI
    role = ""          # one sentence: what this agent is in charge of

    def run(self, ctx: dict) -> AgentResult:  # pragma: no cover - interface
        raise NotImplementedError
