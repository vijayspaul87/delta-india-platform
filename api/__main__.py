"""Run the control API:  python -m api   (listens on 0.0.0.0:8000 inside the container)"""

from __future__ import annotations

import uvicorn

from api.app import create_app
from engine.common.config import AgentRole, get_settings
from engine.common.logging import setup_logging


def main() -> None:
    settings = get_settings().model_copy(update={"agent_role": AgentRole.API})
    setup_logging(settings.log_level, settings.log_format)
    uvicorn.run(
        create_app(settings),
        host="0.0.0.0",  # noqa: S104 - container port, published on 127.0.0.1 / via tunnel only
        port=8000,
        proxy_headers=False,
        server_header=False,
        log_config=None,
    )


if __name__ == "__main__":
    main()
