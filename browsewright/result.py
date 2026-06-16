"""
Browsewright — Structured result object returned by search().

Kept in its own module to avoid circular imports (main, cli, server, and
batch_test all import it without pulling in the heavy browser/LLM stack).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass
class SearchResult:
    """The outcome of a single search() call.

    Attributes:
        answer:     The extracted answer text (LLM synthesis of the page).
        url:        The URL that was searched.
        goal:       The extraction goal that was given.
        success:    True if an answer was produced without a fatal error.
                    Note: a page that blocks access (paywall/captcha) may still
                    return success=True with an answer explaining it was blocked.
        stage:      Which pipeline stage produced the answer:
                    "common_crawl" | "api" | "browser" | "blocked" | "error".
        vendor:     Detected bot-protection vendor ("none", "cloudflare_free", ...).
        tokens_in:  Total LLM input tokens used.
        tokens_out: Total LLM output tokens used.
        elapsed_s:  Wall-clock seconds for the whole call.
        error:      Error message if something failed (empty on success).
        log:        Captured diagnostic log (populated only when verbose=False).
    """

    answer: str
    url: str
    goal: str
    success: bool = False
    stage: str = ""
    vendor: str = "none"
    tokens_in: int = 0
    tokens_out: int = 0
    elapsed_s: float = 0.0
    error: str = ""
    log: str = field(default="", repr=False)

    @property
    def tokens_total(self) -> int:
        return self.tokens_in + self.tokens_out

    def to_dict(self) -> dict:
        """JSON-serializable view (drops the verbose log)."""
        d = asdict(self)
        d.pop("log", None)
        d["tokens_total"] = self.tokens_total
        return d

    def __str__(self) -> str:
        return self.answer
