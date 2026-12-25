"""Keep refused tool calls from quoting their input back."""

from fastmcp.exceptions import ToolError
from fastmcp.server.middleware import Middleware
from pydantic import ValidationError

from core.services.secret_scan import safe_label, safe_text


class SafeErrors(Middleware):
    """A badly typed argument is rejected before our code runs, and pydantic's
    message includes the input, shortened so a secret in it can look harmless."""

    async def on_call_tool(self, context, call_next):
        try:
            return await call_next(context)
        except ValidationError as exc:
            problems = "; ".join(
                f"{safe_label('.'.join(map(str, error['loc'])))}: {safe_text(error['msg'])}"
                for error in exc.errors(include_input=False, include_url=False)
            )
            raise ToolError(f"Invalid arguments. {problems}") from None
