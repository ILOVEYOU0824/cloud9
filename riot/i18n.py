"""Response language for the dashboard: Korean (default) or English.

The server sets LANG for the length of one request (ThreadingHTTPServer: one thread per request), and the
text builders in plan, skills and comp call t(ko, en) where they write a sentence.
"""
import contextlib
import contextvars

LANG = contextvars.ContextVar("lang", default="ko")
LANGS = ("ko", "en")


def t(ko, en):
    return en if LANG.get() == "en" else ko


def is_en():
    return LANG.get() == "en"


@contextlib.contextmanager
def using(lang):
    """with using("en"): ...  Anything but "en"/"ko" means Korean."""
    token = LANG.set(lang if lang in LANGS else "ko")
    try:
        yield
    finally:
        LANG.reset(token)
