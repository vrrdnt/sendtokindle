"""Rich-based terminal UI helpers for sendtokindle."""

from __future__ import annotations

import sys
from contextlib import contextmanager
from typing import TYPE_CHECKING

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text
from rich.theme import Theme

if TYPE_CHECKING:
    from collections.abc import Generator

    from sendtokindle.epub_fixer import EPUBFixReport

THEME = Theme(
    {
        "info": "cyan",
        "success": "bold green",
        "warning": "bold yellow",
        "error": "bold red",
        "header": "bold magenta",
        "dim": "dim white",
    }
)

# Force UTF-8 on Windows to avoid cp1252 encoding errors with Unicode symbols.
if sys.platform == "win32":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

console = Console(theme=THEME)

FIX_LABELS = {
    "encoding": ("[cyan]UTF-8[/]", "Encoding"),
    "body_id_link": ("[blue]Link[/]", "Body ID Link"),
    "language": ("[magenta]Lang[/]", "Language"),
    "metadata": ("[green]Meta[/]", "Metadata"),
    "stray_img": ("[yellow]Image[/]", "Stray Image"),
}


def print_header() -> None:
    """Print the application header banner."""
    title = Text()
    title.append("  sendtokindle", style="bold white")
    subtitle = Text("  Fix & send EPUBs to your Kindle", style="dim")
    panel = Panel(
        Text.assemble(title, "\n", subtitle),
        border_style="bright_magenta",
        padding=(0, 1),
    )
    console.print(panel)
    console.print()


def print_fix_report(report: EPUBFixReport) -> None:
    """Print a table of all fixes applied."""
    if not report.fixes:
        console.print(
            "  [success]\u2713[/] No fixes needed \u2014 EPUB is already Kindle-compatible."
        )
        return

    table = Table(
        title=f"  {report.fix_count} Fix{'es' if report.fix_count != 1 else ''} Applied",
        show_lines=False,
        border_style="dim cyan",
        title_style="bold cyan",
        padding=(0, 1),
    )
    table.add_column("Type", style="bold", min_width=8)
    table.add_column("File", style="dim")
    table.add_column("Description")

    for fix in report.fixes:
        label, _ = FIX_LABELS.get(fix.fix_type, (fix.fix_type, fix.fix_type))
        table.add_row(label, fix.filename, fix.description)

    console.print(table)
    console.print()


def print_warnings(warnings: list[str]) -> None:
    """Print warning messages."""
    for w in warnings:
        console.print(f"  [warning]\u26a0[/]  {w}")


def print_error(message: str) -> None:
    """Print an error panel."""
    console.print(
        Panel(
            f"[error]{message}[/]",
            title="[error]Error[/]",
            border_style="red",
            padding=(0, 1),
        )
    )


def print_success(message: str) -> None:
    """Print a success message."""
    console.print(f"  [success]\u2713[/]  {message}")


def print_info(message: str) -> None:
    """Print an info message."""
    console.print(f"  [info]\u25cf[/]  {message}")


@contextmanager
def spinner(message: str) -> Generator[None]:
    """Show a spinner while a block executes."""
    with console.status(f"  [info]{message}[/]", spinner="dots"):
        yield
