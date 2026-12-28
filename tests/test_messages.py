"""The fixed things nheww says: the ones no model writes."""

from __future__ import annotations

import re

from nheww import engine


def test_fixed_messages_are_serious_and_carry_no_emoji_but_the_status_marks():
    fixed = [getattr(engine, name) for name in dir(engine) if name.startswith("MSG_")]
    assert len(fixed) == 13
    # The ones that are built: the notices about a thread, and to who answered second.
    settled = {"settled_by": "Bruno", "status": "recorded"}
    built = [
        engine.thread_expired("21:40"), engine.thread_expired("21:40", recorded=False),
        engine.answered_before("Ana", settled), engine.answered_before("Bruno", settled | {"status": "discarded"}),
    ]
    slang = re.compile(r"\b(oi|opa|valeu|fechou|beleza|show|pra|tá|tenta|manda)\b", re.IGNORECASE)
    for text in (*fixed, *built):
        assert "!" not in text and not slang.search(text), text
        # ✅ done, ⚠️ needs attention, ❌ failed: only these, and only as the first character.
        rest = re.sub(r"^(✅|⚠️|❌) ", "", text)
        assert all(ord(char) < 0x2190 for char in rest), text  # arrows, symbols and emojis
    assert (engine.MSG_ERROR[0], engine.MSG_LIMIT[0], engine.MSG_NO_CREDITS[0], engine.MSG_CREDITS_BACK[0]) == ("❌", "⚠", "⚠", "✅")
    # Serious is not impersonal: it is an assistant that speaks, in the first person, and it
    # does not sound like a system reporting on itself.
    spoken = {
        engine.MSG_ERROR: "Tive um problema e não consegui", engine.MSG_EMPTY: "Não consegui concluir",
        engine.MSG_LIMIT: "Volto a atender amanhã", engine.MSG_HELD: "Guardei a sua mensagem e respondo",
        engine.MSG_CREDITS_BACK: "Estou de volta",
        engine.thread_expired("21:40"): "Não recebi resposta até 21:40",
    }
    for text, phrase in spoken.items():
        assert phrase in text, text
    system_wording = re.compile(r"com sucesso|Operação concluída|foi processad|Acesso restrito\. Informe|Ocorreu um erro")
    assert not any(system_wording.search(text) for text in (*fixed, *built))
