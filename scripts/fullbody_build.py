"""The build half of the full-body sprite settings: what a world's builder and audit read, with no drawing code.

This module holds only what the audit tool needs today. The world builder's move adds the rest of the build half
(the check of a full-body world's settings, the prompt and normalisation records, the bust and version sets and the
stage block) to this same module. It imports no image library beyond what those functions need and no drawing code.
"""


def is_full_body(art: dict) -> bool:
    """True when the world's art settings (art.json) declare a full-body sprite world."""
    return art.get("sprite_type") == "full_body"
