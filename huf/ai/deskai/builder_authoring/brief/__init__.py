"""The brief of a page: why it exists, for whom, and what follows from that.

``contract`` checks the author's answers, ``plan`` turns them into style, order and actions, ``rules`` judges the result.
"""

from .contract import KEYS, NEEDED, missing, normalize, schema_text

__all__ = ["KEYS", "NEEDED", "missing", "normalize", "schema_text"]
