"""Ask the LLM for code and tests for each task in prompt.json, and grade the code.

    python main.py
"""
from safety_checker import VisitNodesSafety
from llm_prompts import code_and_tests, generate_code
from grader import GradeReport, grade
from runner import InvalidTestsError, parse_tests
from rich.console import Console
from rich import print
from rich.syntax import Syntax
from rich.markup import escape

console = Console()


def show_heading(number, func_name):
    console.rule(characters="=", style="blue")
    console.rule(f"{number}: {escape(func_name)}", characters="=", style="blue")
    console.rule(characters="=", style="blue")


def show_errors(title, errors):
    console.rule(f"[bold red]{title}[/bold red]", characters="=", style="red")
    for error in errors:
        print(f"[bold red] {escape(error)} [/bold red]")
    console.rule(characters="=", style="red")


def show_code(code):
    console.rule("CODE", characters="=", style="white")
    if code:
        # Syntax renders the code verbatim (no markup parsing) with highlighting
        console.print(Syntax(code, "python", line_numbers=True))
    else:
        print("[bold red] No Python code block found in the response [/bold red]")
    console.rule(characters="=", style="white")


def show_report(report: GradeReport):
    if report.failures:
        console.rule("[bold red] FAILED TESTS [/bold red]", characters="=", style="red")
        print(" ")

        for failed in report.failures:
            print(f"[bold red] {escape(failed)} [/bold red]")

        print(" ")
        console.rule(characters="=")
    print(f"[bold green] Tests passed {report.passed}/{report.total} [/bold green]")
    print(f"[bold green] Tests grade: {report.score:.1f} [/bold green]")


def check_task(number, task, code, reply, api_error):
    show_heading(number, task["func"])
    if api_error:
        show_errors("API ERROR - TASK SKIPPED", [api_error])
        return

    show_code(code)
    errors = VisitNodesSafety(code).errors
    if errors:
        show_errors("THE CODE IS BROKEN", errors)
        return

    try:
        report = grade(code, parse_tests(reply))
    except InvalidTestsError as e:
        report = GradeReport(failures=(str(e),))
    show_report(report)


def main():
    for number, result in enumerate(code_and_tests(generate_code), start=1):
        check_task(number, *result)


if __name__ == "__main__":
    main()
