---
name: "Code Style"
description: "Always-on conventions for code that is written, changed or reviewed: names and structure carry the explanation, a comment that says what code does is fixed by renaming or extracting, and the comments that remain say only why. Applies to code, configuration and infrastructure as code in every language."
---

# Code Style

Names and structure are what make code understandable. A comment that explains what code does marks a place where they failed, so it is a reason to change the code, not a way to finish it.

- **Fix the code before writing a comment.** When code you write or change needs an explanation to be followed, rename the variable, function or type until it states its intent, or extract the step into a named function, constant or type.
- **Let structure do the explaining.** Give each function one job at one level of abstraction, keep what changes together in one place, and split a function that needs section headings into the functions those headings name.
- **Reuse before you build.** Use a maintained library, or a feature the harness or platform already has, over code of your own: a validator for a published schema, a parser for a standard format, logging or tracking the harness keeps. Write your own only when nothing fits, and say in the pull request what you checked.
- **A comment states only why:** a constraint, a workaround, a non-obvious ordering, a rejected alternative. It never restates the code, labels a section or narrates the change being made.
- **History stays in the commit.** A reason that only makes sense against an earlier version (where something used to live, what moved, which other package does not carry it) is history, not a why: put it in the commit message and leave the file describing what is there now.

Documentation a public interface or a tool requires (docstrings, the annotations a documentation generator reads) is not a comment in this sense and stays.
