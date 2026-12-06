"""
Instructions about *who* should answer, written in the message itself.

    "use the smart agent to search for repos about mcp"
    -> Directive(model="smart-agent", sticky=False, cleaned="search for repos about mcp")

    "from now on use claude"      -> sticky: the model picker switches too
    "do it for free" / "no paid models" -> the Smart Agent
    "go back to auto"             -> automatic routing again

Only clear instructions count: at the start of the message ("use X to ...",
"ask X: ..."), at the end ("... using X", "... with the smart agent"), or a
whole sentence ("From now on, use opus."). "find repos built with gemini" is a
search, not an instruction, and is left alone.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List, Optional

from .models import MODEL_CATALOG, SMART_AGENT, is_available

AUTO = "auto"

# Spoken names -> a model id, a provider ("@anthropic": the provider's best
# model for the message's tier), the Smart Agent or auto. Longest names first.
ALIASES: Dict[str, str] = {
    "smart agent": SMART_AGENT, "local agent": SMART_AGENT, "built-in agent": SMART_AGENT,
    "builtin agent": SMART_AGENT, "free agent": SMART_AGENT, "offline agent": SMART_AGENT,
    "claude haiku": "claude-haiku-5-5", "haiku": "claude-haiku-5-5",
    "claude opus": "claude-opus-5-5", "opus": "claude-opus-5-5",
    "claude": "@anthropic", "anthropic": "@anthropic",
    "gpt-6 luna": "gpt-6-luna", "gpt 6 luna": "gpt-6-luna", "gpt-6": "gpt-6-luna", "luna": "gpt-6-luna",
    "gpt-4o": "gpt-4o", "gpt 4o": "gpt-4o", "4o": "gpt-4o",
    "chatgpt": "@openai", "openai": "@openai", "gpt": "@openai",
    "gemini flash-lite": "gemini-3.5-flash-lite", "gemini flash lite": "gemini-3.5-flash-lite",
    "flash-lite": "gemini-3.5-flash-lite", "flash lite": "gemini-3.5-flash-lite",
    "gemini 3.8 flash": "gemini-3.8-flash", "gemini 3.8": "gemini-3.8-flash", "gemini flash": "gemini-3.8-flash",
    "gemini": "@gemini",
    "gpt-oss": "gpt-oss-120b", "gpt oss": "gpt-oss-120b", "groq": "gpt-oss-120b",
    "ollama": "ollama", "local model": "ollama",
    "auto": AUTO, "automatic": AUTO, "auto mode": AUTO, "the router": AUTO, "auto routing": AUTO,
}
NAMES = sorted(ALIASES, key=len, reverse=True)
NAME = r"(?:the\s+)?(?P<name>" + "|".join(re.escape(n) for n in NAMES) + r")(?:\s+(?:model|agent|ai|mode|llm))?"

STICKY = r"(?:from now on|for now on|from here on|going forward|always|for the rest of (?:this|the) (?:chat|conversation)|by default)"
START_VERBS = r"(?:use|using|ask|try|switch to|change to|go back to|switch back to|stick (?:to|with)|keep using|only use|route (?:it |this )?to|answer with|reply with|with|via)"
END_VERBS = r"(?:using|with|via|through|by|on)"
NOT_AN_INSTRUCTION = r"(?:built|made|written|integrat\w*|powered|compatible|works?|support\w*|related|uses?|repos?|repositories|projects?|apps?|tools?|libraries|library)\s*$"

FREE = re.compile(
    r"(?:^|[\s,;.])(?:(?:do (?:it|this|that) )?for free|without (?:any )?(?:paid |api |ai )?(?:models?|keys?|llms?|ai)|"
    r"(?:no|don'?t use|do not use|without) (?:any )?(?:paid|api|cloud|external|ai)(?: models?| keys?| llms?| calls?)?|"
    r"offline)(?=$|[\s,;:.!?])", re.I)

START = re.compile(rf"^\s*(?:please\s+|pls\s+|can you\s+|could you\s+)?(?:{STICKY}[,\s]+)?{START_VERBS}\s+{NAME}"
                   rf"(?:\s+{STICKY})?\s*(?:[:,\-–]|\s+(?:to|and|for|then)\b|$)", re.I)
END = re.compile(rf"[,\s]+(?:{STICKY}\s+)?{END_VERBS}\s+{NAME}(?:\s+{STICKY})?(?:\s+please)?\s*[.!?]*\s*$", re.I)
SENTENCE = re.compile(rf"(?:^|(?<=[.!?])\s+)(?:please\s+)?(?:{STICKY}[,\s]+)?{START_VERBS}\s+{NAME}(?:\s+{STICKY})?\s*[.!?]+(?=\s|$)", re.I)


@dataclass
class Directive:
    target: str          # model id, "@provider", SMART_AGENT or AUTO
    sticky: bool         # also change the model picker for later messages
    cleaned: str         # the message with the instruction removed
    phrase: str          # the words that were recognised

    @property
    def only_instruction(self) -> bool:
        """True for "use opus from now on": nothing left to answer."""
        return not re.sub(r"[\s.,!?;:]|please|thanks?|thank you|ok(ay)?", "", self.cleaned, flags=re.I)


SWITCH_VERBS = re.compile(r"\b(?:switch|change|go back|stick|keep using)\b", re.I)


def _tidy(text: str) -> str:
    return re.sub(r"\s{2,}", " ", text).strip(" ,;:-–")


def parse(prompt: str) -> Optional[Directive]:
    """The instruction in `prompt`, if there is one."""
    text = prompt.strip()
    for pattern in (START, SENTENCE, END):
        m = pattern.search(text)
        if not m:
            continue
        if pattern is END and re.search(NOT_AN_INSTRUCTION, text[:m.start()], re.I):
            continue  # "repos built with gemini"
        target = ALIASES[m.group("name").lower()]
        # "from now on", "switch to X" and "go back to auto" last beyond this message.
        sticky = bool(re.search(STICKY, m.group(0), re.I) or SWITCH_VERBS.search(m.group(0))) or target == AUTO
        cleaned = _tidy(text[:m.start()] + " " + text[m.end():])
        return Directive(target, sticky, cleaned, m.group(0).strip(" ,"))
    m = FREE.search(text)
    if m:
        sticky = bool(re.search(STICKY, text, re.I))
        cleaned = text[:m.start()] + " " + text[m.end():]
        cleaned = re.sub(STICKY, " ", cleaned, flags=re.I) if sticky else cleaned
        return Directive(SMART_AGENT, sticky, _tidy(cleaned), m.group(0).strip(" ,;."))
    return None


def resolve(target: str, tier: int, api_keys: Dict[str, str]) -> str:
    """Turn a provider name ("@anthropic") into one of its models."""
    if not target.startswith("@"):
        return target
    provider = target[1:]
    models = [m for m, info in MODEL_CATALOG.items() if info["provider"] == provider]
    want = 2 if tier == 2 else 1
    models.sort(key=lambda m: (MODEL_CATALOG[m]["tier"] != want, not is_available(m, api_keys)))
    return models[0]


def provider_label(target: str) -> str:
    return {"@anthropic": "Claude", "@openai": "OpenAI", "@gemini": "Gemini"}.get(target, target)


def mentioned(prompt: str) -> List[str]:
    """Model names in the text (for tests and debugging)."""
    low = prompt.lower()
    return [n for n in NAMES if re.search(rf"\b{re.escape(n)}\b", low)]
