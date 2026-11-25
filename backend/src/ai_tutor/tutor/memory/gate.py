"""A cheap self-report gate; deliberately contains no model or storage calls."""

import re

MESSAGE_MAX_CHARS = 1000
MIN_WORDS = 3



RULE_PATTERNS: tuple[str, ...] = (
    # ==========================================
    # 1. Interests, likes, dislikes and hobbies
    # ==========================================
    r"\bI\s+(?:(?:used\s+to|really|just|also|especially|absolutely|always|usually|often|sometimes|still)\s+)*(?:love|loved|like|liked|enjoy|enjoyed|hate|hated|dislike|disliked|prefer|preferred|play|played|watch|watched|follow|followed|support|supported|collect|collected|study|studied|learn|learned)\b",

    r"\bI(?:['’]m|\s+am)\s+(?:(?:really|currently|still|often|sometimes)\s+)*(?:playing|watching|following|supporting|collecting|studying|learning)\b",

    r"\bI(?:['’]m|\s+am)\s+(?:(?:really|very|quite|pretty|especially)\s+)*(?:into|interested\s+in|a\s+fan\s+of|fond\s+of)\b",

    r"\bI(?:['’]ve|\s+(?:have|had))\s+(?:(?:always|often|sometimes|really|usually)\s+)*(?:loved|liked|enjoyed|hated|disliked|preferred|played|watched|followed|supported|collected|studied|learned)\b",

    r"\b(?:my|mera|meri|mere)\s+favou?rite\b",

    # ==========================================
    # 2. Skills and abilities
    # ==========================================
    r"\bI(?:['’]m|\s+am)\s+(?:(?:not|very|really|quite|pretty|fairly|extremely)\s+)*(?:good|great|excellent|bad|poor|terrible|brilliant|decent)\s+at\b",

    r"\bI\s+(?:can|can't|cannot|could|couldn't)\s+(?:easily\s+)?(?:play|do|solve|understand|speak|write|draw|code|cook|sing|dance)\b",

    # ==========================================
    # 3. Difficulty, ease and struggles
    # ==========================================
    r"\b(?:(?:still|honestly|actually|personally)\s*,?\s*)?I\s+(?:(?:don't|do\s+not|really|very|quite|pretty|often|sometimes|always|used\s+to|have\s+always)\s+)*(?:find|found)\b[^.!?]{0,120}\b(?:hard|difficult|tough|tricky|challenging|complicated|confusing|easy|simple|manageable)\b",

    r"\b(?:(?:still|honestly|actually|personally)\s*,?\s*)?I(?:['’]ve|\s+(?:have|had))\s+(?:(?:always|often|sometimes|still|really|usually)\s+)*found\b[^.!?]{0,120}\b(?:hard|difficult|tough|tricky|challenging|complicated|confusing|easy|simple|manageable)\b",

    r"\bI(?:['’]m|\s+am)\s+(?:(?:not|still|really|currently|often|sometimes)\s+)*finding\b[^.!?]{0,120}\b(?:hard|difficult|tough|tricky|challenging|complicated|confusing|easy|simple|manageable)\b",

    r"\bI\s+(?:(?:really|often|sometimes|always)\s+)*(?:struggle|struggled)\s+(?:a\s+lot\s+)?(?:with|to)\b",

    r"\bI(?:['’]m|\s+am)\s+(?:(?:really|currently|still)\s+)*struggling\s+(?:a\s+lot\s+)?(?:with|to)\b",

    r"\bI\s+(?:have|am having)\s+(?:a\s+)?(?:hard|difficult|tough)\s+time\s+(?:with|doing|understanding)\b",

    r"\bI\s+(?:have|am having)\s+(?:trouble|difficulty|problems)\s+(?:with|doing|understanding)\b",

    r"\b[^.!?]{1,100}\b(?:is|are)(?:\s+not|n't)?\s+(?:(?:really|very|quite|pretty)\s+)*(?:hard|difficult|tough|tricky|challenging|confusing|easy|simple)\s+for\s+me\b",

    # ==========================================
    # 4. Goals, plans and intentions
    # ==========================================
    r"\bI\s+(?:(?:really|just|currently)\s+)*(?:want|need|hope|plan|intend|aim|wish)\s+to\b",

    r"\bI(?:['’]d|\s+would)\s+like\s+to\b",

    r"\bI\s+wanna\b",

    r"\bI(?:['’]m|\s+am)\s+(?:(?:really|currently|seriously)\s+)*(?:planning|hoping|aiming|trying|intending)\s+to\b",

    r"\bmy\s+(?:goal|dream|ambition|plan)\s+is\s+to\b",

    # ==========================================
    # 5. Studying and examination preparation
    # ==========================================
    r"\bI(?:['’]m|\s+am|\s+have\s+been|['’]ve\s+been)\s+(?:(?:currently|now|really|seriously)\s+)*(?:preparing|studying|revising|practising|practicing)\b",

    r"\bI(?:['’]m|\s+am)\s+(?:(?:currently|now|really)\s+)*getting\s+ready\s+for\b",

    r"\b(?:my|mera|meri|mere)\b[^.!?]{0,50}\bexams?\b",

    r"\bI\s+(?:have|had|will\s+have|got)\b[^.!?]{0,40}\bexams?\b",

    # ==========================================
    # 6. Hindi / Hinglish (Roman script)
    # ==========================================
    r"\b(?:mujhe|mujhko)\b[^.!?]{0,100}\b(?:pasand|achha|accha|acha)\b",

    r"\b(?:mujhe|mujhko)\b[^.!?]{0,100}\b(?:mushkil|mushkilein|aasan|asaan|aasaan|dikkat|pareshani)\b",

    r"\bsamajh\s+(?:nahi|nahin|ni)\b",

    r"\bmain\b[^.!?]{0,100}\b(?:khelta|khelti|khelte)\b",

    r"\b(?:mujhe|mujhko)\b[^.!?]{0,100}\b(?:banna|ban[- ]?na|karna|seekhna|padhna|parhna)\s+hai\b",

    r"\bmain\b[^.!?]{0,100}\b(?:chahta|chahti|chaahata|chaahati)\b",
)


_PATTERNS = tuple(re.compile(pattern, re.IGNORECASE) for pattern in RULE_PATTERNS)


def should_extract(message: str) -> bool:
    """Return whether a bounded student message resembles a self-report."""
    text = message.strip()
    word_count = len(text.split())
    return (
        MIN_WORDS <= word_count
        and len(text) <= MESSAGE_MAX_CHARS
        and any(pattern.search(text) for pattern in _PATTERNS)
    )
