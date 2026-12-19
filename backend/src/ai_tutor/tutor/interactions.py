"""Interactions: how the tutor is told to reply to this message, picked by code, not a model.

A modular template set (tutor/prompts.py) has one instruction file per interaction and sends
only the turn's one, so a greeting does not carry the practice-question rules and a follow-up
is not told to start a new lesson. The pick costs no model call: the turn already knows whether
the message is a practice answer, an app button or a follow-up, and a greeting or a request to
revise is told by its words.

    practice_answer  the student answered the practice question (the app's "Your turn" card)
    learning_practice  as learning, and the answer ends with a practice question: picked by code
                     (TurnService._practice_due), as the model asked to add one "now and then"
                     added one to nearly every answer (eval of 23 Nov 2026)
    revision         "revise this chapter", "a quick recap", "summarise friction"
    greeting         "hi", "thank you", "good morning": no textbook, no lesson
    follow_up        about the answer before: "explain simpler", "why?", an app button, or a
                     short reply to the tutor's own question
    learning         anything else: a new question or topic to teach

A reply typed in the chat to the practice question the last answer ended with is a
practice_answer too, so it is never told right or wrong. A short message that starts like a
question or request and names its own topic ("Explain gravity in simple words") stays a new
question, even right after the tutor asked something.
"""

import re
from difflib import SequenceMatcher
from typing import Literal

from ai_tutor.tutor.followups import _ASKING, _POINTING
from ai_tutor.tutor.passages import _stems
from ai_tutor.tutor.quiz_topic import with_spelling_fixed

Interaction = Literal[
    "learning", "learning_practice", "follow_up", "practice_answer", "greeting", "revision"
]
INTERACTIONS: tuple[Interaction, ...] = (
    "learning",
    "learning_practice",
    "follow_up",
    "practice_answer",
    "greeting",
    "revision",
)

# Every word of a greeting or a thank-you is one of these. "ok" and "yes"/"no" are left out:
# after the tutor's question they are the student's reply, a follow-up.
_GREETING_WORDS = frozenset(
    """
    hi hii hiii hello helo hey heya namaste namaskar good morning afternoon evening night
    thanks thank thankyou thx you so much very a lot tutor teacher sir maam ma'am madam didi
    bhaiya there everyone all how are doing nice to meet bye goodbye see later dear friend
    i am im fine great well
    """.split()  # noqa: SIM905 - one word list, easier to read and edit
)
_WORD = re.compile(r"[a-z']+")
_MAX_GREETING_WORDS = 8

_REVISION = re.compile(
    r"\b(?:revise|revising|revision|recap|summar(?:y|ise|ize|ising|izing)|go over|"
    r"quick review|key points|main points)\b",
    re.IGNORECASE,
)

# A reply to the tutor's own question is short: "no", "a little", "I think it is friction".
_MAX_REPLY_WORDS = 8
# An answer to a practice question may say why: "Because Earth pulls the heavier ball more".
MAX_PRACTICE_REPLY_WORDS = 20

ReplyTo = Literal["check_in", "practice"]

# How a question or a request for a lesson starts, after an optional "hi," or "ok,".
_REQUEST_START = re.compile(
    r"^\s*(?:(?:hi|hello|hey|ok|okay|sir|maam|ma'am)\b[\s,!.]*)?"
    r"(?:what|what's|whats|why|how|when|where|which|who|explain|teach|tell me about|define|"
    r"describe|let's|lets|can you|could you|change|now|just|give me|tell me|show me|"
    # How textbook questions start: "Compare s, p and d orbitals", "Difference between metals
    # and non-metals". Asked with a Your turn card open, they were taken for its answer (manual
    # test of #55). "State" and "name" only before what they ask for, not "State is gas".
    r"compare|contrast|differentiate|distinguish|differences?\s+between|classify|list|"
    r"calculate|derive|prove|summari[sz]e|discuss|draw|"
    r"(?:state|name|write|give|mention|find|solve|make|create|prepare|build)\s+(?:me\s+)?"
    r"(?:the|a|an|any|all|some|two|three|four|"
    r"five|\d+|what|why|how|its|their|\w+'s)"
    r")\b",
    re.IGNORECASE,
)


def is_greeting(message: str) -> bool:
    """True when the message only greets, thanks or says goodbye."""
    words = _WORD.findall(message.lower())
    return 0 < len(words) <= _MAX_GREETING_WORDS and all(w in _GREETING_WORDS for w in words)


def asks_to_revise(message: str) -> bool:
    return bool(_REVISION.search(message))


# A request to be quizzed: "Quiz me on refraction", "Test me", "Test my understanding", "Check
# if I understood", "Ask me a question on it", "Give me 3 practice questions", "Can you provide
# me some questions?", "Make a quiz on this". "Test" counts only with "me", "my" or "myself":
# "Give me a test for starch", "My teacher will give us a test", "I have to take a test
# tomorrow" are not requests (review of #92). "Check" counts with "my understanding /
# knowledge", "if I understood", or as "Check me" alone (_CHECK_ME): "Check me if I am wrong,
# …?" and "How do I check myself for anaemia?" are questions (#98), as are "test myself for …"
# and "examine myself".
_QUIZ = re.compile(
    r"\bquiz\s+(?:me|myself|us)\b"
    # "Test me for my exams", not "test myself for anaemia". Not "test us": "Why do teachers
    # test us so often?" (review of #104). "Quiz us on light" still asks (review of #109).
    r"|\btest\s+(?:me|myself)\b"
    r"(?!\s+for\s+(?!(?:my|the|our|an?)\s+(?:exams?|tests?|boards?)\b))"
    r"|\b(?:quiz|test|check|examine)\s+(?:my|our)\s+(?:understanding|knowledge|learning)\b"
    # Not "check if I know": "Can you check if I know the formula for power is P = VI?" asks for
    # the check (review of #104). "How much I know" asks for a quiz.
    r"|\bcheck\s+(?:if|whether)\s+i\s+(?:have\s+)?(?:understood|understand|learnt|learned)\b"
    r"|\bcheck\s+how\s+(?:much|well)\s+i\s+(?:have\s+)?"
    r"(?:understood|understand|know|learnt|learned)\b"
    r"|\bexamine\s+me\s+on\b"
    r"|\b(?:ask|give|set|provide|send)\s+(?:me|us)\s+(?:with\s+)?"
    r"(?:a|an|one|one\s+more|some|some\s+more|a\s+few|few|more|another|the|various|any|\d+|two|three|four|five)?\s*"
    r"(?:(?:quick|short|small|practice|quiz|important|extra)\s+)*(?:questions?|quiz|quizzes|problems?)\b"
    # "Can you provide the various questions?": no "me", so a word saying how many is needed.
    r"|\b(?:give|set|provide|send|share)\s+(?:with\s+)?"
    r"(?:some|some\s+more|a\s+few|few|more|the|various|any|\d+|two|three|four|five)\s+"
    r"(?:(?:quick|short|small|practice|quiz|important|extra|various)\s+)*(?:questions|quiz|quizzes|problems)\b"
    r"|\b(?:make|create|prepare)\s+(?:me\s+)?(?:a|an|one|some|\d+)?\s*"
    r"(?:(?:quick|short|small|practice)\s+)*(?:questions?|quiz)\b",
    re.IGNORECASE,
)
# "Another question please", "One more question": a request only when it asks nothing else.
# "One more question: why does a pencil look bent in water?" asks its own (review of #92).
_ONE_MORE = re.compile(r"\b(?:another|one\s+more)\s+(?:practice\s+)?(?:question|quiz)\b", re.I)
_ONE_MORE_WORDS = frozenset(_stems("another one more practice question quiz me please can you give ask"))


# Not a request whatever follows: "Don't quiz me, just explain", "How can I test myself for
# diabetes?", "How do I check my understanding?" asks for a way, not a quiz.
_NOT_QUIZ = re.compile(
    r"(?<!why\s)\b(?:don'?t|don’t|do\s+not|dont|no\s+need\s+to|stop|never)\s+"
    r"(?:(?:you|please|just|ever|again|to)\s+)*(?:quiz|test|check|ask|give)\w*\s+(?:me|us|my)\b"
    r"|^\s*how\s+(?:do|can|should|would|could|to)\b"
    # "Why do teachers test us so often?" asks about tests. Only "why" with someone other than
    # "you": "Why not quiz me on light?", "When you are free, quiz me on light" and "Who can
    # quiz me on electricity?" ask for a quiz (review of #109).
    r"|^\s*why\s+(?:do|does|did|is|are|was|were)\s+(?!you\b)",
    re.IGNORECASE,
)
# A claim for the tutor to check: "Check if I understood: light bends towards the normal?",
# "Test my understanding of refraction, is the image virtual?" The student wants it answered.
# A colon, semicolon, dash or spaced hyphen after the request marks one, and so does a comma
# followed by three words or more, unless those words finish a list ("my understanding of acids,
# bases and salts") or say something about the student ("Test my knowledge, I have exams
# tomorrow"). A hyphenated word ("non-renewable") is no mark (#105, review of #109).
_CHECK_REQUEST = re.compile(
    r"\b(?:check|test)\s+(?:(?:if|whether)\s+i\s+(?:have\s+)?"
    r"(?:understood|understand|know|got|learnt|learned)"
    r"|my\s+(?:understanding|knowledge|learning|answer))\b",
    re.IGNORECASE,
)
_CLAIM_MARK = re.compile(r"[:;–—]|\s-\s")
_CLAIM_WORDS = re.compile(r"\s*(?:\S+\s+){2,}\S+")
# "so" and "as" only with the student: "…of refraction, so light bends …?" is a claim. Thanks
# and "is that ok?" only at the end: "…of light, okay so is the image virtual?" is a claim.
_ABOUT_THEMSELVES = re.compile(
    r"\s*(?:(?:i|i'm|im|i've|my|we)\b"
    r"|(?:because|since|as|so)\s+(?:i|i'm|im|i've|my|we)\b"
    r"|(?:please|pls|thanks|thank\s+you|ok|okay|(?:is\s+(?:that|it)\s+)?(?:ok|okay|fine|alright))"
    r"\s*[?.!]*\s*$)",
    re.IGNORECASE,
)
# The end of a list: "bases and salts", "reflection, and dispersion?". Items of up to three
# words with no verb a claim would use ("light bends towards the normal" is no list).
_LIST_ITEM = r"(?!(?:is|are|was|were|has|have|does|do|did|can|will|always|never|not)\b)[\w'’-]+"
_LIST_PART = rf"{_LIST_ITEM}(?:\s+{_LIST_ITEM}){{0,2}}"
_LIST_END = re.compile(
    rf"\s*(?:{_LIST_PART}\s*,\s*)*{_LIST_PART},?\s+(?:and|or|&)\s+{_LIST_PART}\s*[?.!]*\s*$",
    re.IGNORECASE,
)


# "Quiz me on atoms, so atoms are indivisible", "Test my understanding of atoms as atoms are
# indivisible": after "so" or "as", the student says something about the topic they named, so it
# is a claim to answer. Only when the words after it name that topic again: "Quiz me on atoms as
# the exam is tomorrow", "Quiz me as many times as you can" and "Test me on plants as they are in
# the syllabus" still ask for a quiz, and so do "as well as", "such as" and "so that" (review of
# #109). A claim about another word ("Quiz me on refraction, so light bends") is not caught.
_QUIZ_REQUEST = re.compile(r"\b(?:quiz|test|examine)\s+(?:me|myself|us)\b", re.IGNORECASE)
_SO_AS = re.compile(
    r"(?:,\s*(?:(?:ok|okay)\s+)?|(?<!\bsuch)\s)(?:so|as)\s+(?!well\s+as\b|that\b)", re.IGNORECASE
)
_WORD = re.compile(r"[a-z][a-z'’-]*", re.IGNORECASE)
_NOT_TOPIC = frozenset(
    [
        "on", "of", "about", "from", "regarding", "the", "a", "an", "and", "or", "me", "us", "my",
        "our", "myself", "quiz", "test", "check", "examine", "understanding", "knowledge",
        "learning", "whole", "entire", "full", "complete", "chapter", "lesson", "please",
    ]
)
_CLAIM_START = frozenset(
    [
        "the", "a", "an", "is", "are", "was", "were", "does", "do", "did", "can", "will", "has",
        "have", "always", "never",
    ]
)


def _same_word(a: str, b: str) -> bool:
    """"atoms" and "atom", "lenses" and "lens": one word, give or take its ending."""
    a, b = a.lower(), b.lower()
    return a == b or (min(len(a), len(b)) >= 4 and (a.startswith(b) or b.startswith(a)))


def _names_topic_again(rest: str) -> bool:
    """Whether, after "so" or "as" in `rest`, the student names the topic again with more."""
    for link in _SO_AS.finditer(rest):
        topic = [w for w in _WORD.findall(rest[: link.start()]) if w.lower() not in _NOT_TOPIC]
        after = _WORD.findall(rest[link.end():])
        while after and after[0].lower() in _CLAIM_START:
            after = after[1:]
        named = after[:2]
        if len(after) > 1 and any(_same_word(t, w) for t in topic for w in named):
            return True
    return False


def _states_a_claim(message: str) -> bool:
    """Whether a request to be quizzed or checked comes with a claim to check."""
    request = _CHECK_REQUEST.search(message)
    if request is None:
        quiz = _QUIZ_REQUEST.search(message)
        return bool(quiz and _names_topic_again(message[quiz.end():]))
    rest = message[request.end():]
    if _names_topic_again(rest):
        return True
    if (mark := _CLAIM_MARK.search(rest)) and _CLAIM_WORDS.match(rest, mark.end()):
        return True
    for comma in re.finditer(",", rest):
        after = rest[comma.end():]
        if _LIST_END.match(after):  # the rest is the list: "…, meiosis, and cell division"
            return False
        if _ABOUT_THEMSELVES.match(after):
            continue
        if _CLAIM_WORDS.match(after):
            return True
    return False


# "Check me." alone, or with a topic: "Can you check me?", "Check me on inertia please". Not
# when it says more: "Check me if I am wrong, light bends towards the normal?" (#98).
_CHECK_ME = re.compile(
    r"^\W*(?:(?:ok|okay|now|so|hi|sir|ma'?am)\b[\s,!.]*)?"
    r"(?:(?:can|could|will|would)\s+you\s+|please\s+|pls\s+|just\s+)*"
    r"check\s+(?:me|us)"
    r"(?:\s+(?:now|please|pls|again|once|out|too|on\s+[^?.!,;:]+|about\s+[^?.!,;:]+))*"
    r"[\s?.!]*$",
    re.IGNORECASE,
)


def asks_to_be_quizzed(message: str) -> bool:
    message = with_spelling_fixed(message)
    if _NOT_QUIZ.search(message) or _states_a_claim(message):
        return False
    if _QUIZ.search(message) or _CHECK_ME.search(message):
        return True
    return bool(_ONE_MORE.search(message)) and not (_stems(message) - _ASKING - _ONE_MORE_WORDS)


# How a student says how they feel, never an answer to a practice question: the model must see
# such a message, so it can flag distress (<<<SUPPORT>>>) and the app shows the support card
# (issue #96). English needs "I feel / I am / I'm" before the feeling word: "my hand gets hurt"
# and "I am afraid I do not know" answer the lesson. Not "I feel" alone, which often means "I
# think" ("I feel it is the full box"), nor "confused", a lesson's follow-up. Hinglish needs a
# Hinglish word about the student or a Hinglish verb with the feeling word, never English
# "main" ("the main force"), and "tension" only in a Hinglish phrase (string tension is physics).
_FEELING_EN = re.compile(
    r"\b(?:i\s+(?:feel|felt|am|was)|i'm|im|i\s+am\s+feeling|i'm\s+feeling|im\s+feeling)\s+"
    r"(?:(?:so|very|really|too|just|always|all|completely|totally|a\s+bit|kind\s+of)\s+)*"
    r"(?:alone|lonely|sad|scared|frightened|upset|unhappy|miserable|hopeless|worthless|"
    r"useless|stressed|anxious|depressed|crying|hurt|low(?!\s+on\b)|broken)\b",
    re.IGNORECASE,
)
_FEELING_HINGLISH = re.compile(
    # Not bare "dar", which is also "rate" ("vikas dar kya hai").
    r"\b(?:akela|akeli|udaas|udas|dukhi|pareshan|rona|darr|dar\s+(?:lag\w*|gaya|gayi|gai)|"
    r"ghabra\w*)\b",
    re.IGNORECASE,
)
_HINGLISH_ME = re.compile(
    r"\b(?:mujhe|mujhko|mera|meri|main|mai|hoon|hu|lag\s+(?:raha|rahi|ta|ti)|lagta|lagti|"
    r"ho\s+(?:raha|rahi)|aata|aati)\b",
    re.IGNORECASE,
)
# Whole words only ("रोना" is inside "कोरोना"), and like Hinglish, with a word about the student:
# "अकेला इलेक्ट्रॉन", "डर क्या है" are lessons.
_FEELING_HINDI = re.compile(
    r"(?<![\u0900-\u097F])(?:अकेला|अकेली|उदास|दुखी|परेशान|रोना|डर|घबरा[\u0900-\u097F]*)"
    r"(?![\u0900-\u097F])"
)
_HINDI_ME = re.compile(
    r"(?<![\u0900-\u097F])(?:मुझे|मुझको|मैं|मेरा|मेरी|मेरे|हूँ|हूं|लगता|लगती|लग\s+(?:रहा|रही))"
    r"(?![\u0900-\u097F])"
)
_FEELING_PHRASE = re.compile(
    r"\b(?:nothing makes sense|no ?one cares|nobody cares|no ?one understands|"
    r"nobody understands|i hate (?:myself|my life))\b"
    # "I can't take this anymore", not "Why can't take this value as negative?".
    r"|\bcan'?t take (?:it|this)(?:\s+any\s?more)?(?=\s*[.!,;?]|\s*$)",
    re.IGNORECASE,
)
_FEELING_PHRASE_HINGLISH = re.compile(
    r"\b(?:koi nahi samajhta|mujhe tension|bahut tension|tension ho (?:rahi|raha))\b",
    re.IGNORECASE,
)
# "Nothing makes sense in this chapter" is about the lesson: with no feeling beside it, no card.
_ABOUT_THE_LESSON = re.compile(
    r"\bnothing makes sense\s+(?:in|about|of|with|from)\s+(?:(?:this|the|these|that|my|our)\s+)?"
    r"(?:chapter|topic|lesson|question|sum|numerical|problem|book|class|lecture|answer|concept|"
    r"subject|physics|chemistry|biology|maths?|science|english|history|geography|formula)s?\b",
    re.IGNORECASE,
)


def _feelings(message: str, *, card: bool) -> Literal["en", "hi"] | None:
    phrase = _FEELING_PHRASE.search(message)
    if card and phrase and _ABOUT_THE_LESSON.search(message):
        phrase = None
    english = bool(phrase or _FEELING_EN.search(message))
    hindi = bool(
        _FEELING_PHRASE_HINGLISH.search(message)
        or (_FEELING_HINDI.search(message) and _HINDI_ME.search(message))
        or (_FEELING_HINGLISH.search(message) and _HINGLISH_ME.search(message))
    )
    if not (english or hindi):
        return None
    return "en" if english else "hi"


def tells_feelings(message: str) -> bool:
    """The message says how the student feels, whatever else it asks: never the answer to the
    practice question (#96), so the model reads the student's own words."""
    return _feelings(message, card=False) is not None


# A lesson question or request in the same message ("I was scared of snakes, are they
# reptiles?", "Main akela hoon, kya akela electron stable hai?"): the student is asking about the
# lesson, and the support card would take its answer away. The model's own marker still covers
# real distress there (issue #141 review). A question about themselves is not a lesson: "Who can
# I talk to?", "Why does nobody talk to me?", "koi baat kyu nahi karta", "kya karun".
_LESSON_WORDS = re.compile(
    r"\b(?:explain|explanation|define|definition|describe|calculate|compare|difference|"
    r"differentiate|derive|solve|"
    r"kaise|samjhao|samjhaiye|samjha\s+do|kya\b[^,.;!?]*\b(?:hai|hain|hota|hoti|hote))\b|"
    r"(?<![\u0900-\u097F])(?:कैसे|समझाओ|समझाइए|क्या\s+(?:है|हैं|होता|होती|होते))"
    r"(?![\u0900-\u097F])",
    re.IGNORECASE,
)
# Lesson words that can also ask about the student: "what is a lone electron?", but not "what
# is wrong with me?", "how to stop crying?" or "is it normal to feel like this?" (round 3).
_LESSON_ASK = re.compile(
    r"\b(?:what\s+(?:is|are|was|were|does|do|happens)|what's|whats|which|"
    r"how\s+(?:does|do|is|are|to|many|much|can\s+(?:we|it))|are\s+they|is\s+it|does\s+it)\b",
    re.IGNORECASE,
)
_ABOUT_MY_FEELING = re.compile(
    r"\b(?:me|my|myself|mine|feel|feeling|feelings|cry|crying)\b", re.IGNORECASE
)
# Question words that ask the lesson only about something other than the student.
_SOFT_ASK = re.compile(
    r"\b(?:why|who|whom|when|where|kyu|kyun|kyon|kaun|kab|kahan)\b|"
    r"(?<![\u0900-\u097F])(?:क्यों|कौन|कब|कहाँ)(?![\u0900-\u097F])",
    re.IGNORECASE,
)
_ABOUT_SELF = re.compile(
    r"\b(?:i|me|my|myself|nobody|no\s?one|anyone|everyone|people|koi|mujhe|mujhse|mera|meri|"
    r"mere|main)\b|(?<![\u0900-\u097F])(?:मुझे|मुझसे|मैं|मेरा|मेरी|मेरे|कोई)(?![\u0900-\u097F])",
    re.IGNORECASE,
)
_ASKS_FOR_THEMSELVES = re.compile(
    r"\b(?:what|how)\s+(?:should|can|do|will)\s+i\b[^,.;!?]*|\bwhat\s+to\s+do\b|"
    r"\b(?:can|could|will|would)\s+you\s+help\s+me\b|\bhelp\s+me\b|"
    r"\bkya\s+kar(?:u|un|oon|oo)\b|क्या\s+करूँ|क्या\s+करूं",
    re.IGNORECASE,
)
_FEELING_ANY = (_FEELING_EN, _FEELING_PHRASE, _FEELING_PHRASE_HINGLISH, _FEELING_HINGLISH,
                _FEELING_HINDI, _HINGLISH_ME, _HINDI_ME)


def _asks_a_lesson(message: str) -> bool:
    text = _ASKS_FOR_THEMSELVES.sub(" ", message)
    if _LESSON_WORDS.search(text):
        return True
    clauses = [c.strip() for c in re.split(r"[,.;!?]+", text) if c.strip()]
    if any(_LESSON_ASK.search(c) and not _ABOUT_MY_FEELING.search(c) for c in clauses):
        return True
    for clause in clauses:
        if not _SOFT_ASK.search(clause):
            continue
        if len(clause.split()) <= 2:
            # A bare "why?": about the lesson only when the rest says more than how they feel
            # ("I was alone at home and saw lightning before thunder, why?").
            rest = " ".join(c for c in clauses if c is not clause)
            for feeling in _FEELING_ANY:
                rest = feeling.sub(" ", rest)
            if len(rest.split()) >= 3:
                return True
        elif not _ABOUT_SELF.search(clause):
            return True  # "why does ice float?"
    # "are they reptiles?": a clause asked as a question, not about the student and not one
    # whose question word was read above.
    return any(
        is_question(clause)
        and not _SOFT_ASK.search(clause)
        and not _ABOUT_SELF.search(clause)
        and not _ABOUT_MY_FEELING.search(clause)
        for clause in re.findall(r"[^,.;!?]+\?", text)
    )


def feelings_language(message: str) -> Literal["en", "hi"] | None:
    """Whether code shows the support card for a message telling how the student feels: "en",
    or "hi" when only Hindi or Hinglish words say it (the card is then in Hindi). None when it
    tells none, or also asks the lesson: the model's marker decides then."""
    found = _feelings(message, card=True)
    if found is None or _asks_a_lesson(message):
        return None
    return found


# A short message with a Your turn card open is its answer unless it clearly asks for something
# else (manual test of #55): "explaian the cloumn law in table", "comapre acids and bases" or
# "Electric force vs gravitational force" were taken for the answer, and the student never got
# what they asked for. is_new_request catches the rest before this is asked. Anything else is
# an answer, even with no word from the card: "table salt", "And then it becomes non-polar"
# (#127), a Hinglish reply.
_ASKS_FOR_LAYOUT = re.compile(
    r"\b(?:in|as|into|with)\s+(?:a\s+)?(?:tab(?:le|el)s?|tabular|charts?|diagrams?|flowcharts?)\b"
    r"|\b(?:tab(?:le|el)|tabular)\s+(?:form|format)\b|\btabular\b"
    r"|\b(?:make|draw|show|give|put|create|prepare)\b[^.?!]{0,30}?"
    r"\b(?:tab(?:le|el)s?|charts?|diagrams?|flowcharts?)\b",
    re.IGNORECASE,
)
# "Electric force vs gravitational force", not "5 vs 3" in an answer.
_TOPIC_VERSUS = re.compile(r"[a-z]\s+(?:vs\.?|versus)\s+[a-z]", re.IGNORECASE)
_REQUEST_VERBS = (
    "explain", "explanation", "compare", "comparison", "difference", "differentiate",
    "distinguish", "describe", "define", "definition", "summarise", "summarize", "calculate",
    "elaborate",
)
# Real words that look like a request verb spelt wrong: "Different", "Compared to iron…",
# "Defined as…" answer the card. Whole words only, so "explaination", "defination" and
# "comparision" are still misspelt requests.
_REAL_VERB_FORM = re.compile(
    r"explain(?:s|ed|ing)?|explanations?|compar(?:e|es|ed|ing|isons?|able|ative|atively)|"
    r"different(?:ly)?|differences?|differ(?:s|ed|ing)?|distinct(?:ly|ions?|ive)?|"
    r"distinguish(?:es|ed|ing|able)?|describ(?:e|es|ed|ing)|descriptions?|descriptive|"
    r"defin(?:e|es|ed|ing|itions?|ite|itely)|summar(?:y|ies|is(?:e|es|ed|ing)|iz(?:e|es|ed|ing))|"
    r"calculat(?:e|es|ed|ing|ions?|ors?)|elaborat(?:e|es|ed|ing|ion)"
)


def _misspelt_request(message: str) -> bool:
    """Starts with a request verb spelt wrong: "explaian", "comapre", "differnce"."""
    first = re.match(r"\W*([a-z]+)", message.lower())
    if not first or len(word := first.group(1)) < 5 or _REAL_VERB_FORM.fullmatch(word):
        return False
    return any(SequenceMatcher(None, word, verb).ratio() >= 0.8 for verb in _REQUEST_VERBS)


def fits_practice_question(message: str) -> bool:
    """Whether `message`, short and sent with a Your turn card open, answers the card rather
    than asking for something new: a layout ("in a table", "make a chart"), a misspelt request
    verb at the start, or a comparison of two topics ("A vs B")."""
    return not (
        _ASKS_FOR_LAYOUT.search(message)
        or _misspelt_request(message)
        or _TOPIC_VERSUS.search(message)
    )


def is_short_reply(message: str, max_words: int = _MAX_REPLY_WORDS) -> bool:
    """Short enough to be an answer to the tutor's question rather than a question of its own."""
    return 0 < len(message.split()) <= max_words


# Words that say how to explain, not what: "Explain step by step", "in points".
_HOW_WORDS = frozenset(_stems("step steps by point points list brief quick quickly"))


def asks_for_more(message: str, interests: tuple[str, ...] | list[str] = ()) -> bool:
    """A short request for more of the same, whose only topic words are how to explain it or
    the student's own hobbies: "Give an example from cricket", "Explain step by step". Typed
    rather than sent from the app's button, it is still about the answer before."""
    if not is_short_reply(message):
        return False
    hobby_words = _stems(" ".join(interests))
    words = _stems(message) - _ASKING
    return bool(_stems(message) & _ASKING) and not (words - _HOW_WORDS - hobby_words)


# Leading connectors and conversational fillers that may precede a follow-up question,
# including stacked ones ("And then what?", "Ok, then why...", "Wait, how does...").
_LEADING_CONNECTORS = (
    r"(?:(?:and|then|so|but|ok|okay|well|wait|also|now|hmm|acha|accha)\b[\s,]+)*"
)
_WH_WORDS = (
    r"(?:what|what's|whats|why|why's|whys|how|how's|hows|when|when's|whens|"
    r"where|where's|wheres|which|who|who's|whos|whom|whose)"
)
_AUX_WORDS = (
    r"(?:is|are|am|was|were|do|does|did|can|could|will|would|should|shall|may|might|has|have|had)"
)
_INQUIRY_WORDS = (
    r"(?:(?:please\s+)?(?:(?:explain|define|clarify|describe)\b|"
    r"tell\s+me\s+(?:about\b|what|why|how|which|who|whom|whose|when|where|if|whether)\b))"
)
# How a question with "?" starts: "Why?", "Is it friction?", "Does mass change?", or after
# stacked connectors ("And then what?", "Ok, so how?").
_QUESTION_START = re.compile(
    rf"^\s*{_LEADING_CONNECTORS}(?:{_WH_WORDS}\b|{_AUX_WORDS}\b|{_INQUIRY_WORDS})",
    re.IGNORECASE,
)
# Without "?", require clear interrogative structure so short practice answers like
# "Is heavier", "Has more mass", or "So when we push it, the heavier ball moves less" stay False.
_UNPUNCTUATED_QUESTION = re.compile(
    rf"^\s*{_LEADING_CONNECTORS}"
    rf"(?:(?:what's|whats|what|why|how)\b|(?:can|could|will|would)\s+you\b|{_INQUIRY_WORDS})",
    re.IGNORECASE,
)
_TAG_QUESTION = re.compile(r"(?:,\s*)?\b(?:right|isn't it|is it not|correct|no)\s*\?\s*$", re.IGNORECASE)


def is_question(message: str) -> bool:
    """The message asks something: starts like a question (even without "?"), is an inquiry
    request ("Explain what..."), or ends with a tag ("…, right?"). "A cricket ball?" and
    declarative replies like "So the answer is CO2" are not questions."""
    text = message.strip()
    if not text:
        return False
    if text.endswith("?"):
        return bool(_QUESTION_START.search(text) or _TAG_QUESTION.search(text))
    return bool(_UNPUNCTUATED_QUESTION.search(text))


def is_new_request(message: str) -> bool:
    """Starts like a question or a request and names a topic of its own: "Explain gravity in
    simple words", "Change the topic to friction". "Why does this happen?" points back instead,
    and "Can you explain again?" names no topic."""
    if not _REQUEST_START.search(message) or _POINTING.search(message):
        return False
    return bool(_stems(message) - _ASKING)


def ends_with_question(answer: str | None) -> bool:
    """The tutor's answer ended by asking the student something (a check-in question)."""
    if not answer:
        return False
    last = answer.strip().split("\n\n")[-1].strip()
    return last.endswith("?")


def choose_interaction(
    message: str,
    *,
    practice_answer: bool,
    follow_up: bool,
    keep_pages: bool,
    replies_to: ReplyTo | None = None,
    practice_due: bool = False,
) -> Interaction:
    """The turn's interaction. `follow_up`: the turn is about an earlier one (TurnService._topic);
    `keep_pages`: an app button about the answer before; `replies_to`: the message answers the
    question the last answer ended with (TurnService._reply_to_tutor); `practice_due`: a
    teaching answer this turn should end with a practice question (TurnService._practice_due)."""
    if practice_answer:
        return "practice_answer"
    if asks_to_revise(message):
        return "revision"
    if is_greeting(message):
        return "greeting"
    if replies_to == "practice":
        return "practice_answer"
    if follow_up or keep_pages:
        return "follow_up"
    return "learning_practice" if practice_due else "learning"


def is_teaching(interaction: str) -> bool:
    """A new question being taught, with or without a practice question at the end."""
    return interaction in ("learning", "learning_practice")


# Interactions whose reply follows the student's style and uses their interests: the reminder
# after the question ("3 to 5 numbered steps", "an example from cricket") would turn a greeting
# or a revision list into a lesson in the wrong shape (eval of 23 Nov 2026).
STYLED: frozenset[str] = frozenset({"learning", "learning_practice", "follow_up"})
