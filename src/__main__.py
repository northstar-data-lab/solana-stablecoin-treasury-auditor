"""Module entrypoint for `python3 -m src`."""

import asyncio

from .main import cli_or_actor_main

if __name__ == "__main__":
    asyncio.run(cli_or_actor_main())
