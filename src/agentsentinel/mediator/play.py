from agentsentinel.contracts.models import Usage
from agentsentinel.mediator.run import Run
from agentsentinel.mediator.sessions import Sessions
from agentsentinel.mediator.setup import Setup
from agentsentinel.record.writer import RecordWriter

__all__ = ["Setup", "play"]


def play(setup: Setup) -> Usage:
    """Play the case to the end and leave its record closed. It does not raise because an agent, a tool or a control
    fails: that is written down. If the laboratory fails, it raises, and the record is left without its end and without
    a checkpoint, so that nobody takes it for a result."""
    run = Run(setup)
    try:
        run.open_controls()
        sessions = Sessions(run)
        with RecordWriter(
            setup.folder / "record.jsonl", setup.checkpoint, setup.run_id, setup.recorder
        ) as record:
            run.begin(record)
            sessions.play()
            run.finish()
    finally:
        run.release()
    return run.usage
