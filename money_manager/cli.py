"""Chat with the AI agent in a terminal:  python -m money_manager.cli

Uses the free local model, or Claude with MONEY_AI=claude.
"""

import asyncio
import getpass
import sys

from . import auth, db
from .agent import AgentError, MoneyAgent, load_env, money_tools
from .guardrails import Blocked


async def confirm(reason: str, details: list[str]) -> bool:
    print(f"\n  ! {reason}")
    for line in details:
        print(f"    {line}")
    answer = await asyncio.to_thread(input, "    Type yes to continue: ")
    return answer.strip().lower() in ("y", "yes")


async def show_tool(name: str, args: dict, ok: bool) -> None:
    print(f"  [{'ok' if ok else 'stopped'}] {name} {args}")


async def main() -> None:
    async with money_tools() as session:
        agent = MoneyAgent(session, confirm, on_tool=show_tool)
        print(f"PennyWise, using {agent.model}. Try: I spent 450 on lunch today. Type 'exit' to stop.")
        while True:
            text = await asyncio.to_thread(input, "\nYou: ")
            if text.strip().lower() in ("exit", "quit"):
                return
            try:
                print(f"Agent: {(await agent.ask(text)).text}")
            except (Blocked, AgentError) as error:
                print(f"Agent: {error}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    load_env()
    try:
        with db.as_user(auth.login(input("Username: "), getpass.getpass("Password: "))):
            asyncio.run(main())
    except (ValueError, auth.TooMany) as error:
        print(error)
    except (KeyboardInterrupt, EOFError):
        print()
