"""Terminal capture with VHS: the commands are typed into a clean shell and recorded as an MP4."""
import os
import subprocess
from pathlib import Path

from scripts.demo import config

TAPE = """Output "{output}"
Set Shell "bash"
Set FontSize 30
Set Width {width}
Set Height {height}
Set Framerate {fps}
Set Padding 40
Set TypingSpeed {typing}ms
Hide
Type "export PS1='$ '; cd {workdir}; clear"
Enter
Show
{body}
Sleep {tail}s
"""


def typed(text: str) -> str:
    """A VHS Type line; backticks quote text that has double quotes."""
    return f"Type `{text}`" if '"' in text else f'Type "{text}"'


def tape_lines(command, pause: float) -> str:
    """One command: typed, entered, and the recording waits for the prompt to come back before the pause. A command is
    a string, or (string, pause). Lines after the first are typed at what the command asks for (a password prompt, the
    rest of a here-document)."""
    if isinstance(command, tuple):
        command, pause = command
    first, *rest = command.split("\n")
    lines = [typed(first), "Enter"]
    for line in rest:
        lines += [typed(line), "Enter"]
    lines += [f"Wait@600s /\\$$/", f"Sleep {pause}s"]
    return "\n".join(lines)


def record(step_id: str, commands: list, seconds_per_command: float, tail: float, workdir, env: dict, typing: int = 60,
           secret: bool = False) -> dict:
    """Type each command (in workdir, with env added to the shell's environment) and let its output show; returns the
    clip's manifest entry."""
    out = config.CLIPS / step_id
    out.mkdir(parents=True, exist_ok=True)
    output = out / "terminal.mp4"
    body = "\n".join(tape_lines(command, seconds_per_command) for command in commands)
    tape = out / "terminal.tape"
    tape.write_text(
        TAPE.format(output=output, width=config.WIDTH, height=config.HEIGHT - 120, fps=config.FPS, body=body, tail=tail,
                   workdir=workdir, typing=typing)
    )
    env = {**os.environ, **env, "PATH": f"{config.BIN}:{os.environ['PATH']}", "VHS_NO_SANDBOX": "true"}
    try:
        subprocess.run([str(config.BIN / "vhs"), str(tape)], check=True, env=env)
    finally:
        if secret:
            tape.unlink()  # it holds what was typed at a password prompt
    return {"file": str(output), "trim": 0}


def still(shot_id: str, commands: list, workdir, png: Path):
    """Type the commands, wait for each to finish, and save the screen as a PNG (VHS's Screenshot). The clip VHS needs
    as its output is thrown away."""
    out = png.parent
    out.mkdir(parents=True, exist_ok=True)
    clip = out / f"{shot_id}.mp4"
    tape = out / f"{shot_id}.tape"
    body = "\n".join(tape_lines(command, 0.5) for command in commands) + f'\nScreenshot "{png}"'
    tape.write_text(
        TAPE.format(output=clip, width=config.WIDTH, height=config.HEIGHT, fps=config.FPS, body=body, tail=0.5,
                   workdir=workdir, typing=10)
    )
    env = {**os.environ, "PATH": f"{config.BIN}:{os.environ['PATH']}", "VHS_NO_SANDBOX": "true"}
    try:
        subprocess.run([str(config.BIN / "vhs"), str(tape)], check=True, env=env)
    finally:
        tape.unlink()
        clip.unlink(missing_ok=True)
