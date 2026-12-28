"""Short invented conversas, each with what should come of it, tried on the real model:

    uv run python -m tests.examples              all of them
    uv run python -m tests.examples NAME ...     the ones named, with what was said
    uv run python -m tests.examples --help       the rest

It spends DeepSeek credits, so it is never part of the tests (tests/test_examples.py tests the
runner, with a scripted model). The examples are in cases.py; example.py is what they are
written with, and says what each word means.
"""
