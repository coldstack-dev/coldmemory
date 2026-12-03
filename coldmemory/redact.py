"""Remove credentials from text while keeping line numbers unchanged."""

import math
import re
from collections import Counter

MARK = "[REDACTED]"

_PEM = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----.*?"
    r"(?:-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----|\Z)", re.S)

_TOKENS = re.compile("|".join((
    r"\b(?:AKIA|ASIA|AGPA|AIDA|AROA)[A-Z0-9]{16}\b",
    r"\bgh[pousr]_[A-Za-z0-9]{20,}",
    r"\bgithub_pat_[A-Za-z0-9_]{20,}",
    r"\bglpat-[\w-]{16,}",
    r"\bsk-[\w-]{16,}",
    r"\b[sr]k_(?:live|test)_[A-Za-z0-9]{10,}",
    r"\bwhsec_[A-Za-z0-9+/=]{16,}",
    r"\bxox[abeoprs]-[A-Za-z0-9-]{10,}",
    r"\bxapp-[A-Za-z0-9-]{10,}",
    r"\bAIza[\w-]{30,}",
    r"\bya29\.[\w-]{20,}",
    r"\bhf_[A-Za-z0-9]{20,}",
    r"\bnpm_[A-Za-z0-9]{30,}",
    r"\bpypi-[\w-]{20,}",
    r"\bSG\.[\w-]{10,}\.[\w-]{10,}",
    r"\bdop_v1_[a-f0-9]{20,}",
    r"\bshp(?:at|ca|pa|ss)_[A-Fa-f0-9]{20,}",
    r"\b(?:ntn|secret)_[A-Za-z0-9]{20,}",
    r"\blin_api_[A-Za-z0-9]{20,}",
    r"\btskey-[\w-]{16,}",
    r"\bAGE-SECRET-KEY-1[A-Z0-9]{20,}",
    r"\beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]*",
    r"https://hooks\.slack\.com/[^\s)>\]]+",
    r"https://(?:\w+\.)?discord(?:app)?\.com/api/webhooks/[^\s)>\]]+",
)))

_SP = r"[^\S\n]*"
_WRAP = r"[\"'`*_]*"
_KEY = (r"(?:secret|token|api[ _-]?key|access[ _-]?key|account[ _-]?key|private[ _-]?key|"
        r"signing[ _-]?key|encryption[ _-]?key|credentials?)")

_AFTER_PREFIX = (
    re.compile(r"(?P<keep>\b[a-z][a-z0-9+.-]*://[^\s/:@]*:)[^\s/@]+(?=@)", re.I),
    re.compile(r"(?P<keep>\b(?:bearer|basic)[^\S\n]+)[\w.~+/=-]{16,}", re.I),
    re.compile(rf"(?P<keep>(?:password|passphrase|passcode|passwd|pwd)\w*{_WRAP}{_SP}[:=]{_SP})[^\n]+", re.I),
    re.compile(rf"(?P<keep>(?:password|passphrase|passcode|passwd|pwd|{_KEY})\w*{_WRAP}{_SP}\|{_SP})[^|\n]+", re.I),
    re.compile(rf"(?P<keep>{_KEY}[\w.-]*{_WRAP}{_SP}=>?{_SP}{_WRAP})[^\s\"'`]+", re.I),
    re.compile(rf"(?P<keep>{_KEY}[\w.-]*{_WRAP}{_SP}:{_SP}{_WRAP})(?=[^\s\"'`]*\d|[^\s\"'`]{{16}})[^\s\"'`]{{6,}}", re.I),
    re.compile(rf"(?P<keep>\b(?:password|passphrase|passcode|pin|{_KEY}){_SP}(?:code{_SP})?(?:is|was){_SP}{_WRAP})"
               r"(?=[^\s\"'`]*\d)[^\s\"'`]{4,}", re.I),
    re.compile(r'(?P<keep>\b(?:machine\s+\S+|default(?=\s+(?:login|account|port|password)\s))'
               r'(?:\s+(?:login|account|port)\s+(?:"(?:\\.|[^"\\])*"|\S+))*\s+password\s+)'
               r'(?:"(?:\\.|[^"\\])*"|\S+)', re.I),
)

_RANDOM = re.compile(
    r"(?<![A-Za-z0-9/+=])[A-Za-z0-9/+]{40}(?![A-Za-z0-9/+=])|(?<![A-Za-z0-9])[A-Za-z0-9]{24,}(?![A-Za-z0-9])")


def _looks_random(match):
    value = match.group()
    if (re.search(r"[a-z]{8}", value) or not re.search(r"[a-z]", value)
            or not re.search(r"[A-Z]", value) or not re.search(r"\d", value)):
        return value
    size = len(value)
    entropy = -sum(n / size * math.log2(n / size) for n in Counter(value).values())
    return MARK if entropy >= 4.0 else value


def scrub(text):
    text = _PEM.sub(lambda m: MARK + "\n" * m.group().count("\n"), text)
    text = _TOKENS.sub(MARK, text)
    for pattern in _AFTER_PREFIX:
        text = pattern.sub(lambda m: m["keep"] + MARK, text)
    return _RANDOM.sub(_looks_random, text)
