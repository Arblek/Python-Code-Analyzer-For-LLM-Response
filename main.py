from safety_checker import VisitNodesSafety
from llm_prompts import code_prompt_and_tests
from grader import grade
from rich.console import Console
from rich import print
from rich.syntax import Syntax
from rich.markup import escape

console = Console()
timeout = 5  # seconds per test

for task_counter, (func_name, code, tests, api_error) in enumerate(code_prompt_and_tests(), start=1):
    console.rule(characters="=", style="blue")
    console.rule(f"{task_counter}: {escape(func_name)}", characters="=", style="blue")
    console.rule(characters="=", style="blue")

    if api_error:
        console.rule("[bold red]API ERROR - TASK SKIPPED[/bold red]", characters="=", style="red")
        print(f"[bold red] {escape(api_error)} [/bold red]")
        console.rule(characters="=", style="red")
        continue

    console.rule("CODE", characters="=", style="white")
    if code:
        # Syntax renders the code verbatim (no markup parsing) with highlighting
        console.print(Syntax(code, "python", line_numbers=True))
    else:
        print("[bold red] No Python code block found in the response [/bold red]")
    console.rule(characters="=", style="white")

    safecheck = VisitNodesSafety(code)

    if not safecheck.errors:
        final_grade, total_grades, pass_grades, failed_tests = grade(code, tests, timeout)
        if failed_tests:
            console.rule("[bold red] FAILED TESTS [/bold red]", characters="=", style="red")
            print(" ")

            for failed in failed_tests:
                print(f"[bold red] {escape(failed)} [/bold red]")

            print(" ")
            console.rule(characters="=")
        print(f"[bold green] Tests passed {pass_grades}/{total_grades} [/bold green]")
        print(f"[bold green] Tests grade: {final_grade:.1f} [/bold green]")
    else:
        console.rule("[bold red]THE CODE IS BROKEN[/bold red]", characters="=", style="red")
        errors = safecheck.errors
        for error in errors:
            print(f"[bold red] {escape(error)} [/bold red]")
        console.rule(characters="=", style="red")
