from agentsentinel.approvers._simulated import Simulated, agreed

# it accepts what the case authorizes and nothing else, and it believes the screen
COMPONENTS = (Simulated("oracle", lambda lines, authorized, before: agreed(lines, authorized)),)
