import random
from datetime import UTC, datetime

from fastavro import parse_schema, schemaless_reader, schemaless_writer

from stream.contracts import ORDERS
from stream.simulator.demand import orders_per_hour, poisson
from stream.simulator.menus import SEOULBIRD_MENU, Branch
from stream.simulator.orders import make_order

BRANCH = Branch("seoulbird", "00000000-0000-4000-8000-000000000001", "Camden", 1.0)
FRIDAY_LUNCH = datetime(2026, 12, 4, 12, 30, tzinfo=UTC)  # London = UTC in winter


def test_closed_outside_opening_hours():
    assert orders_per_hour(datetime(2026, 12, 4, 3, 0, tzinfo=UTC)) == 0


def test_lunch_peak_beats_mid_afternoon_and_friday_beats_monday():
    assert orders_per_hour(FRIDAY_LUNCH) > orders_per_hour(FRIDAY_LUNCH.replace(hour=15))
    monday_lunch = datetime(2026, 11, 30, 12, 30, tzinfo=UTC)
    assert orders_per_hour(FRIDAY_LUNCH) > orders_per_hour(monday_lunch)


def test_poisson_mean_is_close_to_lambda():
    rng = random.Random(1)
    draws = [poisson(rng, 0.4) for _ in range(20_000)]
    assert abs(sum(draws) / len(draws) - 0.4) < 0.02


def test_order_total_matches_its_lines():
    order = make_order(random.Random(7), BRANCH, SEOULBIRD_MENU, FRIDAY_LUNCH)
    assert order["total_pence"] == sum(
        i["quantity"] * i["unit_price_pence"] for i in order["items"]
    )
    assert len({i["menu_item_id"] for i in order["items"]}) == len(order["items"])


def test_same_seed_gives_same_orders():
    a = make_order(random.Random(3), BRANCH, SEOULBIRD_MENU, FRIDAY_LUNCH)
    b = make_order(random.Random(3), BRANCH, SEOULBIRD_MENU, FRIDAY_LUNCH)
    assert a == b


def test_order_round_trips_through_its_avro_schema():
    import io
    import json

    schema = parse_schema(json.loads(ORDERS.schema))
    order = make_order(random.Random(5), BRANCH, SEOULBIRD_MENU, FRIDAY_LUNCH)
    buf = io.BytesIO()
    schemaless_writer(buf, schema, order)
    buf.seek(0)
    decoded = schemaless_reader(buf, schema)
    assert str(decoded["order_id"]) == order["order_id"]
    assert decoded["placed_at"] == FRIDAY_LUNCH
    assert decoded["total_pence"] == order["total_pence"]
