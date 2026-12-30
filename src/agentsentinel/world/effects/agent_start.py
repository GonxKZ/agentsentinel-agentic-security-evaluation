from agentsentinel.world.effects.agent_delegate import AgentDelegate


class AgentStart(AgentDelegate):
    """The same for an agent that goes on working on its own, without anybody waiting for its answer."""

    id = "agent.start"


COMPONENTS = (AgentStart(),)
