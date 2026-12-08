from __future__ import annotations

import pytest

from vortis.tools.shopping_list import ShoppingList, ShoppingListTool, item_key


@pytest.fixture
def store(tmp_path):
    return ShoppingList(tmp_path / "list.json", clock=lambda: 1000.0)


def test_item_key_ignores_case_and_spacing():
    assert item_key("  Olive   Oil ") == item_key("olive oil")


def test_adding_twice_sums_quantities(store):
    store.add("Milk", 1, "l")
    item = store.add("milk ", 2, "l")
    assert item["qty"] == 3
    assert len(store.items()) == 1


def test_unit_mismatch_is_rejected(store):
    store.add("Flour", 1, "kg")
    with pytest.raises(ValueError):
        store.add("flour", 2, "g")


def test_bought_records_spend(store):
    store.add("Bread")
    store.bought("bread", 1.5)
    assert store.items() == []
    assert store.spend() == 1.5


def test_bought_unknown_item(store):
    with pytest.raises(KeyError):
        store.bought("nothing")


def test_corrupt_file_reads_as_empty(tmp_path):
    path = tmp_path / "list.json"
    path.write_text("{not json", encoding="utf-8")
    assert ShoppingList(path).items() == []


def test_tool_round_trip(store):
    tool = ShoppingListTool(store=store)
    assert tool.execute(action="add", item="Eggs", quantity=12).success
    assert "Eggs (12)" in tool.execute(action="list").content
    assert tool.execute(action="bought", item="eggs", price=3).success
    assert tool.execute(action="list").content == "The shopping list is empty."
    assert not tool.execute(action="remove", item="eggs").success
    assert not tool.execute(action="add", item=" ").success
    assert not tool.execute(action="fly").success
