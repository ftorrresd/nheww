"""Several extratos in one conferência (#81): how they come together, when it begins, what waits and what does not, and what two of them both have.
Over HTTP, as two phones would, with a scripted model and a clock that the test moves."""

from __future__ import annotations

import asyncio

from nheww.conferencias import JOINED
from tests.extratos import ofx
from tests.helpers import say, told
from tests.over_http import ana, bruno, casa, with_people  # noqa: F401 - fixtures
from tests.phones import write
from tests.pictures import receipt
from tests.test_atalho import iphone, new_code, share
from tests.test_conferencias import (
    CHEMIST,
    LUNCH,
    PAY,
    begin,
    conta,
    give,
    item,
    items,
    linked,
    page,
    tell,
)
from tests.test_deletion import delete
from tests.test_files import upload

# ruff: noqa: F811 - pytest's fixtures are imported, and then asked for by name

LUA = {"bank": "999", "org": "Banco Lua", "agency": "", "number": "777-1"}
SOL = {"bank": "888", "org": "Banco Sol", "agency": "22", "number": "4455-6"}
COFFEE = ("08", "-8.00", "Café Aurora")
BAKERY = ("09", "-12.00", "Padaria Real")


async def lua(phone, **more) -> int:
    return await conta(phone, **{"name": "Lua da Ana", "bank": "Banco Lua", "agency": "", "number": "777-1"} | more)


async def now(phone) -> dict:
    """The conferência as it is."""
    return (await item(phone))["conferencia"]


async def names(phone) -> list[str]:
    return [one["conta"] for one in (await now(phone))["extratos"]]


async def conferencias(phone) -> int:
    return sum(bool(one["conferencia"]) for one in await items(phone))


async def post(phone, path: str, status: int = 204, **json) -> None:
    answer = await phone.post(f"/api/conferencias/{path}", **({"json": json} if json else {}))
    assert answer.status_code == status, answer.text


async def sends(phone, *extratos: str | bytes, key: str, text: str = "") -> None:
    """All in one message."""
    names = []
    for n, one in enumerate(extratos, start=1):
        answer = await upload(phone, one if isinstance(one, bytes) else one.encode())
        names.append({"file": answer.json()["file"], "name": f"extrato-{n}.ofx" if isinstance(one, str) else ""})
    answer = await phone.post("/api/conversa", json={"key": f"message-{key}", "text": text, "files": names})
    assert answer.status_code == 201, answer.text


async def send_all(casa, phone, *extratos: str, key: str = "all", text: str = "") -> None:
    await sends(phone, *extratos, key=key, text=text)
    await casa.engine.idle()


# --- they come together -------------------------------------------------------------------------------


async def test_extratos_sent_together_one_after_the_other_and_by_two_people_are_one_conferencia(casa, ana, bruno):
    await conta(ana)
    await lua(ana)
    await conta(ana, name="Sol do Bruno", bank="Banco Sol", agency="22", number="4455-6", owners=[2])
    await send_all(casa, ana, ofx(LUNCH, CHEMIST), ofx(COFFEE, **LUA))
    given = await give(casa, bruno, BAKERY, key="2", **SOL)
    assert await conferencias(ana) == 1
    assert await names(ana) == ["Nubank da Ana", "Lua da Ana", "Sol do Bruno"]
    seen = await page(bruno, given)
    assert [one["conta"] for one in seen["conferencia"]["extratos"]] == await names(ana) and seen["conferencia"]["count"] == 4
    assert {one["text"]: one["conta"] for one in seen["movimentos"]}["Padaria Real"] == "Sol do Bruno"


async def test_two_people_who_send_at_the_same_moment_make_one(casa, ana, bruno):
    await conta(ana)
    await lua(ana)
    await asyncio.gather(sends(ana, ofx(LUNCH), key="1"), sends(bruno, ofx(COFFEE, **LUA), key="2"))
    await casa.engine.idle()
    assert await conferencias(ana) == 1 and sorted(await names(ana)) == ["Lua da Ana", "Nubank da Ana"]


async def test_after_it_ended_the_next_extrato_is_a_conferencia_of_its_own(casa, ana):
    await conta(ana)
    await tell(casa)
    first = await give(casa, ana, LUNCH)
    assert (await begin(casa, ana, first))["conferencia"]["step"] == "finished"
    assert (await give(casa, ana, CHEMIST, key="2"))["id"] != first["id"]


async def test_whoever_sends_one_far_from_its_item_is_told_where_it_went(casa, ana, bruno):
    await conta(ana)
    await lua(ana)
    await give(casa, ana, LUNCH)
    await give(casa, ana, PAY, key="2")
    assert JOINED not in await told(casa)  # the item is right there
    casa.llm.queue(say("Bom dia, Bruno."))
    await write(bruno, "bom dia", "3")
    await casa.engine.idle()
    await send_all(casa, bruno, ofx(COFFEE, **LUA), ofx(BAKERY, **LUA))
    assert [one["text"] for one in await items(ana)].count(JOINED) == 1


async def test_each_file_of_a_message_goes_its_own_way(casa, ana):
    await conta(ana)
    await lua(ana)
    casa.llm.queue(say("Vi a foto, Ana."))
    await sends(ana, ofx(LUNCH), ofx(COFFEE, **LUA), receipt("JPEG"), key="1")
    await casa.engine.idle()
    assert await names(ana) == ["Nubank da Ana", "Lua da Ana"] and "Vi a foto, Ana." in await told(casa)


async def test_a_fatura_of_no_known_cartao_does_not_hold_up_the_others(casa, ana):
    await conta(ana)
    await send_all(casa, ana, ofx(LUNCH), ofx(COFFEE, card=True, number="99"))
    assert await names(ana) == ["Nubank da Ana"]
    assert [one["asks"] for one in (await item(ana))["conferencia"]["readings"]] == ["new_cartao"]


# --- when it begins -----------------------------------------------------------------------------------


async def test_it_begins_ten_minutes_after_the_last_file(casa, ana, bruno):
    await conta(ana)
    await lua(ana)
    await give(casa, ana, LUNCH)
    casa.pass_time(minutes=9)
    assert await casa.tick() <= 60
    await give(casa, bruno, COFFEE, key="2", **LUA)
    casa.pass_time(minutes=9, seconds=59)
    assert await casa.tick() <= 5 and (await now(ana))["step"] == "collecting"
    casa.pass_time(seconds=1)
    await casa.tick()
    await casa.engine.idle()
    assert (await now(ana))["step"] == "asking"


async def test_also_after_a_restart(casa, ana):
    await conta(ana)
    await give(casa, ana, LUNCH)
    casa.pass_time(minutes=11)
    await casa.restart()
    await casa.tick()
    await casa.engine.idle()
    assert (await now(ana))["step"] == "asking"


async def test_what_waits_for_a_person_does_not_hold_up_the_others(casa, ana):
    """The ten minutes are over: the one whose conta nheww asks stays behind, and joins once it is said."""
    await conta(ana, name="Uma", agency="1")
    other = await conta(ana, name="Outra", agency="2")
    await lua(ana)
    await give(casa, ana, LUNCH, agency="")
    casa.pass_time(minutes=20)
    await casa.tick()
    assert (await now(ana))["step"] == "collecting"  # there is nothing to compare yet
    await give(casa, ana, COFFEE, key="2", **LUA)
    casa.pass_time(minutes=10)
    await casa.tick()
    await casa.engine.idle()
    seen = await now(ana)
    assert (seen["step"], seen["count"], [one["asks"] for one in seen["readings"]]) == ("asking", 1, ["conta"])

    await post(ana, f"files/{seen['readings'][0]['id']}/conta", answer=other)
    await casa.engine.idle()
    seen = await now(ana)
    assert (seen["step"], seen["count"], seen["readings"], await names(ana)) == ("asking", 2, [], ["Lua da Ana", "Outra"])


async def test_with_nothing_else_left_it_stays_open_for_the_one_that_waits(casa, ana):
    await conta(ana)
    await tell(casa)
    await send_all(casa, ana, ofx(LUNCH), ofx(COFFEE, **LUA))
    seen = (await begin(casa, ana, await item(ana)))["conferencia"]
    assert (seen["step"], seen["right"], [one["asks"] for one in seen["readings"]]) == ("asking", 1, ["new_conta"])
    await post(ana, f"files/{seen['readings'][0]['id']}/discard")
    await casa.engine.idle()
    assert (await now(ana))["step"] == "finished"


async def test_what_still_waits_when_a_person_ends_it_is_left_out_and_said(casa, ana):
    await conta(ana)
    await send_all(casa, ana, ofx(LUNCH), ofx(COFFEE, **LUA))
    given = await item(ana)
    await begin(casa, ana, given)
    await post(ana, f"{given['conferencia']['id']}/end", 200)
    seen = await now(ana)
    assert (seen["step"], seen["readings"]) == ("finished", [])
    assert "A conferência terminou sem extrato-2.ofx, que ainda esperava uma resposta de vocês." in await told(casa)


async def test_after_three_days_without_an_answer_so_is_one_that_never_began(casa, ana):
    await give(casa, ana, LUNCH)
    casa.pass_time(days=2, hours=23)
    await casa.tick()
    assert await item(ana) is not None
    casa.pass_time(hours=1)
    await casa.tick()
    assert await item(ana) is None and "Ninguém respondeu em três dias" in await told(casa)


# --- one that joins later -----------------------------------------------------------------------------


async def test_one_that_arrives_while_questions_are_open_joins_and_what_was_answered_stays(casa, ana, bruno):
    await conta(ana)
    await lua(ana)
    given = await give(casa, ana, LUNCH, CHEMIST)
    seen = (await begin(casa, ana, given))["conferencia"]
    first = seen["asks"]
    assert (seen["asks_number"], seen["asks_of"]) == (1, 2)
    joined = await give(casa, bruno, ("02", "-8.00", "Café Aurora"), key="2", **LUA)
    after = joined["conferencia"]
    assert joined["id"] == given["id"] and after["step"] == "asking"
    # It is of an earlier day, and is asked after the ones that were there.
    assert (after["asks_number"], after["asks_of"], after["asks"]) == (1, 3, first)


async def test_one_that_arrives_while_it_compares_joins(casa, ana):
    await conta(ana)
    await lua(ana)
    given = await give(casa, ana, *[(f"{n % 28 + 1:02}", f"-{n}.10", f"Compra - LOJA {n}") for n in range(1, 121)])
    assert (await ana.post(f"/api/conferencias/{given['conferencia']['id']}/begin")).status_code == 200
    await sends(ana, ofx(COFFEE, **LUA), key="2")
    await casa.engine.idle()
    seen = await now(ana)
    assert (seen["step"], seen["count"], await conferencias(ana)) == ("asking", 121, 1)


# --- a conta that is not registered -------------------------------------------------------------------


async def test_the_form_of_a_new_conta_comes_filled_in(casa, ana):
    given = await give(casa, ana, LUNCH, kind="SAVINGS")
    [file] = given["conferencia"]["readings"]
    assert (file["asks"], file["called"], file["read"], file["working"]) == ("new_conta", "Nubank, final 5678", True, False)
    assert "1234567" not in (await ana.get("/api/conversa")).text  # no device keeps the number
    answer = await ana.get(f"/api/conferencias/files/{file['id']}/proposed")
    assert answer.json() == {
        "file": "extrato.ofx",
        "conta": {"name": "Nubank", "bank": "Nubank", "agency": "1", "number": "1234567-8", "kind": "savings", "owners": [], "holders": []},
        "cartao": None,
    }
    new = answer.json()["conta"] | {"name": "Nubank da Ana", "owners": [1], "extrato": file["id"]}
    assert (await ana.post("/api/contas", json=new)).status_code == 200
    seen = await now(ana)
    assert (await names(ana), seen["readings"], seen["count"]) == (["Nubank da Ana"], [], 1)
    assert (await ana.post("/api/contas", json=new | {"name": "Outra", "number": "1"})).status_code == 409  # it was confirmed already
    assert len((await ana.get("/api/contas")).json()["contas"]) == 1


async def test_its_whole_number_goes_from_its_movimentos_when_it_is_registered(casa, ana):
    """Until then nobody knew that it was one."""
    given = await give(casa, ana, ("05", "-45.00", "PIX DE 22 4455667 SABOR MINEIRO"), agency="22", number="445566-7")
    file = given["conferencia"]["readings"][0]["id"]
    new = {"name": "Sol", "bank": "Nubank", "agency": "22", "number": "445566-7", "kind": "checking", "owners": [1], "holders": [], "extrato": file}
    assert (await ana.post("/api/contas", json=new)).status_code == 200
    assert [one["text"] for one in (await page(ana, given))["movimentos"]] == ["PIX DE ••• •••5667 SABOR MINEIRO"]


async def test_the_others_go_on_while_nobody_confirms_it(casa, ana):
    await conta(ana)
    await send_all(casa, ana, ofx(LUNCH), ofx(COFFEE, **LUA), ofx(BAKERY, **LUA))
    seen = (await begin(casa, ana, await item(ana)))["conferencia"]
    assert (seen["step"], len(seen["readings"])) == ("asking", 2)
    assert casa.db.value("SELECT text FROM messages WHERE id = ?1", (await item(ana))["id"]).endswith("Faltam 2 arquivos.")
    file = seen["readings"][0]["id"]
    new = {"name": "Lua", "bank": "Banco Lua", "agency": "", "number": "777-1", "kind": "checking", "owners": [1], "holders": [], "extrato": file}
    assert (await ana.post("/api/contas", json=new)).status_code == 200
    await casa.engine.idle()
    assert ((await now(ana))["readings"], await names(ana)) == ([], ["Nubank da Ana", "Lua", "Lua"])  # both of that conta


async def test_a_conta_registered_on_its_own_page_is_found_too(casa, ana):
    await give(casa, ana, LUNCH)
    await conta(ana)
    assert await names(ana) == ["Nubank da Ana"]


async def test_it_may_be_a_conta_that_was_registered_in_another_way(casa, ana):
    there = await conta(ana, number="99-9")
    [file] = (await give(casa, ana, LUNCH))["conferencia"]["readings"]
    assert (file["asks"], [one["name"] for one in file["contas"]]) == ("new_conta", ["Nubank da Ana"])
    await post(ana, f"files/{file['id']}/conta", answer=there)
    assert await names(ana) == ["Nubank da Ana"]


async def test_the_cartao_of_a_fatura_is_proposed_in_the_same_way(casa, ana):
    pays = await conta(ana)
    [file] = (await give(casa, ana, LUNCH, card=True, number="5555********1234"))["conferencia"]["readings"]
    assert (file["asks"], file["called"]) == ("new_cartao", "Nubank, final 1234")
    says = (await ana.get(f"/api/conferencias/files/{file['id']}/proposed")).json()["cartao"]
    assert says == {"name": "Nubank", "conta": pays, "digits": "1234", "person": None, "closes": None, "due": None}
    new = {"name": "Nubank", "conta": pays, "digits": [{"digits": "1234", "use": "holder", "person": 1}], "closes": 1, "due": 8, "extrato": file["id"]}
    assert (await ana.post("/api/cartoes", json=new)).status_code == 200
    [extrato] = (await item(ana))["conferencia"]["extratos"]
    assert (extrato["conta"], extrato["count"], extrato["fatura"]["unknown"]) == ("Nubank", 1, [])


# --- one is taken out ---------------------------------------------------------------------------------


async def test_a_person_takes_one_out_before_it_is_compared_and_not_after(casa, ana, bruno):
    await conta(ana)
    await lua(ana)
    await send_all(casa, ana, ofx(LUNCH), ofx(COFFEE, **LUA))
    first, second = (await now(ana))["extratos"]
    await post(bruno, f"extratos/{first['id']}/discard")
    assert await names(ana) == ["Lua da Ana"]
    await begin(casa, ana, await item(ana))
    await post(ana, f"extratos/{second['id']}/discard", 409)
    await post(ana, f"extratos/{first['id']}/discard", 404)


async def test_with_the_last_one_the_conferencia_goes(casa, ana, bruno):
    await conta(ana)
    [extrato] = (await give(casa, ana, LUNCH))["conferencia"]["extratos"]
    await post(bruno, f"extratos/{extrato['id']}/discard")
    assert await item(ana) is None and "Bruno descartou esta conferência." in await told(casa)


async def test_a_message_that_is_deleted_takes_only_its_own_extratos(casa, ana, bruno):
    await conta(ana)
    await lua(ana)
    await give(casa, ana, LUNCH)
    await give(casa, bruno, COFFEE, key="2", **LUA)
    [mine] = [one for one in await items(ana) if one["files"] and (one["author"] or {}).get("name") == "Ana"]
    assert (await delete(ana, mine["id"])).status_code == 200
    assert await names(bruno) == ["Lua da Ana"]


# --- a sum that is wrong ------------------------------------------------------------------------------


async def test_one_with_a_wrong_sum_stays_apart_until_somebody_says_to_go_on(casa, ana):
    await conta(ana)
    await lua(ana)
    wrong = ofx(("01", "800.00", "SALDO ANTERIOR"), LUNCH, closing=700)
    await send_all(casa, ana, wrong, ofx(COFFEE, **LUA))
    seen = (await begin(casa, ana, await item(ana)))["conferencia"]
    assert (seen["step"], seen["count"], [one["held"] for one in seen["extratos"]]) == ("asking", 1, [True, False])
    await post(ana, f"extratos/{seen['extratos'][0]['id']}/go-on")
    await casa.engine.idle()
    seen = await now(ana)
    assert (seen["step"], seen["count"], [one["held"] for one in seen["extratos"]]) == ("asking", 2, [False, False])


# --- what two of them both have -----------------------------------------------------------------------


async def test_the_same_extrato_again_adds_nothing(casa, ana, bruno):
    await conta(ana)
    await send_all(casa, ana, ofx(LUNCH, CHEMIST), ofx(CHEMIST, LUNCH))
    seen = (await begin(casa, ana, await item(ana)))["conferencia"]
    assert (seen["count"], [one["new"] for one in seen["extratos"]], seen["asks_of"]) == (2, [2, 0], 2)
    again = (await give(casa, bruno, LUNCH, CHEMIST, key="2"))["conferencia"]
    assert (again["count"], again["asks_of"], again["asks_number"]) == (2, 2, 1)


async def test_three_that_overlap_have_as_many_as_the_one_with_the_most(casa, ana):
    """Two equal coffees on a day stay two. The third was drunk after the first file was made."""
    await conta(ana)
    noon = ofx(LUNCH, COFFEE, COFFEE, last="20261108")
    evening = ofx(COFFEE, COFFEE, COFFEE, BAKERY, first="20261108", last="20261109")
    whole = ofx(LUNCH, COFFEE, COFFEE, COFFEE, BAKERY, CHEMIST)
    await send_all(casa, ana, noon, evening, whole)
    assert [one["new"] for one in (await now(ana))["extratos"]] == [3, 2, 1]
    seen = await begin(casa, ana, await item(ana))
    assert sorted(one["amount"] for one in seen["movimentos"]) == ["12,00", "32,90", "45,00", "8,00", "8,00", "8,00"]


async def test_days_that_overlap_with_an_earlier_conferencia_add_only_what_is_new(casa, ana):
    await conta(ana)
    number = await tell(casa)
    assert (await begin(casa, ana, await give(casa, ana, LUNCH, last="20261105")))["conferencia"]["step"] == "finished"
    seen = await begin(casa, ana, await give(casa, ana, LUNCH, LUNCH, CHEMIST, key="2"))
    assert seen["conferencia"]["count"] == 3
    assert [one["entry"] and one["entry"]["number"] for one in seen["movimentos"]].count(number) == 1


async def test_one_that_somebody_excluded_does_not_come_back(casa, ana):
    await conta(ana)
    lunch = await tell(casa)
    await begin(casa, ana, await give(casa, ana, LUNCH, last="20261105"))
    entry = (await ana.get(f"/api/entries/{lunch}")).json()["entry"]
    gone = await ana.post(f"/api/entries/{lunch}/exclude", json={"revision": entry["revision"]})
    assert gone.status_code == 200, gone.text
    await send_all(casa, ana, ofx(LUNCH), ofx(LUNCH, last="20261115"))
    seen = await begin(casa, ana, await item(ana))
    assert (seen["conferencia"]["step"], seen["conferencia"]["asks"]) == ("finished", None)
    entries = (await ana.get("/api/painel?month=2026-11")).json()["entries"]
    assert entries == 0


# --- up to which day a conta was checked --------------------------------------------------------------


async def checked(phone) -> list[str | None]:
    return [one["checked_until"] for one in (await phone.get("/api/painel?month=2026-12")).json()["contas"]]


async def test_each_conta_says_up_to_which_day_it_was_checked(casa, ana):
    await conta(ana)
    await lua(ana)
    await tell(casa)
    given = await give(casa, ana, LUNCH, last="20261110")
    assert await checked(ana) == [None, None]  # not before it is compared
    await begin(casa, ana, given)
    assert await checked(ana) == ["2026-11-10", None]
    hole = await give(casa, ana, ("20", "-1.00", "Café"), first="20261115", last="20261130", key="2")
    await begin(casa, ana, hole)
    await post(ana, f"{hole['conferencia']['id']}/end", 200)
    assert await checked(ana) == ["2026-11-10", None]  # four days are missing
    between = await give(casa, ana, BAKERY, first="20261108", last="20261114", key="3")
    await begin(casa, ana, between)
    await post(ana, f"{between['conferencia']['id']}/end", 200)
    assert await checked(ana) == ["2026-11-30", None]
    await post(ana, f"{between['conferencia']['id']}/undo", 200)
    assert await checked(ana) == ["2026-11-10", None]


async def test_the_day_on_which_the_file_was_made_is_not_whole(casa, ana):
    """It is noon of 1 December."""
    await conta(ana)
    await tell(casa)
    await begin(casa, ana, await give(casa, ana, LUNCH, last="20261201"))
    assert await checked(ana) == ["2026-11-30"]


# --- undoing ------------------------------------------------------------------------------------------


async def test_undoing_takes_all_of_them_back_together(casa, ana, bruno):
    await conta(ana)
    await lua(ana)
    lunch = await tell(casa)
    before = await give(casa, ana, LUNCH, last="20261105")
    await begin(casa, ana, before)
    coffee = await tell(casa, day="2026-11-08", amount="8", party="Café Aurora")
    await send_all(casa, ana, ofx(LUNCH, CHEMIST), ofx(COFFEE, **LUA))
    given = await item(ana)
    assert linked(await begin(casa, ana, given)) == {"SABOR MINEIRO": lunch, "FARMACIA BOA HORA": None, "Café Aurora": coffee}
    await post(bruno, f"{given['conferencia']['id']}/undo", 200)
    assert (await ana.get(f"/api/entries/{coffee}")).json()["conta"] is None
    assert linked(await page(ana, before)) == {"SABOR MINEIRO": lunch}  # the earlier one stays
    assert (await ana.get(f"/api/entries/{lunch}")).json()["conta"] == "Nubank da Ana"


# --- through an atalho --------------------------------------------------------------------------------


async def test_several_through_an_atalho_are_one_notification(casa):
    ana, hers = await casa.notified_phone("Ana")
    atalho = iphone(casa, await new_code(ana))
    await conta(ana)
    await lua(ana)
    for extrato in (ofx(LUNCH), ofx(COFFEE, **LUA)):
        assert (await share(atalho, extrato.encode())).text == "Recebido"
        await casa.notify()
    assert await conferencias(ana) == 1 and await names(ana) == ["Nubank da Ana", "Lua da Ana"]
    assert len({one["tag"] for one in hers.got}) == 1 and [one["quiet"] for one in hers.got] == [False, True]
    assert hers.got[-1]["place"] == (await item(ana))["id"]


async def test_one_that_was_taken_out_can_be_shared_again(casa):
    """The same file through an atalho is a repetition, but not when nothing came of it."""
    ana, _ = await casa.notified_phone("Ana")
    atalho = iphone(casa, await new_code(ana))
    await conta(ana)
    await lua(ana)
    for extrato in (ofx(LUNCH), ofx(COFFEE, **LUA)):
        await share(atalho, extrato.encode())
        await casa.engine.idle()
    [_, second] = (await now(ana))["extratos"]
    await post(ana, f"extratos/{second['id']}/discard")
    await share(atalho, ofx(COFFEE, **LUA).encode())
    await casa.engine.idle()
    assert await names(ana) == ["Nubank da Ana", "Lua da Ana"]


async def test_undoing_while_some_still_wait_leaves_nobody_asked(casa, ana):
    await conta(ana)
    await lua(ana)
    await tell(casa)
    wrong = ofx(("01", "800.00", "SALDO ANTERIOR"), COFFEE, closing=700, **LUA)
    await send_all(casa, ana, ofx(LUNCH), wrong, ofx(BAKERY, **SOL))
    given = await item(ana)
    assert (await begin(casa, ana, given))["conferencia"]["step"] == "asking"
    await post(ana, f"{given['conferencia']['id']}/undo", 200)
    seen = await now(ana)
    assert (seen["step"], seen["readings"], [one["held"] for one in seen["extratos"]]) == ("finished", [], [False, False])
    assert await checked(ana) == [None, None]
    await give(casa, ana, LUNCH, key="2")
    assert await conferencias(ana) == 2  # what is undone is not joined


async def test_the_day_on_which_an_extrato_was_made_can_have_more_in_a_later_one(casa, ana):
    """The file of noon had one coffee. The evening's has two, and only one of them is new."""
    await conta(ana)
    coffee = ("20261201", "-8.00", "Café Aurora")
    await tell(casa, day="2026-12-01", amount="8", party="Café Aurora")
    assert (await begin(casa, ana, await give(casa, ana, coffee, last="20261201")))["conferencia"]["step"] == "finished"
    seen = await begin(casa, ana, await give(casa, ana, coffee, coffee, first="20261201", last="20261201", key="2"))
    assert [one["came"] for one in seen["movimentos"]] == ["right", "added"]


async def test_the_words_with_several_files_are_about_all_of_them(casa, ana):
    await conta(ana)
    await lua(ana)
    casa.llm.recognised = [{"is": "extrato", "leaves_out": True}, {"is": "extrato", "leaves_out": True}]
    casa.llm.leaves = ["2", "2"]
    blue = ("10", "-20.00", "LOJA AZUL")
    await send_all(casa, ana, ofx(LUNCH, blue), ofx(COFFEE, blue, **LUA), text="ignora as compras da Loja Azul")
    left = [(one["conta"], one["left_out"]) for one in (await page(ana, await item(ana)))["movimentos"] if one["text"] == "LOJA AZUL"]
    assert left == [("Nubank da Ana", True), ("Lua da Ana", True)]


# --- the yields of a month ----------------------------------------------------------------------------


async def yields(phone) -> list[tuple[str, str]]:
    seen = await page(phone, await item(phone))
    there = {one["entry"]["number"]: one["entry"] for one in seen["movimentos"] if one["adds_up"]}
    return sorted((one["amount"], one["counterparty"]) for one in there.values())


FIRST, SECOND, THIRD = ("03", "1.10", "RENDIMENTOS"), ("10", "2.20", "RENDIMENTOS"), ("20", "3.30", "RENDIMENTOS")


async def test_two_that_overlap_in_a_month_add_each_yield_once(casa, ana):
    await conta(ana)
    await send_all(casa, ana, ofx(FIRST, SECOND, last="20261115"), ofx(SECOND, THIRD, first="20261108"))
    seen = (await begin(casa, ana, await item(ana)))["conferencia"]
    assert (await yields(ana), seen["count"], seen["added"]) == ([("6,60", "Nubank")], 3, 1)
    last = ofx(THIRD, ("25", "4.40", "RENDIMENTOS"), first="20261118")
    await send_all(casa, ana, last, key="2")  # that conferência ended
    await begin(casa, ana, await item(ana))
    assert await yields(ana) == [("11,00", "Nubank")]


async def test_one_that_joins_adds_its_yields_to_the_same_lancamento(casa, ana):
    await conta(ana)
    await give(casa, ana, FIRST, SECOND, LUNCH, last="20261115")
    assert (await begin(casa, ana, await item(ana)))["conferencia"]["step"] == "asking"
    seen = (await give(casa, ana, SECOND, THIRD, first="20261108", key="2"))["conferencia"]
    assert (await yields(ana), seen["added"], await conferencias(ana)) == ([("6,60", "Nubank")], 1, 1)
    await post(ana, f"{seen['id']}/undo", 200)
    assert (await ana.get("/api/painel?month=2026-11")).json()["entries"] == 0


async def test_two_contas_have_a_lancamento_of_yields_each(casa, ana):
    await conta(ana)
    await lua(ana)
    await send_all(casa, ana, ofx(FIRST, SECOND), ofx(FIRST, THIRD, **LUA))
    seen = (await begin(casa, ana, await item(ana)))["conferencia"]
    assert (await yields(ana), seen["added"]) == ([("3,30", "Nubank"), ("4,40", "Banco Lua")], 2)
