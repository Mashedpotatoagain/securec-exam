"""Source-code similarity for post-examination review.

Method: each program is reduced to a token stream that ignores comments,
whitespace, identifier names and literal values. Overlapping k-grams of tokens
are hashed and thinned by winnowing (Schleimer, Wilkerson and Aiken, 2003, the
scheme behind MOSS). Two programs are compared by the overlap of their
fingerprint sets.

Fingerprints that also occur in the instructor's starter code, or in most
submissions for the question (boilerplate such as ``int main`` and ``scanf``
calls), are removed before comparison.

The output is a ranked list of candidate pairs for a human to read. It is not
evidence of misconduct and no penalty is derived from it.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from collections import Counter
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ExaminationQuestion, SimilarityPair, SimilarityReport, Submission, SubmissionFile

K_GRAM = 7
WINDOW = 4
MIN_TOKENS = 40          # shorter programs cannot be compared reliably
COMMON_FRACTION = 0.6    # a fingerprint in more than 60% of submissions is boilerplate
DEFAULT_THRESHOLD = 0.5
MAX_PAIRS = 200

C_KEYWORDS = frozenset(
    """auto break case char const continue default do double else enum extern float for goto if
    inline int long register restrict return short signed sizeof static struct switch typedef union
    unsigned void volatile while _Bool _Complex _Imaginary""".split()
)
# Library names are kept verbatim: calling printf is not a naming choice.
LIBRARY_NAMES = frozenset(
    """printf scanf puts gets fgets fputs getchar putchar sprintf snprintf sscanf fprintf fscanf
    malloc calloc realloc free strlen strcpy strncpy strcmp strncmp strcat strncat strchr strstr
    memset memcpy memmove memcmp abs labs sqrt pow floor ceil fabs atoi atof atol strtol exit main
    isdigit isalpha isalnum isspace isupper islower toupper tolower qsort bsearch rand srand time
    NULL EOF stdin stdout stderr size_t""".split()
)

_TOKEN = re.compile(
    r"""
    (?P<comment>//[^\n]*|/\*.*?\*/)
  | (?P<preproc>^[ \t]*\#[^\n]*)
  | (?P<string>"(?:\\.|[^"\\\n])*")
  | (?P<char>'(?:\\.|[^'\\\n])+')
  | (?P<number>\b(?:0[xX][0-9a-fA-F]+|\d+\.?\d*(?:[eE][+-]?\d+)?)[uUlLfF]*\b)
  | (?P<ident>[A-Za-z_]\w*)
  | (?P<op>->|\+\+|--|<<=|>>=|<<|>>|<=|>=|==|!=|&&|\|\||[+\-*/%&|^]=|[{}()\[\];,.?:~!<>=+\-*/%&|^])
  | (?P<newline>\n)
  | (?P<space>[ \t\r\f\v]+)
  | (?P<other>.)
    """,
    re.VERBOSE | re.DOTALL | re.MULTILINE,
)


@dataclass(frozen=True)
class Token:
    text: str
    line: int


def tokenize(source: str) -> list[Token]:
    """Normalised token stream: comments and layout removed, names abstracted."""
    tokens: list[Token] = []
    line = 1
    for match in _TOKEN.finditer(source):
        kind = match.lastgroup
        text = match.group()
        if kind == "ident":
            if text in C_KEYWORDS or text in LIBRARY_NAMES:
                tokens.append(Token(text, line))
            else:
                tokens.append(Token("ID", line))
        elif kind == "number":
            tokens.append(Token("NUM", line))
        elif kind == "string":
            tokens.append(Token("STR", line))
        elif kind == "char":
            tokens.append(Token("CHR", line))
        elif kind == "op":
            tokens.append(Token(text, line))
        elif kind == "preproc":
            directive = text.strip().split(None, 1)[0].replace(" ", "")
            tokens.append(Token(directive, line))
        line += text.count("\n")
    return tokens


def _hash(parts: list[str]) -> int:
    return int.from_bytes(hashlib.blake2b(" ".join(parts).encode(), digest_size=8).digest(), "big")


def fingerprints(tokens: list[Token], k: int = K_GRAM, window: int = WINDOW) -> dict[int, list[tuple[int, int]]]:
    """Winnowed fingerprints: hash -> list of (first line, last line) spans."""
    if len(tokens) < k:
        return {}
    texts = [t.text for t in tokens]
    grams = [(_hash(texts[i : i + k]), i) for i in range(len(tokens) - k + 1)]
    selected: dict[int, list[tuple[int, int]]] = {}
    last_index = -1
    for start in range(max(1, len(grams) - window + 1)):
        chunk = grams[start : start + window]
        value, index = min(chunk, key=lambda item: (item[0], -item[1]))
        if index != last_index:
            last_index = index
            selected.setdefault(value, []).append((tokens[index].line, tokens[index + k - 1].line))
    return selected


def compare(a: dict[int, list[tuple[int, int]]], b: dict[int, list[tuple[int, int]]]) -> tuple[float, list[dict[str, Any]]]:
    """Similarity in [0, 1] and the matching line ranges in each program."""
    if not a or not b:
        return 0.0, []
    shared = a.keys() & b.keys()
    if not shared:
        return 0.0, []
    # Overlap relative to the smaller program, so copying part of a longer
    # solution still scores highly.
    score = len(shared) / min(len(a), len(b))
    return min(score, 1.0), matching_regions(a, b, shared)


def matching_regions(
    a: dict[int, list[tuple[int, int]]], b: dict[int, list[tuple[int, int]]], shared: set[int]
) -> list[dict[str, Any]]:
    """Corresponding line ranges: each region's ``a`` lines match its ``b`` lines.

    The k-th occurrence of a shared fingerprint in one program is paired with
    the k-th in the other; neighbouring pairs are merged while both sides stay
    adjacent, so a block moved elsewhere in the file starts a new region.
    """
    pairs: list[tuple[tuple[int, int], tuple[int, int]]] = []
    for fingerprint in shared:
        spans_a, spans_b = a[fingerprint], b[fingerprint]
        for index, span_a in enumerate(spans_a):
            pairs.append((span_a, spans_b[min(index, len(spans_b) - 1)]))
    pairs.sort()
    regions: list[dict[str, Any]] = []
    for (a_start, a_end), (b_start, b_end) in pairs:
        last = regions[-1] if regions else None
        if last and a_start <= last["a"][1] + 1 and last["b"][0] - 1 <= b_start <= last["b"][1] + 1:
            last["a"][1] = max(last["a"][1], a_end)
            last["b"][1] = max(last["b"][1], b_end)
        else:
            regions.append({"a": [a_start, a_end], "b": [b_start, b_end]})
    return regions


def analyse(
    sources: dict[str, str],
    starter_code: str = "",
    threshold: float = DEFAULT_THRESHOLD,
) -> dict[str, Any]:
    """Compare every pair of ``sources`` (key -> C source).

    Returns pairs at or above ``threshold``, most similar first, plus the keys
    that were too short to compare.
    """
    token_counts: dict[str, int] = {}
    prints: dict[str, dict[int, list[tuple[int, int]]]] = {}
    for key, source in sources.items():
        tokens = tokenize(source)
        token_counts[key] = len(tokens)
        prints[key] = fingerprints(tokens)

    excluded = set(fingerprints(tokenize(starter_code)).keys()) if starter_code.strip() else set()
    if len(sources) >= 5:
        frequency = Counter(h for fp in prints.values() for h in fp)
        limit = COMMON_FRACTION * len(sources)
        excluded |= {h for h, count in frequency.items() if count > limit}
    if excluded:
        prints = {key: {h: s for h, s in fp.items() if h not in excluded} for key, fp in prints.items()}

    too_short = sorted(key for key, count in token_counts.items() if count < MIN_TOKENS)
    keys = sorted(sources)
    pairs = []
    for i, first in enumerate(keys):
        for second in keys[i + 1 :]:
            score, regions = compare(prints[first], prints[second])
            if score < threshold:
                continue
            reliable = token_counts[first] >= MIN_TOKENS and token_counts[second] >= MIN_TOKENS
            pairs.append({"a": first, "b": second, "score": round(score, 4), "regions": regions, "reliable": reliable})
    pairs.sort(key=lambda p: (-p["reliable"], -p["score"]))
    return {
        "pairs": pairs[:MAX_PAIRS],
        "too_short": too_short,
        "compared": len(keys),
        "excluded_fingerprints": len(excluded),
    }


def run_for_question(
    db: Session,
    exam_id: uuid.UUID,
    question: ExaminationQuestion,
    created_by: uuid.UUID,
    threshold: float = DEFAULT_THRESHOLD,
) -> SimilarityReport:
    """Analyse the current submissions for one question and store the report."""
    rows = db.execute(
        select(SubmissionFile, Submission.roll_number)
        .join(Submission, Submission.id == SubmissionFile.submission_id)
        .where(
            Submission.exam_id == exam_id,
            Submission.is_current.is_(True),
            SubmissionFile.question_id == question.id,
            SubmissionFile.size_bytes > 0,
        )
    ).all()
    files = {str(file.id): (file, roll) for file, roll in rows}
    result = analyse({key: file.source for key, (file, _) in files.items()}, question.starter_code, threshold)
    report = SimilarityReport(
        exam_id=exam_id,
        question_id=question.id,
        created_by=created_by,
        params={"k_gram": K_GRAM, "window": WINDOW, "threshold": threshold, "min_tokens": MIN_TOKENS},
        submission_count=len(files),
        notes=(
            f"{len(result['too_short'])} submission(s) were too short for a reliable comparison. "
            "Similarity scores identify candidates for human review only."
        ),
    )
    db.add(report)
    db.flush()
    for pair in result["pairs"]:
        db.add(
            SimilarityPair(
                report_id=report.id,
                file_a_id=uuid.UUID(pair["a"]),
                file_b_id=uuid.UUID(pair["b"]),
                roll_a=files[pair["a"]][1],
                roll_b=files[pair["b"]][1],
                score=pair["score"],
                regions=pair["regions"],
                reliable=pair["reliable"],
            )
        )
    db.flush()
    db.refresh(report)
    return report
