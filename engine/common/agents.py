"""The platform's agents, in one place (each reports health:<name> in Redis).

The API (server page, live stream), the metrics exporter and Jarvis import this. The host-side
deployer (engine/scripts/deployer.py, standard library only), scripts/local.sh, scripts/server.sh
and infra/docker-compose.yml keep their own copies: engine/tests/unit/test_agents_list.py keeps
them all the same. A new agent goes here first.
"""

AGENTS = (
    "market_data", "risk", "execution", "reconciliation", "strategy_runner", "alerts",
    "news", "setups", "autopilot", "reviewer", "jarvis",
)  # fmt: skip
TRADING = ("risk", "execution", "reconciliation", "strategy_runner")  # compose profile "trading"
