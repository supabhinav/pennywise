"""MCP server: gives any MCP client (our agent, Claude Desktop, ...) the money tools.

It serves one user, chosen with MONEY_USER (their number, shown in Settings).
Run it with:  python -m money_manager.server
"""

from typing import Annotated, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp_types import ToolAnnotations
from pydantic import Field

from . import db, insights, planning

mcp = MCPServer("pennywise", log_level="WARNING")

Kind = Literal["expense", "income"]
Category = Annotated[str, Field(description="A category name; get_categories lists the user's own ones too")]
Amount = Annotated[float, Field(description="Amount in rupees, greater than 0, e.g. 450 or 99.50")]
Day = Annotated[str, Field(description="Date as YYYY-MM-DD")]
Ids = Annotated[list[int], Field(max_length=50, description="Transaction ids")]

READ = ToolAnnotations(read_only_hint=True)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False)
DELETE = ToolAnnotations(read_only_hint=False, destructive_hint=True)


def _run(func, *args, **kwargs):
    """Send validation errors back to the model as readable text."""
    try:
        return func(*args, **kwargs)
    except ValueError as error:
        raise ToolError(str(error)) from None


@mcp.tool(annotations=WRITE)
def add_transaction(type: Kind, amount: Amount, category: Category, note: str = "",
                    date: Day | None = None, account_id: int | None = None) -> dict:
    """Save one expense or income. Date defaults to today, account to the user's first one.

    Usual expense categories: food, groceries, transport, housing, bills, shopping, health,
    entertainment, education, travel, other. Usual income categories: salary, business, gift,
    interest, other. The user may have changed them; an error lists the valid ones.
    """
    return _run(db.add_transaction, type, amount, category, note, date, account_id)


@mcp.tool(annotations=READ)
def list_transactions(start: Day | None = None, end: Day | None = None, type: Kind | None = None,
                      category: Category | None = None, search: str | None = None,
                      ids: Ids | None = None, order: Literal["newest", "largest"] = "newest",
                      limit: Annotated[int, Field(ge=1, le=db.MAX_ROWS)] = 50) -> dict:
    """Find transactions and their ids. Without dates it covers all time.

    `search` matches text in the note. The count and totals cover every match, even
    when `limit` hides some rows.
    """
    return _run(db.list_transactions, start, end, type, category, search, ids, order, limit)


@mcp.tool(annotations=READ)
def get_summary(start: Day | None = None, end: Day | None = None) -> dict:
    """Total income, expense, balance and per-category totals. Without dates: this month."""
    return _run(db.get_summary, start, end)


@mcp.tool(annotations=WRITE)
def update_transaction(id: int, amount: Amount | None = None, category: Category | None = None,
                       note: str | None = None, date: Day | None = None) -> dict:
    """Change some fields of one saved transaction. Find its id with list_transactions."""
    return _run(db.update_transaction, id, amount, category, note, date)


@mcp.tool(annotations=DELETE)
def delete_transactions(ids: Ids) -> dict:
    """Permanently delete transactions by id. Find the ids with list_transactions first."""
    return {"deleted": _run(db.delete_transactions, ids)}


@mcp.tool(annotations=WRITE)
def set_budget(category: Category,
               amount: Annotated[float, Field(description="Monthly limit in rupees; 0 removes it")]) -> dict:
    """Set, change or remove the monthly spending limit of one expense category."""
    return _run(db.set_budget, category, amount)


@mcp.tool(annotations=READ)
def get_budgets(month: Annotated[str | None, Field(description="YYYY-MM, default this month")] = None) -> dict:
    """Compare each monthly budget with what was spent."""
    return _run(db.get_budgets, month)


@mcp.tool(annotations=READ)
def get_accounts() -> dict:
    """Balance of each account (cash, bank, cards) and the total balance."""
    return _run(db.get_accounts)


@mcp.tool(annotations=READ)
def get_categories() -> dict:
    """The user's expense and income categories."""
    return {kind: [c["name"] for c in items] for kind, items in _run(db.get_categories).items()}


@mcp.tool(annotations=READ)
def get_bills() -> dict:
    """Bills, subscriptions, EMIs and loans: amounts, due dates, status and loan balance left."""
    return _run(planning.get_bills)


@mcp.tool(annotations=READ)
def get_goals() -> dict:
    """Savings goals: target, saved, remaining and the monthly amount needed."""
    return _run(planning.get_goals)


@mcp.tool(annotations=READ)
def get_insights() -> dict:
    """Forecast for this and next month, unusual expenses, and saving tips with reasons."""
    return _run(insights.insights)


if __name__ == "__main__":
    mcp.run()
