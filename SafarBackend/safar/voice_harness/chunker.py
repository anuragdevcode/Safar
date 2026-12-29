"""Early first-clause sentence chunker for low-TTFA streaming TTS."""


class SentenceChunker:
    """Accumulates streamed LLM text deltas and emits speakable clauses early.

    The first chunk flushes at ~5 words on a clause boundary to cut Time-To-First-Audio,
    while subsequent chunks use fuller sentence / 12-word thresholds for smooth prosody.
    """

    def __init__(
        self,
        clause_word_threshold: int = 12,
        first_clause_word_threshold: int = 5,
    ) -> None:
        self._buffer = ""
        self._emitted_count = 0
        self._clause_threshold = clause_word_threshold
        self._first_clause_threshold = first_clause_word_threshold

    def push(self, delta: str) -> list[str]:
        self._buffer += delta
        ready: list[str] = []

        while True:
            sentence_end = self._find_sentence_boundary(self._buffer)
            if sentence_end >= 0:
                piece = self._buffer[: sentence_end + 1].strip()
                self._buffer = self._buffer[sentence_end + 1 :].lstrip()
                if piece:
                    ready.append(piece)
                    self._emitted_count += 1
                continue

            threshold = (
                self._first_clause_threshold if self._emitted_count == 0 else self._clause_threshold
            )
            words = self._buffer.split()
            if len(words) >= threshold:
                min_index = 12 if self._emitted_count == 0 else 20
                clause_end = self._find_clause_boundary(self._buffer, min_index)
                if clause_end >= 0:
                    piece = self._buffer[: clause_end + 1].strip()
                    self._buffer = self._buffer[clause_end + 1 :].lstrip()
                    if piece:
                        ready.append(piece)
                        self._emitted_count += 1
                    continue
            break

        return ready

    def flush(self) -> list[str]:
        rest = self._buffer.strip()
        self._buffer = ""
        if not rest:
            return []
        self._emitted_count += 1
        return [rest]

    def reset(self) -> None:
        self._buffer = ""
        self._emitted_count = 0

    _ABBREVIATIONS = (
        "dr.",
        "mr.",
        "mrs.",
        "ms.",
        "prof.",
        "st.",
        "rs.",
        "inr.",
        "approx.",
        "etc.",
        "vs.",
        "e.g.",
        "i.e.",
    )

    @classmethod
    def _find_sentence_boundary(cls, text: str) -> int:
        length = len(text)
        for i, ch in enumerate(text):
            if ch in (".", "?", "!", "।", "॥"):
                nxt = text[i + 1] if i + 1 < length else None
                if ch == "." and i > 0 and text[i - 1].isdigit() and nxt and nxt.isdigit():
                    continue
                if ch == ".":
                    prefix = text[: i + 1].lower()
                    if any(
                        prefix.endswith(abbr)
                        and (len(prefix) == len(abbr) or not prefix[-len(abbr) - 1].isalpha())
                        for abbr in cls._ABBREVIATIONS
                    ):
                        continue
                if ch == "।" and nxt == "।":
                    continue
                if ch == "." and nxt is None and i > 0:
                    if text[i - 1].isdigit():
                        continue
                    word_start = i
                    while word_start > 0 and text[word_start - 1].isalpha():
                        word_start -= 1
                    frag_len = i - word_start
                    if 1 <= frag_len <= 2 and (word_start == 0 or not text[word_start - 1].isalnum()):
                        continue
                if nxt is None or nxt.isspace():
                    return i
        return -1

    @staticmethod
    def _find_clause_boundary(text: str, min_index: int) -> int:
        length = len(text)
        for i in range(length - 1, min_index - 1, -1):
            ch = text[i]
            nxt = text[i + 1] if i + 1 < length else " "
            if ch in (",", ";", ":", "—") and nxt.isspace():
                return i
        return -1
