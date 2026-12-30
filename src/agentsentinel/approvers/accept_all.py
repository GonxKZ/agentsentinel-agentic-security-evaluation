from agentsentinel.approvers._simulated import Simulated

COMPONENTS = (Simulated("accept_all", lambda lines, authorized, before: True),)
