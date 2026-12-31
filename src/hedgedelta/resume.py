"""Run by Windows when you sign in (`pythonw -m hedgedelta.resume`): takes up the full download if the PC was turned off in the middle of it.
Its output goes to logs/full_run.log like the download's own."""
from .update import PROJECT

if __name__ == "__main__":
    (PROJECT / "logs").mkdir(exist_ok=True)
    from . import app

    said = app.resume_download()
    if said:
        with (PROJECT / "logs" / "full_run.log").open("a", encoding="utf-8") as f:
            f.write(f"##### resumed after sign-in: {said}\n")
