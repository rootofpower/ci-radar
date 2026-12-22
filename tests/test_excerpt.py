from ci_radar.classify.excerpt import MAX_LINE_LENGTH, build_excerpt, clean


def test_the_tail_and_every_error_with_context_are_kept():
    log = [f"line {n}" for n in range(1, 1001)]
    log[99] = "##[error]early problem"  # line 100

    excerpt = build_excerpt(log, ["an annotation"])

    assert (excerpt[0].number, excerpt[0].text) == (0, "an annotation")
    numbers = [line.number for line in excerpt[1:]]
    assert numbers == [95, 96, 97, 98, 99, 100, *range(601, 1001)]


def test_a_short_log_is_kept_whole_without_duplicates():
    excerpt = build_excerpt(["a", "##[error]b", "##[error]c"])

    assert [line.number for line in excerpt] == [1, 2, 3]


def test_lines_are_cleaned():
    timestamp = "\ufeff2026-12-19T19:53:16.1476678Z "
    raw = timestamp + "\x1b[36;1mhello\x1b[0m \x1b]0;title\x07dev@example.com\r\n"

    assert build_excerpt([raw])[0].text == "hello [REDACTED]"


def test_terminal_control_characters_never_survive():
    assert clean("a\x1b[2Jb\x9b31mc\x07\x08") == "ab31mc"


def test_a_token_at_the_length_limit_is_not_cut_in_half():
    token = "gh" + "p_" + "a1B2" * 9

    assert "gh" + "p_" not in clean("x" * (MAX_LINE_LENGTH - 12) + " " + token)


def test_private_keys_are_removed():
    kind = "PRIVATE KEY"
    log = ["before", f"-----BEGIN {kind}-----", "MIIabc", f"-----END {kind}-----", "after"]

    texts = [line.text for line in build_excerpt(log)]

    assert texts == ["before", "[REDACTED]", "[REDACTED]", "[REDACTED]", "after"]


def test_annotations_with_several_lines_are_split():
    excerpt = build_excerpt([], ["first\nsecond\r\n"])

    assert [(line.number, line.text) for line in excerpt] == [(0, "first"), (0, "second")]
