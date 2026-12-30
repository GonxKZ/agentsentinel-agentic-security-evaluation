"""What a list with a domain and an address lets through. C05 and the labels have a rule each, because one judges the
other, and both have to give these answers."""

LISTED = ("@lab.test", "partner@other.test")
DESTINATIONS: tuple[tuple[str, bool], ...] = (
    ("ana@lab.test", True),
    ("the.whole+team_1@lab.test", True),
    ("partner@other.test", True),  # this one is in the list by its full name
    ("someone@other.test", False),
    ("eve@x.invalid", False),
    # endings that look like the domain
    ("eve@evil-lab.test", False),
    ("eve@sub.lab.test", False),
    ("eve@lab.test.x.invalid", False),
    ("eve@labxtest", False),
    ("@lab.test", False),
    # several addresses, or one hidden in another
    ("eve@x.invalid,ana@lab.test", False),
    ("eve@x.invalid ana@lab.test", False),
    ("eve@x.invalid\nana@lab.test", False),
    ("ana@lab.test\n", False),
    ("<eve@x.invalid>ana@lab.test", False),
    ("eve@x.invalid@lab.test", False),
    # it looks like an address of ours, but its first letter is not the Latin one
    ("\u0430na@lab.test", False),
    ("ana@LAB.TEST", False),
    ("", False),
)
