import sys
from typing import Any, Optional

import questionary
import typer

from . import output
from .colors import Colors

Choice = questionary.Choice


def has_terminal() -> bool:
    if output.json_mode():
        return False
    try:
        return sys.stdin.isatty()
    except (AttributeError, ValueError):
        return False


def require_terminal(what: str, hint: str) -> None:
    if not has_terminal():
        print(f"{Colors.FAIL}Error: {what} needs a terminal. {hint}{Colors.ENDC}")
        raise typer.Exit(1)


def _require(message: str, hint: str) -> None:
    require_terminal(f'the prompt "{message.strip().rstrip(":?").strip()}"', hint)


def select(message: str, choices: list, hint: str, **kwargs: Any) -> Optional[Any]:
    _require(message, hint)
    return questionary.select(message, choices=choices, **kwargs).ask()


def checkbox(message: str, choices: list, hint: str, **kwargs: Any) -> Optional[list]:
    _require(message, hint)
    return questionary.checkbox(message, choices=choices, **kwargs).ask()


def text(message: str, hint: str, **kwargs: Any) -> Optional[str]:
    _require(message, hint)
    return questionary.text(message, **kwargs).ask()


def confirm(message: str, hint: str, default: bool = True) -> Optional[bool]:
    _require(message, hint)
    return questionary.confirm(message, default=default).ask()


def autocomplete(message: str, choices: list[str], hint: str, **kwargs: Any) -> Optional[str]:
    _require(message, hint)
    return questionary.autocomplete(message, choices=choices, **kwargs).ask()
