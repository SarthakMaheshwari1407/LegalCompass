"""Generate the synthetic, labelled redaction evaluation set.

    agent-service/.venv/Scripts/python agent-service/scripts/eval/build_redaction_dataset.py

Writes redaction_dataset/note_NN.txt plus note_NN.json (labels). The labels
are exact because the generator records each value's character span at the
moment it inserts it; nothing is labelled by hand afterwards.

Everything is made up: names are common first names and surnames combined at
random, numbers are random (Aadhaar-format numbers get a valid Verhoeff check
digit so they look real to a checksum), and emails use the reserved
example.com / example.in domains. Seeded, so re-running gives the same files.

Each label lists:
  spans:     PII that MUST be redacted, with its category and a finer kind
  negatives: text that must NOT be redacted (institutions, districts, roles,
             event dates, statute numbers, amounts, a public helpline)
"""

from __future__ import annotations

import json
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.services.pii_detector import verhoeff_check_digit  # noqa: E402

OUT = Path(__file__).resolve().parent / "redaction_dataset"
NOTES = 50
SEED = 13

FIRST = [
    "Ramesh", "Lakshmamma", "Manjunath", "Savitha", "Basavaraj", "Shivakumar", "Yellamma",
    "Sunita", "Imran", "Fatima", "Mohan", "Geetha", "Nagaraj", "Chandrakala", "Raju", "Kavya",
    "Prakash", "Shanthamma", "Hanumanthappa", "Rekha", "Abdul", "Meena", "Venkatesh", "Pushpa",
    "Siddappa", "Anitha", "Mallikarjun", "Roopa", "Salim", "Gangamma",
]
LAST = [
    "Gowda", "Hegde", "Naik", "Patil", "Kulkarni", "Devi", "Begum", "Reddy", "Shetty", "Rao",
    "Sharma", "Yadav", "Khan", "Hosamani", "Talawar", "Biradar", "Madar",
]
VILLAGES = [
    "Hosakere", "Kenchanahalli", "Mallapura", "Belagere", "Hunasagi", "Kurubarahalli",
    "Chikkanahalli", "Bannikoppa", "Tegginakeri", "Doddamaralavadi", "Kalkeri", "Sompura",
]
STREETS = ["Gandhi Nagar", "Ambedkar Colony", "Nehru Road", "Basaveshwara Layout", "Market Street"]
EMPLOYERS = ["Shree Lakshmi Garments", "Sai Brick Works", "Mahalakshmi Stone Crushers", "Annapurna Rice Mill"]

INSTITUTIONS = [
    "KSLSA", "the Haveri DLSA", "the Kolar DLSA", "the Taluk Legal Services Committee",
    "the Lok Adalat", "the High Court of Karnataka", "the District Court", "NALSA",
]
DISTRICTS = ["Haveri", "Kolar", "Chikkaballapur", "Ramanagara", "Dharwad", "Bengaluru Urban"]
ROLES = ["the PLV", "a panel advocate", "the member secretary", "the district judge", "the taluk coordinator"]
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
          "September", "October", "November", "December"]


class Note:
    """Builds text piece by piece and records labelled spans as it goes."""

    def __init__(self, rng: random.Random):
        self.rng = rng
        self.parts: list[str] = []
        self.length = 0
        self.spans: list[dict] = []
        self.negatives: list[dict] = []

    def add(self, text: str) -> None:
        self.parts.append(text)
        self.length += len(text)

    def pii(self, category: str, kind: str, value: str) -> None:
        self.spans.append({"start": self.length, "end": self.length + len(value),
                           "category": category, "kind": kind, "text": value})
        self.add(value)

    def keep(self, kind: str, value: str) -> None:
        self.negatives.append({"start": self.length, "end": self.length + len(value),
                               "kind": kind, "text": value})
        self.add(value)

    @property
    def text(self) -> str:
        return "".join(self.parts)


# ----- value generators -------------------------------------------------

def person(rng): return f"{rng.choice(FIRST)} {rng.choice(LAST)}"
def first_name(rng): return rng.choice(FIRST)


def mobile(rng):
    digits = str(rng.randint(6, 9)) + "".join(str(rng.randint(0, 9)) for _ in range(9))
    style = rng.choice(["5-5", "plain", "+91 5-5", "+91-plain", "3-3-4"])
    if style == "5-5":
        return f"{digits[:5]} {digits[5:]}"
    if style == "plain":
        return digits
    if style == "+91 5-5":
        return f"+91 {digits[:5]} {digits[5:]}"
    if style == "+91-plain":
        return f"+91-{digits}"
    return f"{digits[:3]} {digits[3:6]} {digits[6:]}"  # a grouping patterns often miss


def landline(rng):
    return f"0{rng.choice(['80', '8375', '8152', '836'])}-{rng.randint(200, 299)} {rng.randint(1000, 9999)}"


def aadhaar(rng):
    body = str(rng.randint(2, 9)) + "".join(str(rng.randint(0, 9)) for _ in range(10))
    number = body + verhoeff_check_digit(body)
    return f"{number[:4]} {number[4:8]} {number[8:]}" if rng.random() < 0.7 else number


def pan(rng):
    letters = "".join(rng.choice("ABCDEFGHJKLMNPRSTUVWXYZ") for _ in range(3))
    return f"{letters}P{rng.choice('ABCDEFGHKMNRSTVY')}{rng.randint(1000, 9999)}{rng.choice('ABCDEFGHJKLMNPRSTUVWXYZ')}"


def voter_id(rng):
    return f"{rng.choice(['KAR', 'KTK', 'BLR', 'HVR'])}{rng.randint(1000000, 9999999)}"


def fir(rng):
    n, y = rng.randint(1, 450), rng.choice([2022, 2023, 2024, 2025])
    return rng.choice([f"FIR No. {n}/{y}", f"FIR {n}/{str(y)[2:]}", f"Crime No. {n}/{y}"])


def court_case(rng):
    n, y = rng.randint(1, 3000), rng.choice([2021, 2022, 2023, 2024])
    return rng.choice([f"O.S. No. {n}/{y}", f"Crl.P. {n}/{y}", f"M.C. No. {n}/{y}", f"Case No. {n}/{y}"])


def dob(rng):
    d, m, y = rng.randint(1, 28), rng.randint(1, 12), rng.randint(1955, 2004)
    return rng.choice([f"{d:02d}/{m:02d}/{y}", f"{d} {MONTHS[m - 1]} {y}", f"{d:02d}-{m:02d}-{y}"])


def email(rng):
    first, last = rng.choice(FIRST).lower(), rng.choice(LAST).lower()
    return f"{first}.{last}{rng.randint(10, 99)}@{rng.choice(['example.com', 'mail.example.in'])}"


def event_date(rng):
    return f"{rng.randint(1, 28)} {rng.choice(MONTHS)} {rng.choice([2024, 2025])}"


# ----- sentence templates -----------------------------------------------
# {slot} markers: PII slots are labelled spans; NEG slots are negatives.

PII_SLOTS = {
    "person": ("PERSON", "name", person),
    "first": ("PERSON", "first_name", first_name),
    "village": ("LOCATION", "village", lambda r: r.choice(VILLAGES)),
    "address": ("LOCATION", "address", lambda r: f"#{r.randint(1, 240)}, {r.randint(1, 9)}th Cross, {r.choice(STREETS)}"),
    "mobile": ("PHONE", "mobile", mobile),
    "landline": ("PHONE", "landline", landline),
    "email": ("EMAIL", "email", email),
    "aadhaar": ("ID_NUMBER", "aadhaar", aadhaar),
    "pan": ("ID_NUMBER", "pan", pan),
    "voter": ("ID_NUMBER", "voter_id", voter_id),
    "fir": ("CASE_NUMBER", "fir", fir),
    "case": ("CASE_NUMBER", "court_case", court_case),
    "dob": ("DATE_OF_BIRTH", "dob", dob),
    "age": ("DATE_OF_BIRTH", "age", lambda r: f"{r.randint(19, 78)}-year-old"),
    "employer": ("ORGANISATION", "employer", lambda r: r.choice(EMPLOYERS)),
}
NEG_SLOTS = {
    "inst": ("institution", lambda r: r.choice(INSTITUTIONS)),
    "district": ("district", lambda r: r.choice(DISTRICTS)),
    "role": ("role", lambda r: r.choice(ROLES)),
    "event_date": ("event_date", event_date),
    "amount": ("amount", lambda r: f"Rs. {r.choice(['25,000', '1,50,000', '2,50,000', '8,000', '40,000'])}"),
    "count": ("count", lambda r: str(r.randint(12, 320))),
    "statute": ("statute", lambda r: r.choice([
        "Section 12 of the Legal Services Authorities Act, 1987",
        "Section 125 of the CrPC", "Section 498A of the IPC",
        "the Protection of Women from Domestic Violence Act, 2005"])),
    "helpline": ("helpline", lambda r: "15100"),
}

OPENERS = [
    "Session notes, {inst}, {district} district.",
    "Record of the legal awareness camp held on {event_date} by {inst}.",
    "PLV field visit report, {district}, {event_date}.",
    "Notes from the monthly review meeting of {inst}.",
]
PII_SENTENCES = [
    "{person} from {village} village approached {role} about a land dispute.",
    "{person}, a {age} widow, said her pension had stopped after her husband died.",
    "She can be reached on {mobile} in the evenings.",
    "Her Aadhaar ({aadhaar}) was linked to the wrong bank account.",
    "The complaint was registered as {fir} at the local police station.",
    "{first}'s brother had filed {case} against the family.",
    "{person} (DOB {dob}) needed a copy of his ration card.",
    "The applicant was born on {dob} and has no birth certificate.",
    "He gave his PAN as {pan} for the compensation form.",
    "Her voter ID {voter} was used to confirm her address at {address}.",
    "{first} wrote to {email} asking for an update.",
    "The office landline {landline} was given for follow-up.",
    "{person} worked at {employer} and was not paid for four months.",
    "A {age} labourer from {village} said the contractor took his Aadhaar card.",
    "The family lives at {address}, {village}.",
    "{first} called again on {mobile} on the next day.",
    "{person} and {person} were both accused in {fir}.",
    "Contact for the survivor's sister: {mobile}, {email}.",
]
CONTEXT_SENTENCES = [
    "{role} explained the free legal aid available under {statute}.",
    "{count} people attended, most of them women from nearby villages.",
    "The case was referred to {inst} for the next sitting.",
    "{inst} awarded compensation of {amount}.",
    "The helpline {helpline} was announced at the end of the session.",
    "{role} from {district} said the next camp will be on {event_date}.",
    "Follow-up is due before {event_date}; {role} will coordinate with {inst}.",
    "The approach worked because {role} visited homes before the camp.",
    "About {count} applications were filed with {inst} in {district}.",
]


def render(note: Note, template: str) -> None:
    for position, piece in enumerate(re.split(r"(\{[a-z_]+\})", template)):
        if piece.startswith("{") and piece.endswith("}"):
            slot = piece[1:-1]
            if slot in PII_SLOTS:
                category, kind, make = PII_SLOTS[slot]
                note.pii(category, kind, make(note.rng))
            else:
                kind, make = NEG_SLOTS[slot]
                value = make(note.rng)
                # A value that opens the sentence ("the PLV said…") gets a capital.
                if position == 1 and template.startswith("{"):
                    value = value[0].upper() + value[1:]
                note.keep(kind, value)
        else:
            note.add(piece)


def build(rng: random.Random, index: int) -> Note:
    note = Note(rng)
    render(note, rng.choice(OPENERS))
    note.add("\n\n")
    # Every 10th note has no PII at all: only things that must survive.
    pii_count = 0 if index % 10 == 0 else rng.randint(4, 7)
    sentences = rng.sample(PII_SENTENCES, pii_count) + rng.sample(CONTEXT_SENTENCES, rng.randint(2, 4))
    rng.shuffle(sentences)
    for i, sentence in enumerate(sentences):
        render(note, sentence)
        note.add("\n\n" if i % 3 == 2 else " ")
    note.add("Next steps were agreed with the team.\n")
    return note


def main() -> None:
    rng = random.Random(SEED)
    OUT.mkdir(parents=True, exist_ok=True)
    totals: dict[str, int] = {}
    for index in range(1, NOTES + 1):
        note = build(rng, index)
        name = f"note_{index:02d}"
        (OUT / f"{name}.txt").write_text(note.text, encoding="utf-8", newline="\n")
        labels = {"id": name, "spans": note.spans, "negatives": note.negatives}
        (OUT / f"{name}.json").write_text(json.dumps(labels, indent=2) + "\n", encoding="utf-8", newline="\n")
        for span in note.spans:
            totals[span["category"]] = totals.get(span["category"], 0) + 1
        totals["(negatives)"] = totals.get("(negatives)", 0) + len(note.negatives)
        # Sanity: every label points at exactly its text.
        for item in note.spans + note.negatives:
            assert note.text[item["start"]:item["end"]] == item["text"], (name, item)
    print(f"Wrote {NOTES} notes to {OUT}")
    for category, count in sorted(totals.items()):
        print(f"  {category:15} {count}")


if __name__ == "__main__":
    main()
