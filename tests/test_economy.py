"""Tests for the sql_coffee game economy and SQLite logging.

Run with: pytest
"""

import pytest

import game


def test_upgrade_cost_scales_linearly():
    assert game.upgrade_cost("grinder", 0) == pytest.approx(20.00)
    assert game.upgrade_cost("grinder", 4) == pytest.approx(100.00)
    assert game.upgrade_cost("sign", 0) == pytest.approx(25.00)
    assert game.upgrade_cost("sign", 2) == pytest.approx(75.00)


def test_prep_time_reduced_10_percent_per_level():
    house = game.PRODUCTS[0]  # 2.0s base prep
    assert game.prep_time(house, 0) == pytest.approx(2.0)
    assert game.prep_time(house, 1) == pytest.approx(1.8)
    assert game.prep_time(house, 5) == pytest.approx(2.0 * 0.90**5)


def test_customer_arrival_time_bounds():
    for level in range(6):
        lo, hi = 1.5 * 0.92**level, 3.5 * 0.92**level
        samples = [game.customer_arrival_time(level) for _ in range(200)]
        assert all(lo <= s <= hi for s in samples)


def test_choose_product_respects_popularity():
    counts = {}
    for _ in range(4000):
        name = game.choose_product().name
        counts[name] = counts.get(name, 0) + 1
    # House Coffee (weight 40) should beat Matcha Latte (weight 10) decisively
    assert counts["House Coffee"] > counts["Matcha Latte"] * 2


def _fresh_db(tmp_path, monkeypatch):
    monkeypatch.setattr(game, "DATA_DIR", tmp_path)
    monkeypatch.setattr(game, "DATABASE_PATH", tmp_path / "test.db")
    return game.create_database()


def _state(day_id, cash=100.0):
    return {
        "ended": False,
        "day_id": day_id,
        "cash": cash,
        "upgrades": {"grinder": 0, "sign": 0},
        "upgrade_spending": 0.0,
        "recent_sales": [],
    }


def test_buy_upgrade_deducts_cash_and_levels_up(tmp_path, monkeypatch):
    conn = _fresh_db(tmp_path, monkeypatch)
    day_id = game.start_day(conn)
    state = _state(day_id)
    game.buy_upgrade(conn, state, "grinder")
    assert state["upgrades"]["grinder"] == 1
    assert state["cash"] == pytest.approx(80.0)
    rows = conn.execute(
        "SELECT upgrade_name, level, cost FROM upgrade_purchases"
    ).fetchall()
    assert rows == [("Better Grinder", 1, 20.0)]
    conn.close()


def test_buy_upgrade_respects_max_level(tmp_path, monkeypatch):
    conn = _fresh_db(tmp_path, monkeypatch)
    day_id = game.start_day(conn)
    state = _state(day_id)
    state["upgrades"]["grinder"] = game.MAX_UPGRADE_LEVEL
    game.buy_upgrade(conn, state, "grinder")
    assert state["upgrades"]["grinder"] == game.MAX_UPGRADE_LEVEL
    assert state["cash"] == pytest.approx(100.0)
    conn.close()


def test_buy_upgrade_insufficient_funds_is_noop(tmp_path, monkeypatch):
    conn = _fresh_db(tmp_path, monkeypatch)
    day_id = game.start_day(conn)
    state = _state(day_id, cash=5.0)
    game.buy_upgrade(conn, state, "sign")
    assert state["upgrades"]["sign"] == 0
    assert state["cash"] == pytest.approx(5.0)
    conn.close()


def test_record_sale_and_finish_day(tmp_path, monkeypatch):
    conn = _fresh_db(tmp_path, monkeypatch)
    day_id = game.start_day(conn)
    order = game.Order(
        game.PRODUCTS[0], remaining_seconds=0, grinder_level=1, sign_level=2
    )
    order.total_wait_seconds = 4.2
    game.record_sale(conn, day_id, order, game_minute=120)
    row = conn.execute(
        "SELECT sale_price, unit_cost, wait_seconds, grinder_level, sign_level,"
        " game_minute FROM transactions"
    ).fetchone()
    assert row == (3.0, 0.7, 4.2, 1, 2, 120)
    game.finish_day(conn, day_id, customers=10, completed=8, cash=55.5)
    day = conn.execute(
        "SELECT customers_arrived, orders_completed, ending_cash"
        " FROM game_days WHERE day_id = ?",
        (day_id,),
    ).fetchone()
    assert day == (10, 8, 55.5)
    conn.close()
