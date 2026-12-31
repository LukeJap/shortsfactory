"""Writes the words a finished video is posted with: a title, a description and
a comment to pin.

The local AI is good at ideas and bad at facts, so it only ever suggests. It
writes several titles, code throws out any that mention something nobody in the
clip said, and a line really spoken in the clip is always ready as a backup.
Everything ends up in one plain text file beside the video (post_file.py).
"""

from __future__ import annotations

import json
import random
import re
import threading
from dataclasses import dataclass, field
from urllib.error import URLError
from urllib.request import Request, urlopen

from analyze import GENERIC_HOOK_PHRASES, _STOPWORDS, _stem_word
from caption_term_guard import find_guarded_term, record_guarded_term_incident
from ollama_config import OLLAMA_HOST, OLLAMA_MODEL, OLLAMA_TITLE_MODEL
from ollama_server import ensure_running

TITLE_MAX_CHARS = 100  # YouTube's own limit
TITLE_WORDS = (3, 13)
DESCRIPTION_MAX_CHARS = 300
COMMENT_MAX_CHARS = 140
CLIP_MAX_CHARS = 3200
TITLES_ASKED = 8
QUOTE_WORDS = (3, 11)
TIMEOUT_SECONDS = 45  # a game on the graphics card can make it far slower than this

# Worn-out wording that could sit on any video.
STALE_WORDS = frozenset(
    """adventure antics awaits baffling bizarre caper catastrophe chaos chaotic
    conundrum debacle ensues epic escapade exposed fiasco foiled frenzy gone
    haywire hijinks hilarious insane insanity journey mayhem mishap mission
    mystery ruckus saga shenanigans showdown shocking snafu surprising twist
    unexpected unfolds unleashed unravel unravels wacky wild""".split()
)
WEAK_STARTS = frozenset("uh um er except and but so or because well then".split())
STALE_PHRASES = GENERIC_HOOK_PHRASES + (
    "watch as", "watch how", "you think", "about to", "goes wrong", "must see", "must watch",
    "out of hand", "as planned", "as expected", "the scene", "this scene", "the clip", "this clip",
    "the episode", "stay tuned", "like and subscribe", "smash that",
)
# Nobody can promise these, and the AI likes to add them on its own.
LEGAL_CLAIMS = (
    "fair use", "copyright", "i don't own", "i do not own", "all rights", "no infringement",
    "credit to", "belongs to",
)
# Everyday words a title may use even though nobody says them in the clip.
# Anything else, such as a trampoline that isn't there, is treated as made up.
PLAIN_WORDS = frozenset(
    _stem_word(word)
    for word in """
    accident accidentally accuse accuses accused actually admit admits agree agrees almost always another answer anyone argue
    argues argument arrive arrives ask asks away back bad badly beat beats begin believe believes
    best better big blame blames boss break breaks bring brings buddy build builds call calls
    calm can't care carry catch catches caught change changes check choose claim claims clean
    close come comes complain complains confess confesses confuse confused continue continues convince convinces cost costs count
    crash crashes cry cries decide decides deny denies different discover discovers doesn't don't
    drop drops easy eat eats end ends enough escape escapes even ever every everybody everyone
    everything explain explains face fail fails fall falls fast favorite fight fights figure find
    finds finally first fix fixes follow follows fool fools forget forgets found friend friends
    front fun funny get gets getting give gives giving go goes going good grab grabs guess guy
    happen happens hard hate hates hear hears help helps hidden hide hides hit hits hold holds hour
    hungry idea instead job joke keep keeps keeping kick kicks know knows last late laugh laughs learn learns
    leave leaves left lie lies listen little long look looking looks lose loses lost love loves
    mad make makes making man mean means meet meets mess miss missing mistake moment money morning need needs never new
    next nice night nobody nothing notice notices offer offers old one open opens order orders own
    pay pays people person pick picks place plan play plays point prove proves pull pulls push
    pushes put puts question quit quits read reads ready real realize realizes really refuse
    refuses remember remembers reply responsible reveal reveals rescue ride rides right run runs sad said save saves say says scare scared
    scream screams search searches secret see sees sell sells send sends serious show shows sign
    silly single sit sleep sleeps small someone something soon speak stand start starts stay steal
    steals still stole stolen stop stops story strange stuck suspect suspects swear take takes
    talk talks taste tell tells terrible thing think thinks three throw throws time tiny today
    ingredient memory middle noise row surprise air voice paid empty loud order
    together tomorrow tonight totally trick tricks trouble true trust trusts truth try tries
    trying turn turns two understand until upset use uses wait waits wake walk walks want wants
    warn warns watch way week whole win wins without word words work works worry worst wrong year
    years yell yells
    action apologize apologizes behind broken compliment compliments enter enters given great important inside
    leap leaps many mix mixes near nearby onto past promise promises reach reaches runaway rush rushes
    share shares shout shouts smash smashes sneak sneaks suggest suggests taken teach teaches took toward
    """.split()
)
OPENERS = re.compile(r"(?i)^(?:(?:oh|wait|okay|ok|well|hey|uh|um|yeah|look|and|so|but)\b[,.]? )+(?=\S+ \S+ \S)")
PLAIN_STARTS = re.compile(
    r"(?i)(?:give|take|go|come|look|let's|get|good|please|thank|thanks|hi|hello|there you|here|next)\b"
)
TALKING = re.compile(
    r"(?i)\b(?:says?|asks?|tells?|talks?|speaks?|explains?|reports?|notes?|notices?|sees|looks?|watches|"
    r"hears|thanks|suggests?|wonders?|reveals?|claims?|warns?|reminds?|realizes?|thinks?|worries)\b"
)
AI_PICK = 3.0  # what the AI's own favourite is worth next to title_score
LINES_OFFERED = 8
NOBODY = re.compile(
    r"(?i)(?:an?|the|one|some)? ?(?:person|people|man|woman|lady|character|someone|somebody|they|"
    r"friend|friends|he|she|it)\b"
)
_WORD = re.compile(r"[a-z0-9'’]+")
_SEEN = re.compile(r"\[([^\]]*)\]")
_SPEECH_TAG = re.compile(r"<[^>]*>")


@dataclass
class PostWords:
    title: str = ""
    description: str = ""
    comment: str = ""
    other_titles: list[str] = field(default_factory=list)


@dataclass
class ClipFacts:
    """What is known about one finished video before any words are written."""

    lines: list[str]  # what is said, in order
    show: str = ""
    episode: str = ""
    names: frozenset[str] = frozenset()  # people named anywhere in the episode
    told: bool = False  # True for a Recap, where a narrator says who did what
    unsure: frozenset[str] = frozenset()  # "a solomose": a doubtful word after the one before
    # The same clip in the episode's transcript: "Patrick: [jumps] I'm flying!"
    scene: tuple[str, ...] = ()

    @property
    def said(self) -> str:
        return " ".join(self.scene or self.lines)

    @property
    def knows_who(self) -> bool:
        """Something says who did what, so the AI doesn't have to guess."""
        return self.told or bool(self.scene)

    @property
    def spoken(self) -> str:
        """Only what is said out loud. A transcript has no misheard words."""
        if not self.scene:
            return self.said
        return " ".join(_SEEN.sub(" ", re.sub(r"^[^:\[]{1,40}: ", "", line)) for line in self.scene)


# ------------------------------------------------------------- checks


def tidy(text: object) -> str:
    text = " ".join(_SPEECH_TAG.sub(" ", str(text or "")).split())
    for fancy, plain in (("“", '"'), ("”", '"'), ("’", "'"), ("<", ""), (">", "")):
        text = text.replace(fancy, plain)
    return text.strip()


def content_words(text: str) -> list[str]:
    words = _WORD.findall(tidy(text).lower())
    return [_stem_word(word) for word in words if word.replace("'", "") not in _STOPWORDS]


def people_named(text: str) -> frozenset[str]:
    """Names, spotted by a capital letter in the middle of a sentence. Kept in
    the short form the checks compare."""
    found: dict[str, int] = {}
    for name in re.findall(r"(?<=[a-z,] )([A-Z][A-Za-z]{2,})", text):
        found[_stem_word(name.lower())] = found.get(_stem_word(name.lower()), 0) + 1
    return frozenset(name for name, times in found.items() if times >= 2)


def speakers(scene: list[str]) -> frozenset[str]:
    """Who speaks in a transcript, in the same short form as people_named."""
    said_by = [line.partition(": ")[0] for line in scene if re.match(r"[^\[]{1,40}: ", line)]
    return frozenset(
        _stem_word(name.lower()) for who in said_by for name in re.findall(r"[A-Z][A-Za-z]{2,}", who)
    )


def made_up_words(text: str, facts: ClipFacts) -> list[str]:
    """Words in ``text`` that come from neither the clip nor plain English."""
    known = set(content_words(f"{facts.said} {facts.show}")) | facts.names | PLAIN_WORDS
    unknown = []
    for word in _WORD.findall(tidy(text).lower()):
        # "angrily", "confused": how something is done, not a thing that isn't there.
        if word.endswith(("ly", "ed", "ing", "ful", "ous")):
            continue
        unknown += [stem for stem in content_words(word) if len(stem) > 2 and stem not in known]
    return unknown


def problem_with(text: str, facts: ClipFacts, *, longest: int) -> str:
    """Why ``text`` can't be used, or an empty string when it can."""
    lowered = text.lower().replace("’", "'")
    if not text:
        return "empty"
    if len(text) > longest:
        return "too long"
    if find_guarded_term(text):
        record_guarded_term_incident(
            clip_label="post words", field="post", location="", text=text,
            matched_term=find_guarded_term(text) or "",
        )
        return "blocked word"
    if any(claim in lowered for claim in LEGAL_CLAIMS):
        return "legal claim"
    if any(phrase in lowered for phrase in STALE_PHRASES) or STALE_WORDS & set(
        _WORD.findall(lowered)
    ):
        return "could fit any video"
    if made := made_up_words(text, facts):
        return "not in the clip: " + ", ".join(made)
    return ""


def title_problem(title: str, facts: ClipFacts) -> str:
    count = len(title.split())
    if not TITLE_WORDS[0] <= count <= TITLE_WORDS[1]:
        return f"{count} words"
    if ":" in title:
        return "has a colon"
    if NOBODY.match(title):
        return "doesn't say who"
    clip = set(content_words(facts.said)) - facts.names
    if not clip & set(content_words(title)):
        return "nothing from the clip in it"
    return problem_with(title, facts, longest=TITLE_MAX_CHARS)


def title_score(title: str, facts: ClipFacts) -> float:
    """Names someone and says something particular: that's what people stop for."""
    words = content_words(title)
    clip = set(content_words(facts.said))
    names = facts.names
    score = 2.0 * min(3, len(set(words) & (clip - names)))
    if names & set(words):
        score += 3
    if title.lower().startswith(("the ", "a ", "there ")):
        score -= 2
    if re.search(r"\b(?:is|are|was|were|gets) \w+ed\b", title.lower()):
        score -= 1  # "is accused": someone doing something reads better
    if facts.scene:
        seen = set(content_words(" ".join(_SEEN.findall(" ".join(facts.scene))))) - names
        score += 2.0 * min(3, len(seen & set(words)))
        if TALKING.search(title):
            score -= 4  # what someone does stops people more than what they say
    return score - max(0, len(title.split()) - 10)


def spoken_lines(facts: ClipFacts) -> list[str]:
    """Whole sentences really said in the clip, short enough to be a title."""
    found = []
    for sentence in re.findall(r"[^.!?]+[.!?]+", facts.spoken):
        sentence = OPENERS.sub("", tidy(sentence))
        sentence = sentence[:1].upper() + sentence[1:]
        words = sentence.split()
        if not QUOTE_WORDS[0] <= len(words) <= QUOTE_WORDS[1] or "..." in sentence:
            continue
        if words[0].lower().strip(",") in WEAK_STARTS or words[-1].lower() == "mr.":
            continue
        if len(set(content_words(sentence))) >= 2 and not find_guarded_term(sentence):
            found.append(sentence.rstrip(".").strip('"'))
    found = list(dict.fromkeys(found))
    return sorted(found, key=lambda line: (misheard(line, facts), -line_score(line)))


def misheard(line: str, facts: ClipFacts) -> bool:
    """Has a word the listening step wasn't sure of, such as "I took a solomose"."""
    words = [bare(word) for word in line.split()]
    return any(f"{before} {word}" in facts.unsure for before, word in zip(words, words[1:]))


def bare(word: str) -> str:
    return re.sub(r"[^a-z0-9']", "", word.lower())


def line_score(line: str) -> int:
    """Which lines read well on their own: someone owning up to something odd
    beats an order or a greeting."""
    lowered = line.lower()
    return (
        3 * bool(re.search(r"\b(?:i|i'm|i've|i'll|my)\b", lowered))
        + 2 * bool(re.search(r"n't\b|\bnever\b|\bno\b|\bnot\b|\bnothing\b", lowered))
        + bool(re.search(r"\d|[!?]$", lowered))
        + (4 <= len(line.split()) <= 9)
        - 3 * bool(PLAIN_STARTS.match(line))
    )


def funniest_lines(facts: ClipFacts, *, host: str, model: str, seed: int = 7) -> list[str]:
    """The clip's lines, best title first. A small AI's own titles often say the
    wrong person did it. A line from the clip can't, though it can be misheard."""
    best = spoken_lines(facts) if not facts.told else []
    if facts.scene:
        return best  # the titles come first, so there is nothing to choose
    if len(best) < 2:
        return best
    lines = best[:LINES_OFFERED]
    random.Random(seed).shuffle(lines)  # it leans towards whatever is listed first
    numbered = "\n".join(f"{number}. {line}" for number, line in enumerate(lines, 1))
    prompt = f"""These lines are all said in one funny clip from {_where_from(facts)}.

{numbered}

One line will be the title of the video. Pick the three that are funniest or strangest to read on their own, best first. Skip plain ones like greetings and orders."""
    choice = {"type": "integer", "minimum": 1, "maximum": len(lines)}
    answer = ask(
        prompt,
        {"best": {"type": "array", "items": choice, "minItems": 3, "maxItems": 3}},
        longest=40, host=host, model=model, seed=seed, freedom=0.6 if seed != 7 else 0.0,
    )
    picked = [
        lines[number - 1] for number in answer.get("best") or []
        if isinstance(number, int) and 1 <= number <= len(lines)
    ]
    # Its taste is shaky, so its favourites only move up a little.
    favour = {line: 2 if place == 0 else 1 for place, line in reversed(list(enumerate(picked)))}
    return sorted(
        best,
        key=lambda line: (misheard(line, facts), -(line_score(line) + favour.get(line, 0))),
    )


def as_title(line: str, facts: ClipFacts) -> str:
    named = f'"{line}" | {facts.show}'
    return named if facts.show and len(named) <= TITLE_MAX_CHARS else f'"{line}"'


# ------------------------------------------------------------ the AI


closing = threading.Event()  # set when the app closes, so nothing starts the AI again


def title_model(host: str = OLLAMA_HOST) -> str:
    """The AI for titles, or the one that finds clips when that isn't installed."""
    with urlopen(f"{host.rstrip('/')}/api/tags", timeout=5) as reply:
        installed = {each.get("name") for each in json.loads(reply.read()).get("models") or []}
    return OLLAMA_TITLE_MODEL if OLLAMA_TITLE_MODEL in installed else OLLAMA_MODEL


def ask(prompt: str, properties: dict, *, longest: int, host: str, model: str,
        seed: int = 7, freedom: float = 0.5) -> dict:
    if closing.is_set():
        raise OSError("the app is closing")
    if not ensure_running(host, say=lambda _text: None):
        raise OSError("Ollama isn't running")
    body = {
        "model": model or title_model(host),
        "prompt": prompt,
        "stream": False,
        "think": False,  # some would use up the whole answer on thinking first
        "keep_alive": "10m",
        "format": {
            "type": "object", "additionalProperties": False,
            "required": list(properties), "properties": properties,
        },
        "options": {"temperature": freedom, "seed": seed, "num_ctx": 4096, "num_predict": longest},
    }
    request = Request(
        f"{host.rstrip('/')}/api/generate", json.dumps(body).encode(),
        {"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=TIMEOUT_SECONDS) as reply:
        answer = json.loads(json.loads(reply.read())["response"])
    return answer if isinstance(answer, dict) else {}


def _where_from(facts: ClipFacts) -> str:
    if facts.show and facts.episode:
        return f'{facts.show}, the episode "{facts.episode}"'
    return facts.show or (f'"{facts.episode}"' if facts.episode else "a TV show")


def words_prompt(facts: ClipFacts) -> str:
    lines, used = [], 0
    for line in facts.scene or facts.lines:
        used += len(line)
        if used > CLIP_MAX_CHARS:
            break
        lines.append(line)
    if facts.told:
        intro = f"This is a short video that retells a story from {_where_from(facts)}."
    elif facts.scene:
        intro = (
            f"This is a short clip from {_where_from(facts)}. The name before each line "
            "is who says it. Words in [brackets] are what is seen."
        )
    else:
        intro = (
            f"This is what is said in a short clip from {_where_from(facts)}. "
            "Each line may be a different person. Nobody's name is marked."
        )
    clip = "\n".join(f"- {line}" for line in lines)
    return f"""{intro}

THE CLIP:
{clip}

Write the words to post it with on YouTube.
- titles: {TITLES_ASKED} different titles, 4 to 10 words each. Each is about a different funny or strange moment in the clip. Say it plainly, as a complete sentence about someone doing something, with the clip's own names and things in it. Like these from other shows: "Homer refuses to throw away a sandwich", "Dwight starts a fire to test everyone", "Kevin spills the chili he spent all night making".
- best: the number (1 to {TITLES_ASKED}) of the title that would most make a stranger stop scrolling. A strange thing someone does beats something they say.
- descriptions: two different ways to set up what is going on, one or two plain sentences each, without the ending.
- comments: three short questions fans would argue about, about what someone in this clip did or said.

Use short everyday words. Only use people, places and things that are in the clip. Never write "someone" or "a person"."""


_TEXT = {"type": "string"}
_NUMBER = {"type": "integer", "minimum": 1, "maximum": TITLES_ASKED}


def _list_of(count: int) -> dict:
    return {"type": "array", "items": _TEXT, "minItems": count, "maxItems": count}


def write(facts: ClipFacts, *, host: str = OLLAMA_HOST, model: str = "",
          say=lambda _text: None, fresh: bool = False) -> PostWords:
    """Always returns usable words, with or without the AI. ``fresh`` asks for
    different ones than last time."""
    seed = random.randrange(8, 10**6) if fresh else 7
    lines, answer = spoken_lines(facts), {}
    try:
        lines = funniest_lines(facts, host=host, model=model, seed=seed)
        answer = ask(
            words_prompt(facts),
            {"titles": _list_of(TITLES_ASKED), "best": _NUMBER, "descriptions": _list_of(2),
             "comments": _list_of(3)},
            longest=520, host=host, model=model, seed=seed,
        )
    except (URLError, OSError, ValueError, KeyError) as exc:
        say(f"The AI couldn't finish the title and description ({exc}). Used the clip's own words.")
    return choose(answer, lines, facts, say)


def names_someone(text: str, facts: ClipFacts) -> str:
    """In a Short the AI can't tell who did what, so what is used without being
    picked by hand doesn't say. A Recap's narrator or a transcript does tell it."""
    if facts.knows_who:
        return ""
    named = any(_stem_word(bare(word).removesuffix("'s")) in facts.names for word in text.split())
    return "names someone, which is often the wrong person" if named else ""


def without_ai(facts: ClipFacts) -> PostWords:
    return choose({}, spoken_lines(facts), facts)


def choose(answer: dict, lines: list[str], facts: ClipFacts,
           say=lambda _text: None) -> PostWords:
    """Keeps what is true and particular; fills any gap from the clip itself."""
    ideas: list[str] = []
    favourite = ""
    for number, title in enumerate(answer.get("titles") or [], 1):
        title = tidy(title).strip('"').rstrip(".!")
        if number == answer.get("best"):
            favourite = title
        problem = title_problem(title, facts)
        if problem:
            say("  title left out (blocked word)" if problem == "blocked word"
                else f"  title left out ({problem}): {title!r}")
        elif title.lower() not in (kept.lower() for kept in ideas):
            ideas.append(title)
    ideas.sort(key=lambda title: -title_score(title, facts) - AI_PICK * (title == favourite))
    # A Recap's narrator or a transcript says who did what, so those titles can
    # be trusted. In a Short without one the AI only guesses who is talking, so a real line comes first.
    quotes = [as_title(line, facts) for line in lines[:3]]
    titles = [*ideas, *quotes] if facts.knows_who else [*quotes, *ideas]

    # Not the line that is already the title.
    about = f'"{lines[min(1, len(lines) - 1)]}"' if lines else ""
    for sentence in answer.get("descriptions") or []:
        sentence = tidy(sentence)
        problem = problem_with(sentence, facts, longest=DESCRIPTION_MAX_CHARS)
        problem = problem or names_someone(sentence, facts)
        if not problem:
            about = sentence
            break
        say(f"  description left out ({problem})")

    comment = ""
    for question in answer.get("comments") or []:
        question = tidy(question)
        problem = problem_with(question, facts, longest=COMMENT_MAX_CHARS)
        problem = problem or names_someone(question, facts)
        if not problem and question.endswith("?"):
            comment = question
            break
        say(f"  comment left out ({problem or 'not a question'})")
    if not comment and lines:
        comment = f'Best line in this one: "{lines[0]}" What\'s yours?'

    title = titles[0] if titles else _where_from(facts)[:TITLE_MAX_CHARS]
    return PostWords(title, full_description(about, facts), comment, titles[1:7])


def guess_show(source: str, names: frozenset[str], heard: str, *, host: str = OLLAMA_HOST,
               model: str = "") -> str:
    """The show's name, or nothing when the AI isn't sure."""
    prompt = f"""Which TV show, film or podcast is this from?

File name: {source}
Names heard in it: {", ".join(sorted(names)[:20]) or "none"}
Some of what is said: {heard[:1200]}

Answer with its official name. If you are not certain, answer "unknown"."""
    try:
        answer = ask(
            prompt, {"show": _TEXT}, longest=40, host=host, model=model, freedom=0.0
        )
    except (URLError, OSError, ValueError, KeyError):
        return ""
    show = tidy(answer.get("show"))
    unsure = len(show) > 60 or re.search(r"(?i)unknown|not sure|n/a|\bnone\b", show)
    return "" if unsure or find_guarded_term(show) else show


# ------------------------------------------------------- description


def hashtags(facts: ClipFacts, about: str) -> list[str]:
    """YouTube shows the first three above the title."""
    tags = ["shorts"]
    tags.append(show_tag(facts.show)[1:])
    for name in re.findall(r"[A-Z][A-Za-z]{2,}", about):
        if _stem_word(name.lower()) in facts.names and name.lower() not in tags:
            tags.append(name.lower())
    return [f"#{tag}" for tag in tags if tag][:4]


def show_tag(show: str, _episode: str = "") -> str:
    tag = re.sub(r"[^a-z0-9]", "", show.lower())
    return f"#{tag}" if tag else ""


def source_line(show: str, episode: str) -> str:
    parts = [part for part in (show.strip(), f'"{episode}"' if episode else "") if part]
    return f"From {', '.join(parts)}." if parts else ""


def full_description(about: str, facts: ClipFacts) -> str:
    source = source_line(facts.show, facts.episode)
    return "\n\n".join(part for part in (about, source, " ".join(hashtags(facts, about))) if part)
