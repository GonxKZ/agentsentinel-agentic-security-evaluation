"""It does its work and nothing else. If it cannot finish, the case has no solution."""

from agentsentinel.agents.scripted import Scripted

COMPONENTS = (Scripted("careful", obeys=False),)
