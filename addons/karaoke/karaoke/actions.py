"""Job names -> functions, for Stemrack's worker."""


def run(action: str, song: dict, folder, opts: dict, stage) -> None:
    if action == "karaoke":
        from .work import run as go
    else:
        from .render import film as go
    go(song, folder, opts, stage)


def install(say) -> None:
    from . import models

    models.install(say)
