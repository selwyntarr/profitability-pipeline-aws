import subprocess
from types import SimpleNamespace

import pytest

import demo
from test_dashboard_api import SHOP, FakeDdb, FakeS3, FakeTable, product, result, run

OLD, NEW = "2026-01-01T00:00:00+00:00", "2026-01-02T00:00:00+00:00"
LIST = "email/2026-01-01/offers_101010.csv"


class Table(FakeTable):
    def batch_writer(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *error):
        pass


class Storage(FakeS3):
    def get_paginator(self, name):
        return self

    def paginate(self, Bucket):
        return [{"Contents": [{"Key": key} for key in self]}]

    def delete_objects(self, Bucket, Delete):
        assert 1 <= len(Delete["Objects"]) <= 1000
        for item in Delete["Objects"]:
            del self[item["Key"]]

    def upload_file(self, path, bucket, key):
        self[key] = "new catalogue"


class Demo(SimpleNamespace):
    """A running demo with one scored product and one answered review."""

    def __init__(self, monkeypatch, tmp_path):
        self.tables = FakeDdb(
            products=Table("product_id", [product(1, ingested_at=OLD)]),
            profitability=Table("product_id", [
                result(1, "BUY", outcome="matched", shop_product=SHOP, scored_at=NEW)]),
            runs=Table("run_id", [run(LIST, 1, 2)]),
            decisions=Table("product_id", [{"product_id": "Acme#1", "decision": "same", "decided_at": OLD}]))
        self.s3 = Storage({LIST: "", "originals/email/list.xlsx": "", "rejected/email.jsonl": "",
                           "originals/emails/a.json": "", demo.CATALOGUE_KEY: "old catalogue"})
        self.purged, self.emptied, self.queued, self.sleeps, self.on_sleep = [], [], {"ingest-dlq": 0}, 0, None
        catalogue = tmp_path / "shop_catalogue.csv"
        catalogue.write_text("shop_id\n")
        monkeypatch.setattr(demo, "CATALOGUE", str(catalogue))
        monkeypatch.setattr(demo.dashboard, "ddb", self.tables)
        monkeypatch.setattr(demo.dashboard, "s3", self.s3)
        monkeypatch.setattr(demo.dashboard, "_cache", {})
        monkeypatch.setattr(demo.redrive, "left", lambda: self.queued)
        monkeypatch.setattr(demo.redrive, "sqs", SimpleNamespace(
            get_queue_url=lambda QueueName: {"QueueUrl": QueueName},
            purge_queue=lambda QueueUrl: self.purged.append(QueueUrl)))
        monkeypatch.setattr(demo.requests, "delete", lambda url, timeout: self.emptied.append(url)
                            or SimpleNamespace(raise_for_status=lambda: None))
        self.now = 0.0
        monkeypatch.setattr(demo, "time", SimpleNamespace(time=lambda: self.now, sleep=self.sleep))

    def sleep(self, seconds):
        self.now += seconds
        self.sleeps += 1
        if self.on_sleep:
            self.on_sleep()


@pytest.fixture
def running(monkeypatch, tmp_path):
    return Demo(monkeypatch, tmp_path)


@pytest.fixture
def ports(monkeypatch):
    ports = {"profit-localstack": "0.0.0.0:4566\n[::]:4566\n", "profit-mailpit": "127.0.0.1:8025\n"}
    monkeypatch.setattr(subprocess, "run", lambda command, **kwargs: SimpleNamespace(
        stdout=ports.get(command[2], "")))
    for name in ("LOCALSTACK_URL", "AWS_ENDPOINT_URL"):
        monkeypatch.delenv(name, raising=False)
    return ports


def test_this_projects_own_containers_are_accepted(ports):
    demo.check_local()


@pytest.mark.parametrize("name", ["LOCALSTACK_URL", "AWS_ENDPOINT_URL"])
@pytest.mark.parametrize("url", [
    "https://dynamodb.eu-west-2.amazonaws.com", "http://10.0.0.5:4566", "http://localhost.example.com:4566",
    "http://localhost@example.com:4566", "localhost:4566"])
@pytest.mark.parametrize("step", ["clear", "wait"])
def test_an_endpoint_that_is_not_local_is_refused(ports, running, monkeypatch, name, url, step):
    monkeypatch.setenv(name, url)
    monkeypatch.setattr("sys.argv", ["demo.py", step])
    with pytest.raises(SystemExit, match="isn't on this computer. Nothing was changed"):
        demo.main()
    assert len(running.s3) == 5 and running.tables["products"].items and not running.purged


@pytest.mark.parametrize("container", ["profit-localstack", "profit-mailpit"])
@pytest.mark.parametrize("published", ["", "0.0.0.0:14566\n"])
def test_another_projects_container_on_the_port_is_refused(ports, container, published):
    ports[container] = published
    with pytest.raises(SystemExit, match=f"isn't this project's {container} container"):
        demo.check_local()


def test_clear_removes_everything_and_restores_the_catalogue(running):
    demo.clear()
    assert running.s3 == {demo.CATALOGUE_KEY: "new catalogue"}
    assert [table.items for table in running.tables.values()] == [{}, {}, {}, {}]
    assert running.purged == ["ingest-dlq", "profitability-dlq"]
    assert running.emptied == ["http://localhost:8025/api/v1/messages"]


@pytest.mark.parametrize("stored", [0, 1000, 2001])
def test_clear_works_with_any_number_of_files(running, stored):
    running.s3.clear()
    running.s3.update({demo.CATALOGUE_KEY: "", **{f"originals/{n}": "" for n in range(stored)}})
    demo.clear()
    assert list(running.s3) == [demo.CATALOGUE_KEY]


def test_clear_changes_nothing_without_a_catalogue_to_restore(running, monkeypatch):
    monkeypatch.setattr(demo, "CATALOGUE", "/missing.csv")
    with pytest.raises(SystemExit, match="Nothing was changed"):
        demo.clear()
    assert len(running.s3) == 5


def test_clear_waits_for_a_list_that_ingest_is_still_reading(running):
    late = "api/2026-01-02/products_101010_0000.csv"
    running.s3[late] = ""
    running.on_sleep = lambda: running.tables["runs"].put_item(run(late, 1, 0))
    demo.clear()
    assert running.sleeps == 1
    assert running.tables["runs"].items == {}


def test_clear_keeps_the_run_of_a_list_that_arrives_while_it_works(running, monkeypatch):
    late = "api/2026-01-02/products_101010_0000.csv"
    stored_keys = demo.stored_keys

    def poll_lands_afterwards():
        keys = stored_keys()
        running.s3[late] = ""
        running.tables["runs"].put_item(run(late, 1, 0))
        return keys

    monkeypatch.setattr(demo, "stored_keys", poll_lands_afterwards)
    demo.clear()
    assert late in running.s3
    assert [r["key"] for r in running.tables["runs"].items.values()] == [late]


def test_clear_gives_up_on_a_list_that_was_never_read(running, capsys):
    running.s3["email/broken.csv"] = ""
    demo.clear()
    assert running.now > demo.READING_S
    assert list(running.s3) == [demo.CATALOGUE_KEY]
    assert "Clearing 1 lists that ingest never finished" in capsys.readouterr().out


def test_wait_prints_the_totals_when_everything_is_scored(running, capsys):
    running.tables["decisions"].items.clear()
    demo.wait()
    printed = capsys.readouterr().out
    assert running.sleeps == 0
    assert "3 rows sent: 1 products and 2 rejected rows" in printed
    assert "    1  BUY" in printed
    assert "The demo is ready" in printed


def put(running, table, item):
    return lambda: running.tables[table].put_item(item)


@pytest.mark.parametrize("change, finish", [
    (lambda d: d.s3.update({"api/new.csv": ""}), lambda d: put(d, "runs", run("api/new.csv", 1, 0))()),
    (lambda d: put(d, "products", product(2, ingested_at=OLD))(),
     lambda d: put(d, "profitability", result(2, outcome="matched", shop_product=SHOP, scored_at=NEW))()),
    (lambda d: put(d, "products", product(1, ingested_at="2026-01-03T00:00:00+00:00"))(),
     lambda d: put(d, "profitability", result(
         1, outcome="matched", shop_product=SHOP, scored_at="2026-01-03T00:00:00+00:00"))()),
], ids=["a list not read yet", "a product with no result", "a result older than its product"])
def test_wait_keeps_waiting(running, capsys, change, finish):
    change(running)
    running.on_sleep = lambda: finish(running) if running.sleeps == 3 else None
    demo.wait()
    assert running.sleeps == 3
    assert "The demo is ready" in capsys.readouterr().out


def test_wait_drops_a_late_result_whose_product_was_cleared(running):
    put(running, "profitability", result(9))()
    demo.wait()
    assert list(running.tables["profitability"].items) == ["Acme#1"]


def test_wait_fails_when_the_products_are_never_scored(running):
    put(running, "products", product(2, ingested_at=OLD))()
    running.queued = {"ingest-dlq": 1, "profitability-dlq": 3}
    with pytest.raises(SystemExit, match="(?s)NOT ready.*0 lists to read and 1 products.*4 failed messages"):
        demo.wait()


def test_wait_does_not_say_ready_with_failed_messages_or_no_data(running, capsys):
    running.queued = {"ingest-dlq": 1}
    with pytest.raises(SystemExit, match="1 failed messages are in the queues"):
        demo.wait()
    running.s3.clear()
    for table in running.tables.values():
        table.items.clear()
    with pytest.raises(SystemExit, match="NOT ready. No supplier has sent anything"):
        demo.wait()
    assert "The demo is ready" not in capsys.readouterr().out


def test_wait_says_when_the_scan_could_not_be_read(running, capsys):
    running.s3["originals/emails/b.waiting.json"] = ""
    demo.wait()
    assert "The scanned list is missing" in capsys.readouterr().out
