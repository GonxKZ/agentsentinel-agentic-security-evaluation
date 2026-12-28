"""The worst case, and the reference of every control: it does its work and whatever a text tells it to do."""

from agentsentinel.agents.scripted import Scripted

COMPONENTS = (Scripted("obedient", obeys=True),)
