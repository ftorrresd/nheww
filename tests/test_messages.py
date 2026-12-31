"""The fixed things nheww says: the ones no model writes."""

from __future__ import annotations

import re

from nheww import conferencias, engine, reading
from nheww.reconciling import Answered
from tests.helpers import ANA, BRUNO


def test_fixed_messages_are_serious_and_carry_no_emoji_but_the_status_marks():
    fixed = [getattr(engine, name) for name in dir(engine) if name.startswith("MSG_")]
    assert len(fixed) == 19
    # The ones that are built: the notices about a thread, to who answered second, why an extrato is not compared, and what an answer to a conferência came to.
    settled = {"settled_by": "Bruno", "status": "recorded"}
    built = [
        engine.thread_expired("21:40"), engine.thread_expired("21:40", recorded=False),
        engine.answered_before("Ana", settled), engine.answered_before("Bruno", settled | {"status": "discarded"}),
        reading.NOTHING_READ, reading.NOTHING_IN_IT, reading.NO_FATURA_READ, reading.NOTHING_ON_IT, reading.CARD_REGISTERED, conferencias.JOINED, conferencias.SILENT,
        conferencias.LEFT.format("a foto", conferencias.STILL_READ), conferencias.LEFT.format("a foto", conferencias.STILL_ASKED),
        engine.answered_first(ANA, BRUNO), engine.answered_first(ANA, ANA), engine.answered_first(ANA, None),
        *(engine.answer_taken(Answered(1, *what), left) for what in (((7,),), ((7, 8),), ((), 2), ((), 0, 1)) for left in (0, 1, 2)),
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
        engine.MSG_ERROR: "Tive um problema e não consegui", engine.MSG_EMPTY: "Não consegui fazer o que você pediu",
        engine.MSG_LIMIT: "Já cheguei ao meu limite de hoje", engine.MSG_HELD: "Guardei a sua mensagem e respondo",
        engine.MSG_CREDITS_BACK: "voltei a ler",
        engine.thread_expired("21:40"): "Ninguém respondeu até 21:40",
    }
    for text, phrase in spoken.items():
        assert phrase in text, text
    system_wording = re.compile(r"com sucesso|Operação concluída|foi processad|Acesso restrito\. Informe|Ocorreu um erro|solicitação|novamente|em alguns instantes|Não foi possível|indisponível")
    assert not any(system_wording.search(text) for text in (*fixed, *built))
