"""Broken or Not? A terminal game: decide whether LLM-written code works.

    python game.py              play (builds or prepares the task pool if needed)
    python game.py --refresh    regenerate the task pool with the LLM first
    python game.py --seed 42    repeatable rounds
"""
import argparse
import random

from rich.console import Console
from rich.markup import escape
from rich.prompt import IntPrompt, Prompt
from rich.syntax import Syntax

from pool_store import is_playable, load_pool, playable_tasks
from session import GameSession, PublicRound, Reveal

console = Console()


def get_pool(refresh):
    cached = load_pool()
    if cached and not refresh and all(map(is_playable, cached)):
        return cached

    # Imported here: playing from a ready pool needs neither the code runner nor the LLM
    from pool_builder import update_pool

    if refresh or not cached:
        console.print("[bold]Building the task pool with the LLM, this takes a few minutes...[/bold]")
    else:
        console.print("[bold]Preparing the rounds (no API calls), this takes about a minute...[/bold]")

    def report(func, problem):
        if problem:
            console.print(f"  [red]✗[/red] {escape(func)}: {escape(problem)}")
        else:
            console.print(f"  [green]✓[/green] {escape(func)}")

    pool, kept = update_pool(cached, refresh, report)
    if kept:
        console.print(f"[yellow]Kept the previous version of {kept} task(s) that couldn't be refreshed.[/yellow]")
    return pool


def show_code(code, highlight=()):
    console.print(Syntax(code, "python", line_numbers=True, highlight_lines=set(highlight)))


def ask_verdict():
    console.print("  [bold]1[/bold] The code works   [bold]2[/bold] The code is broken   [bold]q[/bold] Quit")
    return Prompt.ask("Your answer", choices=["1", "2", "q"], show_choices=False)


def ask_line(last):
    while True:
        line = IntPrompt.ask(f"Which line is the bug on? [1-{last}]")
        if 1 <= line <= last:
            return line
        console.print(f"[red]Pick a line between 1 and {last}.[/red]")


def show_reveal(reveal: Reveal, hard):
    if reveal.verdict_correct:
        console.print(f"[bold green]Correct! +{reveal.points}[/bold green]")
    else:
        console.print("[bold red]Wrong![/bold red]")

    if not reveal.broken:
        console.print("[green]The code works: it passes every test.[/green]")
        return

    lines = ", ".join(str(n) for n in reveal.bug_lines)
    console.print(f"[red]The code was broken on line {lines}: {escape(reveal.change)}[/red]")
    if hard and reveal.line_correct is False:
        console.print("[yellow]You found the bug, but not the right line.[/yellow]")
    console.print(f"[dim]First failing test: {escape(reveal.failure)}[/dim]")
    console.rule("Correct code", style="green")
    show_code(reveal.correct_code, reveal.bug_lines)


def show_round(shown: PublicRound, session: GameSession):
    console.rule(f"Round {shown.number}  ·  score {session.score}  ·  streak {session.streak}", style="blue")
    console.print(f"[bold]{escape(shown.signature)}[/bold]: {escape(shown.description)}\n")
    show_code(shown.code)


def play(session: GameSession):
    while True:
        shown = session.next_round()
        show_round(shown, session)

        answer = ask_verdict()
        if answer == "q":
            break
        says_broken = answer == "2"
        line = ask_line(shown.line_count) if shown.hard and says_broken else None

        show_reveal(session.answer(shown.number, says_broken, line), shown.hard)

        if Prompt.ask("\nPress Enter for the next round, or q to quit",
                      default="", show_default=False).strip().lower() == "q":
            break

    console.rule("Game over", style="blue")
    console.print(f"Rounds played: {session.played}   Score: {session.score}   Best streak: {session.best_streak}")


def main():
    parser = argparse.ArgumentParser(description="Broken or Not? Spot the bug in LLM-written code.")
    parser.add_argument("--refresh", action="store_true", help="regenerate the task pool with the LLM")
    parser.add_argument("--seed", type=int, help="random seed, for repeatable games")
    args = parser.parse_args()

    try:
        pool = playable_tasks(get_pool(args.refresh))
        if not pool:
            console.print("[bold red]No usable tasks: check your API key and prompt.json.[/bold red]")
            return

        console.rule("[bold]Broken or Not?[/bold]", style="blue")
        console.print("[bold]easy[/bold]: say whether the code works.  "
                      "[bold]hard[/bold]: if it's broken, also find the line with the bug.")
        level = Prompt.ask("Difficulty", choices=["easy", "hard"], default="easy")

        rng = None if args.seed is None else random.Random(args.seed)
        play(GameSession(pool, level == "hard", rng))
    except (KeyboardInterrupt, EOFError):
        console.print("\nBye!")


if __name__ == "__main__":
    main()
