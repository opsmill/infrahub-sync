import builtins

from rich import print as rprint

builtins.rprint = rprint  # ty: ignore[missing-attribute]  # injecting rich.print as a test-global helper
