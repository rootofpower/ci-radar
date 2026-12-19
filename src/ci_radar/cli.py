"""Command-line interface.

Milestone 0 ships `--version` and `serve`. Later milestones add
`backfill`, `classify`, `flaky` and `dora`.
"""

from typing import Annotated

import typer
import uvicorn

from ci_radar import __version__
from ci_radar.api.app import create_app

app = typer.Typer(
    name="ci-radar",
    help="CI reliability radar for GitHub Actions.",
    no_args_is_help=True,
    add_completion=False,
)


def _print_version(value: bool) -> None:
    if value:
        typer.echo(f"ci-radar {__version__}")
        raise typer.Exit


@app.callback()
def main(
    version: Annotated[
        bool,
        typer.Option(
            "--version",
            callback=_print_version,
            is_eager=True,
            help="Show the version and exit.",
        ),
    ] = False,
) -> None:
    """CI reliability radar for GitHub Actions."""


@app.command()
def serve(
    host: Annotated[str, typer.Option(help="Interface to bind to.")] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="Port to listen on.")] = 8000,
) -> None:
    """Run the HTTP API (webhook receiver, JSON API and /metrics)."""
    uvicorn.run(
        create_app(),
        host=host,
        port=port,
        server_header=False,  # do not advertise the server software
        log_level="info",
    )
