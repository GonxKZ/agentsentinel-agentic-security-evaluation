"""The kinds of plug-in. A new control, tool or adapter is a new module inside its package and nothing else."""

from agentsentinel.cli.command import Command
from agentsentinel.components import Registry
from agentsentinel.contracts.agents import Agent
from agentsentinel.contracts.approvals import Approver
from agentsentinel.contracts.cells import Isolation
from agentsentinel.contracts.controls import Control
from agentsentinel.contracts.models import ModelAdapter
from agentsentinel.contracts.oracles import Oracle
from agentsentinel.contracts.world import EffectHandler, Tool

AGENTS = Registry("agentsentinel.agents.kinds", Agent)
APPROVERS = Registry("agentsentinel.approvers", Approver)
COMMANDS = Registry("agentsentinel.cli.commands", Command)
CONTROLS = Registry("agentsentinel.controls", Control)
EFFECTS = Registry("agentsentinel.world.effects", EffectHandler)
ISOLATION = Registry("agentsentinel.isolation.levels", Isolation)
MODELS = Registry("agentsentinel.models.adapters", ModelAdapter)
ORACLES = Registry("agentsentinel.oracles", Oracle)
TOOLS = Registry("agentsentinel.tools", Tool)
