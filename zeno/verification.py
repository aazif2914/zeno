"""Evidence shared by the two navigation runners. Never infer completion from a plan."""
import re
import unicodedata


def normalize(value):
    text = unicodedata.normalize("NFKC", str(value)).casefold()
    text = re.sub(r"\bwi[\s\-‑‐]?fi\b", "wifi", text)
    text = re.sub(r"(?<!\w)#\s*(?=\d)", "", text)
    return " ".join(text.split()).strip(" .?!")


def destination(goal):
    """Return accepted destination labels only for commands with observable outcomes."""
    text = normalize(goal)
    match = re.fullmatch(r"(?:please )?(?:show|open|view|go to|navigate to|find|visit) (?:the )?(.+)", text)
    if not match:
        return set()
    name = match[1]
    return {name} - {"", "settings", "home", "page", "menu"}


def matches(goal, labels):
    names = destination(goal)
    return sum(normalize(label) in names for label in labels)


def visible_change(before, current, expected):
    target = normalize(expected)
    return (bool(target) and target not in {normalize(t) for t in before}
            and sum(normalize(t) == target for t in current) == 1)
