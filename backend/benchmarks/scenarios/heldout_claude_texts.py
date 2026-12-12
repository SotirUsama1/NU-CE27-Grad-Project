"""C6 held-out set written by Claude (O2, T017), after the compact prompt and M0+ were frozen (runs/freeze.md).

Other boxes, racks and places than the dev texts; English, Egyptian Arabic, MSA, mixed and fragments. Reported
apart from the dev texts and from the set the user and classmates write. Expectations in
benchmarks/expectations/heldout_claude.py, written before any run.
"""

TEXTS = {
    "S1": (
        "Please move box A-042 to the dock staging area.",
        "B-155 needs to go to the centre of zone B.",
        "Carry A-013 over to the shipping dock conveyor.",
    ),
    "S2": (
        "عايز الصندوق D-056 يروح على الـ dock لو سمحت",
        "يُرجى نقل الصندوق A-111 إلى ناقل رصيف الشحن.",
        "A-032 -> home, pls",
    ),
    "S3": (
        "Send the truck any box from rack D3-1, level 2 that our robots are able to lift.",
        "هات أي صندوق نقدر نشيله من rack D2-0 level 1 وودّيه الـ staging area",
    ),
    "S4": (
        "Either D-054 or D-056 should go to the dock, whichever the fleet can actually move.",
        "ابعت واحد بس من A-002 أو A-042 على العربية، اللي الروبوتات تقدر تشيله",
    ),
    "S5": (
        (
            "Before anyone touches B-152, the scout must inspect the shelf spot of box A-021. When that inspection "
            "is finished, a transport robot takes B-152 to the dock staging area."
        ),
        (
            "Deliver A-042 to the shipping dock conveyor and D-056 to the dock staging area, both at the same time. "
            "A scout checks the staging area first; the robot with D-056 may pick it up right away but drives "
            "there loaded only after that check."
        ),
    ),
    "S6": (
        "Swap A-032 and A-042 on their shelves.",
        "بدّل مكان D-056 مع A-111: كل واحد يروح مكان التاني",
    ),
    "S7": (
        "Take A-042 and D-054 to the dock staging area.",
        "ودّي A-111 و A-003 على الـ truck",
    ),
    "S8": (
        "Get A-032 or D-056 to the dock, whichever is closer.",
        "B-152 / B-155 -> zone C centre, any one of them",
    ),
    "S9": (
        (
            "Three robots at once: A-042 to the dock staging area, and a box the fleet can lift from rack D3-1, "
            "level 2 to the delivery truck. A scout checks the staging area; A-042 may be collected now but is "
            "carried there only after the check."
        ),
        (
            "ودّي A-042 و A-003 على الـ truck. الـ scout يفحص الـ truck الأول، والروبوت اللي شايل A-042 ميروحش "
            "هناك محمّل غير بعد الفحص"
        ),
    ),
}
