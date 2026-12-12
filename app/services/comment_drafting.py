from typing import Literal


def draft_comment(tone: Literal["professional", "friendly"]) -> str:
    if tone == "friendly":
        return "Thanks for sharing this update! We'd love to learn more."
    return "Thank you for sharing this update. We would be interested in learning more."
