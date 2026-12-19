def escape_like(term: str) -> str:
    """Escape LIKE wildcards so a search for "%" or "_" matches those characters only."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def contains_pattern(term: str) -> str:
    """An ILIKE pattern (escape character backslash) matching `term` anywhere.

    NUL is dropped: Postgres text cannot hold it, so it can never match and would
    otherwise fail the whole query.
    """
    return f"%{escape_like(term.replace(chr(0), ''))}%"
