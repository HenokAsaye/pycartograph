"""Source parsing: turning one Python file into a structured extract."""

from changegraph.parsing.python_parser import module_name_from_path, parse_source

__all__ = ["module_name_from_path", "parse_source"]
