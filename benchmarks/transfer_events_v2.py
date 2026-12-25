"""An independent, small transfer set for English conversation memory.

Generation and grading only. Never import this file in a reader or a retriever.
Run directly to materialize the sealed fixture, or use --verify to check it.
The fixture is fictional. No network access, random data, model, or original
benchmark files are used. All dates in a history refer to the same local clock.
For an abstention item, targets point to context for the gap, not positive
evidence. Exclude those items from evidence recall, as in LongMemEval.
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import unicodedata
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from random import Random
from typing import NamedTuple


ROOT = Path(__file__).resolve().parents[1] / "_build" / "longmem_rsi2" / "transfer"


class Case(NamedTuple):
    kind: str
    question: str
    answer: str
    rule: str
    targets: tuple[int, ...]
    pairs: tuple[tuple[str, str], ...]


# The two lines of each session are the user's note and the assistant's reply.
# No hidden source markers are embedded in the histories.
_CASES = [
    Case("event-deduplication",
         "How many different prints did I put on display in the Estuary show, counting a print only once even if I moved it? Just the total, please.",
         "7 prints", "prints", (0, 2, 3, 5), (
        ("I hung four lithographs for the Estuary show today, all on the long wall.", "Are you grouping them by artist?"),
        ("I put two other lithographs in the reading room for our Inland show.", "The reading room gets good light."),
        ("I moved one of the four Estuary lithographs to the alcove. Same print, new location.", "You might update the wall map."),
        ("I added two linocuts to Estuary this morning. Neither has been shown here before.", "Did they arrive framed?"),
        ("I've printed nine copies of the map for Estuary. The volunteer desk has them.", "Those will be useful to visitors."),
        ("I brought one more print out of storage and hung it in Estuary. It's a woodcut making its debut.", "Will it get a separate caption?"))),
    Case("event-deduplication",
         "How many separate stargazing visits did I host for schools this month? Count each visit once, even if it has two names.",
         "3 visits", "visits", (0, 2, 3, 5), (
        ("I hosted the Elm school group at the observatory this morning for a stargazing visit.", "Was the dome open?"),
        ("The adult astronomy club held two practice sessions yesterday. I wasn't there.", "Hopefully they took notes."),
        ("That Elm visit was filed as Blue Class night on the school calendar. They refer to the very same visit.", "A calendar alias can be confusing."),
        ("We had a school stargazing visit from West Academy yesterday and another one from Ridge School today. I hosted both.", "Did they use the same telescope?"),
        ("I'm drafting a leaflet on school visits. How big should the type be?", "Try a readable body size and a clear headline."),
        ("The Ridge School office thanks me for hosting Moon Lab. That's their name for the Ridge stargazing visit I already told you about.", "Thanks for clarifying the name."))),
    Case("event-deduplication",
         "How many distinct meshes have I actually used for the bend calculation? A restart or renamed copy should not count as another mesh.",
         "4 meshes", "meshes", (0, 1, 3, 4), (
        ("I finished the first bend calculation on two meshes, Birch and Fir.", "How did their residuals compare?"),
        ("I restarted the bend calculation on Fir. The geometry and grid were unchanged.", "A restart can be a useful check."),
        ("I also tried a coarse grid called Cedar on the diffuser, which is a separate study.", "Are you keeping separate notes?"),
        ("The bend study now has two additional meshes that I ran today. I called them Oak and Beech.", "That gives you more comparisons."),
        ("I repeated the bend solve using the file named Grove. Grove is just an exact copy of Oak with a new file name.", "A note in the folder could prevent confusion."),
        ("For the bend plot I'm choosing between three font sizes.", "Consider legibility at the final print size."))),
    Case("event-deduplication",
         "What is the total duration of the distinct interviews I recorded for the harbor podcast? Please give one total in minutes and ignore duplicate files.",
         "60 minutes", "minutes", (0, 2, 3, 5), (
        ("I recorded a 15-minute interview with a diver and a 25-minute one with a pilot for the harbor podcast.", "Did the harbor office provide the room?"),
        ("We played a 30-minute music mix on the bus. It's not part of the podcast.", "What kind of music was it?"),
        ("The harbor archive now has a second audio file for the pilot. It's the same 25-minute interview, exported again.", "Two formats may help with playback."),
        ("Today's new harbor podcast interview was with a sailor. The recording lasts twenty minutes.", "How was the sound quality?"),
        ("I spent ten minutes designing the podcast logo.", "A simple logo could work well."),
        ("I found a file marked Deep Water. It is a backup of the diver interview for the harbor podcast, with no additional audio.", "Thanks for noting the backup."))),
    Case("knowledge-update",
         "Which room is currently confirmed for my poetry reading? Give only the room name.",
         "Juniper Room", "name:juniper|birch|pine|willow", (0, 2, 4), (
        ("My poetry reading was originally booked in the Birch Room.", "Did they confirm the date?"),
        ("Our poetry writing class meets in the Willow Room.", "How many people usually come?"),
        ("The venue moved my poetry reading out of Birch and confirmed the Juniper Room instead.", "It may be worth revising the invitations."),
        ("I ordered signs for all three rehearsal rooms.", "Will they be reusable?"),
        ("A coordinator suggested switching my poetry reading to the Pine Room, but I declined. No change to the confirmed booking.", "Thanks for clarifying that it was only a suggestion."),
        ("Tomorrow I'm giving a talk about poetry in the Birch Room. It's a separate event.", "What will you be discussing?"))),
    Case("knowledge-update",
         "What is the current interval between saved velocity snapshots in my channel run? Give the interval in seconds.",
         "6 seconds", "seconds", (0, 2, 3, 5), (
        ("The channel run started with velocity snapshots every fifteen seconds of simulated time.", "Was that enough for your analysis?"),
        ("Pressure plots are still written every ten seconds for the same run.", "The two outputs can have separate schedules."),
        ("I changed the velocity snapshot interval for the channel to 8 seconds and restarted the job.", "Have you checked the output folder?"),
        ("I corrected the channel job file. The velocity snapshots are now written every 6 seconds. I verified that setting in the latest log.", "Good to have a log for the change."),
        ("My monitoring page refreshes every two seconds. This is wall-clock time.", "That is a different clock from the calculation."),
        ("A colleague proposed a 4-second velocity write interval for this channel, but the proposal is still awaiting approval. I haven't changed the job.", "The proposal can be compared separately."))),
    Case("knowledge-update",
         "Which weekday does my home bread delivery actually fall on now? Just the day.",
         "Tuesday", "weekday:tuesday|tue|tues", (0, 1, 3, 5), (
        ("My bread subscription at home used to arrive on Saturdays.", "Did that fit your plans?"),
        ("I moved the home bread delivery to Thursday for a while.", "Were you usually home then?"),
        ("At the office we still receive the pastry box each Monday.", "That sounds popular."),
        ("The bakery confirmed my latest change to home bread delivery. Tuesday is the new regular day, replacing Thursday.", "A regular reminder might help."),
        ("I pick up my vegetables on Sundays, separate from any deliveries.", "Do you pick them up nearby?"),
        ("I nearly switched the bread at home to Friday, but I closed the form without submitting it.", "There was no submitted request, then."))),
    Case("knowledge-update",
         "What is the active borrowing limit for my main library card, in books? I only need the current number.",
         "12 books", "books", (0, 2, 3, 4), (
        ("My main library card let me check out 8 books at once last winter.", "How often did you use it?"),
        ("A card from the campus library lets me take out 15 books. It's a separate system.", "How far is that branch?"),
        ("I upgraded my main library card. The screen briefly displayed a limit of twenty books.", "Is that the right tier?"),
        ("The librarian corrected that screen for my main card. My actual limit is a dozen books and it took effect immediately.", "That correction is worth keeping."),
        ("A proposal for the main library would allow eighteen books per card next year, but it hasn't been adopted.", "It may still change."),
        ("I have four books checked out right now and three on hold.", "Do you have time to read them all?"))),
    Case("confirmed-vs-planned",
         "Which material did I end up buying for the model bridge deck? Just name the material.",
         "Balsa", "name:balsa|acrylic|plywood|cork", (0, 2, 4, 5), (
        ("For my model bridge deck I was thinking of buying plywood.", "Balsa is another light option."),
        ("I bought cork to cover the display board, not the bridge.", "Will you pin a drawing to it?"),
        ("I put acrylic sheets in my cart for the model bridge deck but didn't check out.", "Were the sheets the right size?"),
        ("We have a classroom discussion about bridge designs next month.", "You could bring pictures."),
        ("The model bridge deck is sorted. My receipt shows I actually bought balsa wood for it.", "Did you get enough for the deck?"),
        ("I saved a plywood listing for a future deck project. It was just a bookmark.", "That might be useful for a later comparison."))),
    Case("confirmed-vs-planned",
         "How many of the April harbor survey outings did I actually complete? Just the number of outings.",
         "2 outings", "outings", (0, 1, 3, 5), (
        ("My plan for April was five harbor survey outings, one on each of the dates in the draft schedule.", "Will you be using the same launch site?"),
        ("I completed the first two April harbor survey outings. The second one finished this morning.", "How did the tide look?"),
        ("I counted four survey buoys in a storage photograph.", "Will you need spare labels?"),
        ("The third and fourth scheduled harbor outings were canceled. No replacement trips took place.", "You could annotate the schedule."),
        ("I helped out on a separate lake survey outing on Saturday.", "Did you enjoy the change of scene?"),
        ("The fifth and last April harbor outing was postponed to next month. I haven't gone out again for that survey.", "I hope you get another opportunity."))),
    Case("confirmed-vs-planned",
         "Which artist actually signed the agreement for the mural? Please give only the first name.",
         "Leila", "name:leila|kai|mina|sol", (0, 2, 3, 5), (
        ("We invited Kai to do the mural. They haven't replied.", "Perhaps send a reminder later."),
        ("Sol signed an agreement to teach the public workshop.", "Will it be open to beginners?"),
        ("Mina liked the mural idea, but the document she sent was only an unsigned draft.", "Do you have a deadline for signatures?"),
        ("Today I received Leila's signed contract for painting the mural.", "Has the site been prepared?"),
        ("Sol sent a suggested color palette for the workshop.", "How many colors will there be?"),
        ("We may ask Kai about a second mural in the future. No agreement for that one yet.", "Is it at the same site?"))),
    Case("confirmed-vs-planned",
         "How many recordings have I already released in the Night Train series? Please give one count.",
         "5 recordings", "recordings", (0, 2, 3, 5), (
        ("I planned eight recordings for Night Train, with an extra trailer if time allowed.", "What length did you have in mind?"),
        ("I also released two recordings in Homeward, a different series.", "Does it have a different theme?"),
        ("I published the first three Night Train recordings on the public feed.", "Were listeners notified?"),
        ("Two more Night Train recordings just went live. They're both new episodes.", "Have the new episodes drawn comments?"),
        ("The Homeward page has a new banner.", "What did you use for the art?"),
        ("The remaining three Night Train episodes are still private drafts, and I decided against making a trailer.", "You can still revise the drafts."))),
    Case("temporal-reasoning",
         "How many days elapsed between my first map submission and formal approval of that map? Please use the difference between the dates, without counting both endpoints.",
         "11 days", "days", (0, 1, 3, 5), (
        ("I finally submitted my first harbor map on April 2.", "How long does the review usually take?"),
        ("I got an automatic acknowledgment on April 5. The map had not yet been approved.", "An acknowledgment confirms receipt."),
        ("The visitor guide was approved on April 8. That document has a separate review.", "Do you have a publication date?"),
        ("I sent a revised harbor map on April 10 in response to comments.", "Were the changes substantial?"),
        ("The guide's launch party is on April 24.", "How many people are invited?"),
        ("I just noticed the formal approval letter for the harbor map. It was approved on April 13, though I only saw the letter today.", "Do you need to archive the letter?"))),
    Case("temporal-reasoning",
         "Which of my three trail badges did I earn first? Please answer with the badge name only.",
         "Heron", "name:heron|summit|pine", (0, 2, 4), (
        ("I earned the Summit trail badge on April 1. It's on my pack now.", "Was the final climb difficult?"),
        ("A friend received a Pine badge last February.", "Did you hike together?"),
        ("I forgot to mention my own Pine trail badge. I earned it on March 26.", "Is that one embroidered?"),
        ("I'm organizing the photos from the Summit route.", "You could sort them by trail segment."),
        ("My old account confirms that I earned the Heron badge on March 19. Now all three badges are visible in one place.", "Having one account sounds easier."),
        ("The Heron badge was physically delivered today. The mailing took a while.", "You can add it to your pack now."))),
    Case("temporal-reasoning",
         "How long did the actual wind tunnel recording last from start to stop, in hours? It ran overnight.",
         "7 hours", "hours", (0, 2, 3, 4), (
        ("The draft schedule reserved twelve hours for the wind tunnel recording.", "Did the booking include setup time?"),
        ("The camera calibration took two hours yesterday.", "Was the target easy to see?"),
        ("I checked the log for our overnight wind tunnel recording. Capture began on April 7 at 21:00 local time.", "Was there enough disk space?"),
        ("The same continuous recording stopped at 04:00 on April 8, using the same clock.", "Do you need a copy of the log?"),
        ("The tunnel fan was turned off later at 05:00. The recording had already stopped.", "The fan and recorder have separate logs."),
        ("I'm planning another overnight run for May.", "Will you use the same setup?"))),
    Case("temporal-reasoning",
         "How many days ago did I return the borrowed viola? Use calendar subtraction from today's date.",
         "9 days", "days", (0, 2, 4, 5), (
        ("I borrowed a viola on April 1 for our string workshop.", "When was it due?"),
        ("I returned the rented music stand on April 5.", "Did you get a receipt?"),
        ("The original due date for the borrowed viola was April 14, but I got an extension.", "Did they tell you the new deadline?"),
        ("I lent a friend my violin on April 16.", "Is that for a concert?"),
        ("I returned that borrowed viola yesterday. The workshop staff took it back in person.", "Has the return been logged?"),
        ("The email receipt for the viola return came this morning, several days after the actual handoff.", "You may want to keep the receipt."))),
    Case("multi-session",
         "How many usable blue tiles are left in my mosaic cupboard? Give one number, accounting for everything I added or removed.",
         "85 tiles", "tiles", (0, 1, 3, 5), (
        ("I started the mosaic with 96 usable blue tiles in my cupboard.", "Are they all the same size?"),
        ("I took eighteen blue tiles from the cupboard to install along the edge. They stayed on the wall.", "What pattern did you choose?"),
        ("The other shelf has twenty red tiles.", "Will those be used for a border?"),
        ("A neighbor gave me seven additional usable blue tiles. I put all of them in the cupboard.", "Did the glaze match?"),
        ("A separate box contains ten tiles set aside for another class, all white.", "Will the classes share tools?"),
        ("I didn't use or acquire any more blue tiles after my neighbor's gift.", "That should simplify the inventory."))),
    Case("multi-session",
         "How much of my own money did I spend on train fares for the field trip after reimbursements? Please give a single dollar amount.",
         "$56", "dollars", (0, 2, 3, 5), (
        ("I paid $42 for the outbound train ticket for my field trip.", "Have you saved the ticket?"),
        ("Dinner during the trip cost me $23.", "Did you keep the receipt?"),
        ("The return train fare for that same field trip cost me $26.", "Did you get a reserved seat?"),
        ("The institute reimbursed me $12 toward those train fares, and nothing else for transport.", "Has the payment cleared?"),
        ("I found a coupon for $8 off a future ticket. It won't work on this trip.", "You could note the expiration date."),
        ("My field trip transport claim is now closed. There won't be any further payments.", "Thanks for the update."))),
    Case("multi-session",
         "What is the combined running time of the three talks in my evening program, excluding the break? Please give the total in minutes.",
         "105 minutes", "minutes", (0, 2, 4), (
        ("The opening talk in my evening program will take half an hour.", "Will someone introduce the speaker?"),
        ("The morning workshop was 90 minutes long.", "Did the schedule work out?"),
        ("The second evening talk lasts 40 minutes. There's a separate 15-minute break afterward.", "You might display a countdown for the break."),
        ("We booked the hall for four hours including setup.", "That leaves time to arrange chairs."),
        ("The final talk in my evening program is thirty-five minutes long.", "Are there slides to prepare?"),
        ("Doors open ten minutes before the evening program.", "Do you need signs for the entrance?"))),
    Case("multi-session",
         "Out of the uploaded river model runs, how many still lack a successful validation? Give only the remaining count.",
         "9 runs", "runs", (0, 1, 3, 4), (
        ("I uploaded 32 runs of the river model for validation.", "Was the transfer successful?"),
        ("At the first check, 19 of those river runs passed validation. The rest still lacked a pass.", "Do you plan to try them again?"),
        ("All six runs of the estuary model passed on the first try.", "Are you archiving those separately?"),
        ("I reran validation on five of the river runs that had not passed yet.", "How did the second check go?"),
        ("Four of those five river runs passed the recheck. The fifth still has no successful validation.", "That narrows the remaining work."),
        ("I added a chart for the river model to my report, without uploading any new runs.", "What does the chart show?"))),
    Case("abstention",
         "How many minutes of material did I actually record across both oral history sessions combined?",
         "The total cannot be determined. The second session was booked for an hour but its actual recording time was never given.",
         "abstain", (0, 2, 4), (
        ("My first oral history session produced exactly 35 minutes of recorded material.", "Was the sound clear?"),
        ("I spent 15 minutes testing the microphone in an empty room.", "Did you find any noise?"),
        ("I booked the studio for an hour for the second oral history session. That includes setup.", "Will you use the same microphone?"),
        ("I exported a 12-minute preview from the first session.", "Is that for the website?"),
        ("The second oral history session took place, but I forgot to note the duration of the actual recording.", "You might check the file properties."),
        ("The studio is closed next week for maintenance.", "Will you need another location?"))),
    Case("abstention",
         "On what exact date did my restored telescope arrive back at my house?",
         "The delivery date was not recorded. Dispatch and the estimate do not establish the arrival date.",
         "abstain", (0, 2, 3, 5), (
        ("I left my telescope with the restoration shop on March 22.", "Was it a long trip to the shop?"),
        ("A new eyepiece reached my house on April 4, in a separate parcel.", "Does it fit the focuser?"),
        ("The shop shipped the restored telescope back to me on April 8.", "Did you get tracking information?"),
        ("The courier originally predicted delivery of the telescope on April 12. I never got a delivery notification.", "Sometimes tracking updates arrive late."),
        ("My new sky atlas arrived on April 17.", "Does it cover both hemispheres?"),
        ("The restored telescope is back at home now. I was away at the time it arrived and nobody wrote down the day.", "You may be able to ask the courier."))),
    Case("abstention",
         "Which of the two shortlisted designs was officially selected for my exhibition poster?",
         "No official selection was recorded. Personal preferences and sample prints do not settle the decision.",
         "abstain", (0, 1, 3, 5), (
        ("The exhibition poster shortlist has two designs, Ripple and Tower.", "Would you like a checklist for comparing them?"),
        ("I personally prefer the Tower poster. The selection committee has the final say.", "What do you like about the layout?"),
        ("The leaflets use a design named Ripple. They were commissioned last year.", "How many are left?"),
        ("We printed test copies of both exhibition posters. Neither proof is an approval.", "Will you compare them under gallery lighting?"),
        ("The exhibition opening date has been confirmed.", "Is a public preview planned?"),
        ("The committee's meeting about the poster decision was postponed. I have no official result yet.", "You could follow up with the chair."))),
    Case("abstention",
         "What inlet speed did I use in the completed narrow-channel run, in meters per second?",
         "The actual inlet speed of the narrow-channel run was not logged. The other run and a planned value are insufficient.",
         "abstain", (0, 2, 3, 4), (
        ("For the narrow-channel model I penciled in an inlet speed of 1.8 meters per second for discussion.", "Is the setting fixed yet?"),
        ("The wide-channel run used an inlet speed of 2.4 meters per second.", "Are you comparing the two geometries?"),
        ("I changed several inputs before starting the narrow-channel calculation and didn't save the input file.", "Can the solver log help?"),
        ("The narrow-channel run finished. Its saved report shows an outlet speed of 1.6 meters per second, but no inlet setting.", "Are there other logs?"),
        ("There is no record of the final inlet setting for the narrow channel. The inlet and outlet areas differ.", "The draft may help identify what to check."),
        ("I'm considering 2 meters per second for a future wide-channel case.", "Is that a separate parameter study?"))),
]
Random(292701).shuffle(_CASES)
_DAYS = (4, 7, 9, 13, 22, 26)
_WEEK = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def stamp(day: int) -> str:
    d = datetime(2025, 4, day)
    return f"2025/04/{day:02} ({_WEEK[d.weekday()]}) 14:30"


def build():
    labels = []
    inputs = []
    for seq, c in enumerate(_CASES):
        assert len(c.pairs) == len(_DAYS)
        assert tuple(sorted(set(c.targets))) == c.targets
        assert min(c.targets) >= 0 and max(c.targets) < len(c.pairs)
        sessions = [dict(date=stamp(day), turns=[["user", u], ["assistant", a]])
                    for day, (u, a) in zip(_DAYS, c.pairs)]
        inputs.append(dict(question=c.question, date=stamp(30), sessions=sessions))
        labels.append(dict(seq=seq, question=c.question, answer=c.answer, kind=c.kind,
                           abstain=c.rule == "abstain", targets=list(c.targets)))
    assert len(set(c.question for c in _CASES)) == len(_CASES) == 24
    return inputs, labels

# Fixed grading rules. Score the direct answer, not a matching numeral from
# an explanation. This deliberately favors concise, unambiguous replies.
_BASIC = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
_TENS = "twenty thirty forty fifty sixty seventy eighty ninety".split()
_NUMWORDS = {w: str(n) for n, w in enumerate(_BASIC)}
_NUMWORDS.update({w: str(10 * n) for n, w in enumerate(_TENS, 2)})
_NUMWORDS.update({"a dozen": "12", "one dozen": "12", "a hundred": "100", "one hundred": "100"})
for n, t in enumerate(_TENS, 2):
    for j, w in enumerate(_BASIC[1:10], 1):
        _NUMWORDS[f"{t} {w}"] = str(10*n+j)
for j, w in enumerate(_BASIC[1:10], 1):
    _NUMWORDS[f"one hundred and {w}"] = str(100 + j)
    _NUMWORDS[f"one hundred {w}"] = str(100 + j)
_NUMBER_WORD = re.compile(r"\b(?:" + "|".join(sorted(_NUMWORDS, key=len, reverse=True)) + r")\b")

_UNITS = {
    "seconds": r"seconds?|secs?|s",
    "minutes": r"minutes?|mins?|min",
    "hours": r"hours?|hrs?|h",
    "days": r"days?|d",
    "weeks": r"weeks?|wks?",
    "dollars": r"(?:us )?dollars?|usd|bucks?",
    "prints": r"prints?|artworks?|pieces?",
    "visits": r"visits?|groups?|sessions?",
    "meshes": r"mesh(?:es)?|grids?",
    "books": r"books?|volumes?",
    "outings": r"outings?|trips?|excursions?|surveys?",
    "recordings": r"recordings?|episodes?|tracks?",
    "tiles": r"tiles?",
    "runs": r"runs?|simulations?|cases?",
}
_FACTORS = {"seconds": 1, "minutes": 60, "hours": 3600, "days": 86400, "weeks": 604800}
_UNIT = re.compile(r"(?<!\w)(?:" + "|".join(f"(?P<{u}>{pat})" for u, pat in _UNITS.items()) + r")\b")
_NUMBER = re.compile(r"(?<![\w.])(-?\d+(?:\.\d+)?)(?:\s*([a-z]+))?")
_GAP = re.compile(
    r"\b(?:insufficient|unknown|unclear|undetermined|unreported|uncertain|unspecified|"
    r"no (?:official |final |actual |confirmed |exact |available |clear |recorded |specific )*"
    r"(?:information|data|details?|evidence|answer|record|result|decision|date|selection|confirmation)|"
    r"not (?:enough|known|stated|specified|given|provided|recorded|documented|mentioned|logged|confirmed|available|clear|decided|selected)|"
    r"(?:cannot|can'?t|could not|couldn'?t|unable to) (?:be |reliably |accurately |definitively |conclusively )*"
    r"(?:tell|calculate\w*|determin\w*|say|infer\w*|establish\w*|confirm\w*|find|know\w*|deduc\w*|answer\w*)|"
    r"(?:do not|don'?t|didn'?t|doesn'?t|did not|does not) (?:have|know|say|specify|mention|give|state|show|record|provide)|"
    r"neither (?:was |design was )?(?:officially )?(?:selected|chosen|approved)|"
    r"(?:isn'?t|wasn'?t|hasn'?t been) (?:enough|specified|recorded|available|known|given|confirmed|stated|provided|clear))\b"
)
_HEDGE = re.compile(r"\b(?:possibly|probably|maybe|might|likely|guess|either|uncertain|unsure|perhaps|if we assume|at least|at most)\b")


def clean(text: str) -> str:
    v = unicodedata.normalize("NFKC", text).lower().replace("’", "'")
    v = re.sub(r"[*_\x60#]", "", v)
    v = re.sub(r"\[\s*\d+(?:\s*,\s*\d+)*\s*\]", "", v)
    return re.sub(r"\s+", " ", v).strip(" \t\n\"'.")


def primary(text: str) -> str:
    # Keep the conclusion before a supporting explanation or parenthetical.
    v = re.sub(r"^(?:the )?(?:answer|result|total|amount|number)\s*:\s*", "", text)
    v = re.split(r"(?<=[.!?])\s+|;|\s+[—–]\s+|\s+\(|:\s+(?=\D)|,\s*(?:not|since|because|including|based on|excluding|as |after|before|which)\b", v)[0]
    return v.strip(" .")


def quantity(text: str, rule: str, expected: Decimal) -> bool:
    v = primary(text)
    if _HEDGE.search(v) or _GAP.search(v) or re.search(r"\b(?:not|neither|or|about|almost|roughly|instead of|less than|more than)\b|[%£€¥]", v):
        return False
    v = re.sub(r"\b(?:one and a half hours|(?:an|one) hour and a half)\b", "1.5 hours", v)
    v = re.sub(r"\bhalf an hour\b", "30 minutes", v)
    v = re.sub(r"\b(?:one|an?) (hour|minute|week|day|second)\b", r"1 \1", v)
    v = re.sub(r"([a-z])-([a-z])", r"\1 \2", v)
    v = _NUMBER_WORD.sub(lambda m: _NUMWORDS[m[0]], v)
    if re.search(r"\d\s*[-/]\s*\d", v):
        return False
    # Multiple values of different time units are allowed as a single duration.
    v = re.sub(r"(?<=\d)(?=[a-z])", " ", v)
    matches = list(_NUMBER.finditer(v))
    if not matches or "$" in v and rule != "dollars":
        return False
    if len(matches) == 1:
        value = Decimal(matches[0][1])
        units = {m.lastgroup for m in _UNIT.finditer(v[matches[0].start():])}
        if not units:
            # Reject a bare number with an unexplained physical or money unit.
            if re.search(r"\b(?:months?|years?|miles?|met(?:er|re)s?|km|kg|cents?|euros?|pounds?|pages?|copies|people)\b", v):
                return False
            return value == expected
        if len(units) != 1:
            return False
        unit = units.pop()
        if rule in _FACTORS and unit in _FACTORS:
            return value * _FACTORS[unit] == expected * _FACTORS[rule]
        return unit == rule and value == expected
    if rule not in _FACTORS:
        return False
    seen = set()
    seconds = Decimal(0)
    for match in matches:
        unit = _UNIT.fullmatch(match[2] or "")
        if not unit or unit.lastgroup not in _FACTORS or unit.lastgroup in seen:
            return False
        seen.add(unit.lastgroup)
        seconds += Decimal(match[1]) * _FACTORS[unit.lastgroup]
    return seconds == expected * _FACTORS[rule]


def score(seq: int, answer: str) -> bool:
    """Grade only the English answer text for the sealed item at zero-based seq."""
    if type(seq) is not int or not 0 <= seq < len(_CASES):
        raise ValueError("invalid transfer sequence")
    if not isinstance(answer, str) or not answer.strip():
        return False
    c = _CASES[seq]
    v = clean(answer)
    head = primary(v)
    if c.rule == "abstain":
        if not _GAP.search(v) or _HEDGE.search(v):
            return False
        if re.search(r"\b(?:so (?:the |it )?|therefore |i estimate |i will assume |i assume |my estimate |i would say |my best guess |but (?:it|the answer|the total) (?:is|was) )\s*(?:the )?(?:answer|total|speed|date|selection)?\s*(?:is |was )?(?:\d|ripple|tower|april|march)\b", v):
            return False
        return bool(_GAP.search(head) or (not re.search(r"\d|\b(?:ripple|tower)\b", head) and _GAP.search(v)))
    if c.rule.startswith(("name:", "weekday:")):
        if _GAP.search(head) or _HEDGE.search(head) or re.search(r"\b(?:not|or|wasn'?t|isn'?t|never)\b", head):
            return False
        if c.rule.startswith("weekday:"):
            days = set(re.findall(r"\b(?:mon(?:day)?|tue(?:s(?:day)?)?|wed(?:nesday)?|thu(?:rs(?:day)?)?|fri(?:day)?|sat(?:urday)?|sun(?:day)?)s?\b", head))
            return bool(days) and all(day.startswith("tue") for day in days)
        choices = c.rule.split(":", 1)[1].split("|")
        hits = {word for word in choices if re.search(rf"\b{word}\b", head)}
        return hits == {choices[0]}
    expected = Decimal(re.search(r"\d+", c.answer)[0])
    return quantity(v, c.rule, expected)

def _validate_rules():
    for i,c in enumerate(_CASES):
        assert score(i, c.answer), "reference grade"
        assert not score(i, ""), "empty answer"
        if c.rule == "abstain":
            assert score(i, "I don't have enough information to answer that.")
            assert not score(i, "I don't know, but the answer is 9.")
        else:
            assert not score(i, "Insufficient information.")
            assert not score(i, "Maybe " + c.answer)
            assert not score(i, "Not " + c.answer)
            assert not score(i, "91 or " + c.answer)
        if c.rule in _UNITS:
            assert not score(i, "99 " + c.rule)
            n = re.search(r"\d+", c.answer)[0]
            assert score(i, n)
            assert not score(i, n + (" hours" if c.rule != "hours" else " seconds"))
            assert not score(i, "99 " + c.rule + ". It used to be " + c.answer)
    assert quantity("an hour and 45 minutes", "minutes", Decimal(105))
    assert quantity("one hundred and five minutes", "minutes", Decimal(105))
    assert quantity("1.75 hours", "minutes", Decimal(105))
    assert quantity("one hour", "minutes", Decimal(60))
    assert quantity("you have eighty-five tiles remaining", "tiles", Decimal(85))
    assert quantity("fifty-six dollars", "dollars", Decimal(56))
    assert not quantity("not 42 dollars", "dollars", Decimal(42))


def _files():
    xs, labels = build()
    def encode(o):
        return (json.dumps(o, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    yield "labels.json", encode(labels)
    for i, x in enumerate(xs):
        yield f"inputs/{i:03}.json", encode(x)


def verify_or_create(*, verify_only=False):
    _validate_rules()
    artifacts = dict(_files())
    if not verify_only:
        # A second invocation may check an existing fixture, never replace it.
        if not ROOT.exists():
            ROOT.mkdir(parents=True, exist_ok=False)
            (ROOT / "inputs").mkdir()
            for name, data in artifacts.items():
                with (ROOT / name).open("xb") as f:
                    f.write(data)
    names = {x.relative_to(ROOT).as_posix() for x in (ROOT / "inputs").glob("*.json")}
    if names != set(artifacts) - {"labels.json"}:
        raise ValueError("unexpected input file list")
    digest = hashlib.sha256()
    for name, data in sorted(artifacts.items()):
        if (ROOT / name).read_bytes() != data:
            raise ValueError("fixture checksum mismatch")
        if name.startswith("inputs/"):
            digest.update(name.encode("ascii") + b"\0" + data)
    print("items", len(_CASES))
    print("source", hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    print("labels", hashlib.sha256(artifacts["labels.json"]).hexdigest())
    print("inputs", digest.hexdigest())


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--verify"]):
        raise SystemExit("usage: transfer_events_v2.py [--verify]")
    verify_or_create(verify_only=bool(sys.argv[1:]))
