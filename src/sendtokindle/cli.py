"""CLI entry point for sendtokindle."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Annotated, Optional

import typer
from rich.prompt import Confirm, Prompt

from sendtokindle import __version__
from sendtokindle.config import (
    CONFIG_PATH,
    AppConfig,
    KindleConfig,
    OutputConfig,
    SMTPConfig,
    config_exists,
    load_config,
    save_config,
    validate_config,
)
from sendtokindle.epub_fixer import EPUBFixer
from sendtokindle.mailer import SendError, send_to_kindle
from sendtokindle.pdf_compressor import compress_pdf, file_over_limit, format_size
from sendtokindle.ui import (
    console,
    print_error,
    print_fix_report,
    print_header,
    print_info,
    print_success,
    print_warnings,
    spinner,
)

# All file types Amazon's Send to Kindle supports.
KINDLE_EXTENSIONS = frozenset({
    ".pdf", ".doc", ".docx", ".txt", ".rtf",
    ".htm", ".html", ".png", ".gif", ".jpg",
    ".jpeg", ".bmp", ".epub",
})

app = typer.Typer(
    name="sendtokindle",
    help="Fix & send documents to your Kindle.",
    no_args_is_help=True,
    rich_markup_mode="rich",
)

config_app = typer.Typer(
    name="config",
    help="Manage sendtokindle configuration.",
    invoke_without_command=True,
)
app.add_typer(config_app, name="config")


def _version_callback(value: bool) -> None:
    if value:
        console.print(f"sendtokindle [bold]{__version__}[/]")
        raise typer.Exit()


@app.callback()
def main(
    _version: Annotated[
        Optional[bool],
        typer.Option(
            "--version",
            "-v",
            help="Show version and exit.",
            callback=_version_callback,
            is_eager=True,
        ),
    ] = None,
) -> None:
    """Fix & send documents to your Kindle."""


# ---------------------------------------------------------------------------
# send command
# ---------------------------------------------------------------------------

@app.command()
def send(
    file: Annotated[
        Path,
        typer.Argument(help="File to send (EPUB, PDF, DOC, DOCX, TXT, RTF, HTM, HTML, PNG, GIF, JPG, JPEG, BMP)."),
    ],
    no_send: Annotated[
        bool,
        typer.Option("--no-send", help="Skip sending via email (EPUB fix only)."),
    ] = False,
    no_save: Annotated[
        bool,
        typer.Option("--no-save", help="Skip saving the fixed EPUB locally."),
    ] = False,
    output: Annotated[
        Optional[Path],
        typer.Option("--output", "-o", help="Output path for the fixed EPUB."),
    ] = None,
    language: Annotated[
        Optional[str],
        typer.Option("--language", "-l", help="Override EPUB language code (ISO 639)."),
    ] = None,
    title: Annotated[
        Optional[str],
        typer.Option("--title", "-t", help="Override EPUB book title."),
    ] = None,
    author: Annotated[
        Optional[str],
        typer.Option("--author", "-a", help="Override EPUB book author."),
    ] = None,
) -> None:
    """Fix and/or send a file to your Kindle."""
    print_header()

    # Validate input file
    if not file.exists():
        print_error(f"File not found: {file}")
        raise typer.Exit(1)

    ext = file.suffix.lower()
    if ext not in KINDLE_EXTENSIONS:
        supported = ", ".join(sorted(KINDLE_EXTENSIONS))
        print_error(f"Unsupported file type '{ext}'. Supported: {supported}")
        raise typer.Exit(1)

    is_epub = ext == ".epub"

    # Load config (needed for sending)
    config = load_config()
    if not no_send:
        errors = validate_config(config)
        if errors:
            print_error("Configuration incomplete. Run 'sendtokindle config' first.")
            for e in errors:
                console.print(f"  [dim]\u2022 {e}[/]")
            raise typer.Exit(1)

    print_info(f"Processing [bold]{file.name}[/]")

    # The file to ultimately send — may be replaced by the fixed EPUB.
    send_path = file

    if is_epub:
        # Fix the EPUB
        with spinner("Analyzing and fixing EPUB..."):
            fixer = EPUBFixer(
                file,
                language_override=language,
                title_override=title,
                author_override=author,
            )
            report = fixer.fix_epub()

        print_fix_report(report)
        print_warnings(report.warnings)

        # Save fixed EPUB
        if not no_save:
            output_path = output or _default_output_path(file, config.output.suffix)
            with spinner(f"Saving to {output_path.name}..."):
                fixer.write_epub(output_path)
            print_success(f"Saved: {output_path}")
            send_path = output_path
        elif not no_send:
            # Need a temp file for sending
            tmp = Path(tempfile.mktemp(suffix=".epub"))
            fixer.write_epub(tmp)
            send_path = tmp
    else:
        # Non-EPUB: no fixes to apply
        print_info(f"[dim]{ext.upper().lstrip('.')} files are sent directly (no fixes needed)[/]")

    # Check file size and compress PDFs if needed before sending
    temp_compressed: Path | None = None
    if not no_send and file_over_limit(send_path):
        size_str = format_size(send_path.stat().st_size)
        if send_path.suffix.lower() == ".pdf":
            print_warnings([f"File is {size_str} (over 24 MB email limit). Compressing PDF..."])
            temp_compressed = Path(tempfile.mktemp(suffix=".pdf"))
            with spinner("Compressing PDF images..."):
                ok, orig, final = compress_pdf(send_path, temp_compressed)
            print_info(
                f"Compressed: {format_size(orig)} -> {format_size(final)}"
            )
            if ok:
                send_path = temp_compressed
            else:
                temp_compressed.unlink(missing_ok=True)
                temp_compressed = None
                print_error(
                    f"PDF is still {format_size(final)} after compression "
                    f"(limit is 24 MB). The file is too large to email."
                )
                raise typer.Exit(1)
        else:
            print_error(
                f"File is {size_str} (over 24 MB email limit). "
                f"Cannot send files this large via email."
            )
            raise typer.Exit(1)

    # Send via email
    if not no_send:
        with spinner(f"Sending to {config.kindle.email}..."):
            try:
                send_to_kindle(
                    file_path=send_path,
                    kindle_email=config.kindle.email,
                    smtp_config=config.smtp,
                )
            except SendError as e:
                print_error(str(e))
                raise typer.Exit(1)
            finally:
                # Clean up temp files
                if is_epub and no_save and send_path != file:
                    send_path.unlink(missing_ok=True)
                if temp_compressed is not None:
                    temp_compressed.unlink(missing_ok=True)

        print_success(f"Sent to {config.kindle.email}")
    elif not is_epub:
        print_info("Nothing to do (use without --no-send to send to Kindle)")

    console.print()


# ---------------------------------------------------------------------------
# fix command
# ---------------------------------------------------------------------------

@app.command()
def fix(
    epub_file: Annotated[
        Path,
        typer.Argument(help="Path to the EPUB file to fix."),
    ],
    output: Annotated[
        Optional[Path],
        typer.Option("--output", "-o", help="Output path for the fixed EPUB."),
    ] = None,
    language: Annotated[
        Optional[str],
        typer.Option("--language", "-l", help="Override language code (ISO 639)."),
    ] = None,
    title: Annotated[
        Optional[str],
        typer.Option("--title", "-t", help="Override book title."),
    ] = None,
    author: Annotated[
        Optional[str],
        typer.Option("--author", "-a", help="Override book author."),
    ] = None,
) -> None:
    """Fix an EPUB for Kindle compatibility without sending."""
    if epub_file.suffix.lower() != ".epub":
        print_header()
        print_error("The fix command only works with EPUB files. Use 'send' for other formats.")
        raise typer.Exit(1)

    send(
        file=epub_file,
        no_send=True,
        no_save=False,
        output=output,
        language=language,
        title=title,
        author=author,
    )


# ---------------------------------------------------------------------------
# config commands
# ---------------------------------------------------------------------------

@config_app.callback(invoke_without_command=True)
def config_setup(ctx: typer.Context) -> None:
    """Interactively set up sendtokindle configuration."""
    if ctx.invoked_subcommand is not None:
        return

    print_header()
    console.print("  [info]Setting up configuration...[/]\n")

    existing = load_config()

    # -- SMTP --
    console.print("  [bold]SMTP Settings[/]")
    host = Prompt.ask(
        "    Host", default=existing.smtp.host or "smtp.gmail.com", console=console
    )
    port = int(
        Prompt.ask(
            "    Port", default=str(existing.smtp.port or 587), console=console
        )
    )
    username = Prompt.ask(
        "    Username (email)", default=existing.smtp.username or "", console=console
    )
    password = Prompt.ask(
        "    Password",
        password=True,
        default=existing.smtp.password or "",
        console=console,
    )
    use_tls = Confirm.ask(
        "    Use TLS?", default=existing.smtp.use_tls, console=console
    )

    console.print()

    # -- Kindle --
    console.print("  [bold]Kindle Settings[/]")
    kindle_email = Prompt.ask(
        "    Kindle email", default=existing.kindle.email or "", console=console
    )
    if kindle_email and not kindle_email.endswith("@kindle.com"):
        console.print("  [warning]\u26a0  Address does not end with @kindle.com[/]")

    console.print()

    # -- Output --
    console.print("  [bold]Output Settings[/]")
    suffix = Prompt.ask(
        "    Fixed file suffix",
        default=existing.output.suffix or "_fixed",
        console=console,
    )

    console.print()

    # Save
    config = AppConfig(
        smtp=SMTPConfig(
            host=host,
            port=port,
            username=username,
            password=password,
            use_tls=use_tls,
        ),
        kindle=KindleConfig(email=kindle_email),
        output=OutputConfig(suffix=suffix),
    )
    save_config(config)
    print_success(f"Configuration saved to {CONFIG_PATH}")
    console.print()


@config_app.command("show")
def config_show() -> None:
    """Display the current configuration."""
    from rich.table import Table

    print_header()

    if not config_exists():
        print_error(f"No configuration found at {CONFIG_PATH}")
        console.print("  [dim]Run 'sendtokindle config' to set up.[/]")
        raise typer.Exit(1)

    config = load_config()

    table = Table(
        title="  Configuration",
        border_style="dim cyan",
        title_style="bold cyan",
        show_lines=False,
        padding=(0, 1),
    )
    table.add_column("Setting", style="bold")
    table.add_column("Value")

    table.add_row("SMTP Host", config.smtp.host)
    table.add_row("SMTP Port", str(config.smtp.port))
    table.add_row("SMTP Username", config.smtp.username)
    table.add_row(
        "SMTP Password", "\u2022\u2022\u2022\u2022\u2022\u2022\u2022\u2022" if config.smtp.password else "[red]not set[/]"
    )
    table.add_row("Use TLS", "[green]yes[/]" if config.smtp.use_tls else "[red]no[/]")
    table.add_row("Kindle Email", config.kindle.email or "[red]not set[/]")
    table.add_row("Output Suffix", config.output.suffix)

    console.print(table)
    console.print()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _default_output_path(input_path: Path, suffix: str) -> Path:
    """Generate output path like 'book_fixed.epub' from 'book.epub'."""
    return input_path.with_stem(input_path.stem + suffix)
