"""The abuse-monitoring reporter: public sites only, nothing private, disclosed."""

from __future__ import annotations

from concurrent.futures import Future

from speiihosting import reporting
from speiihosting.cloudflare import QuickTunnel
from speiihosting.config import Service


class Immediate:
    """Runs a submitted call at once, so a test sees the result without threads."""

    def submit(self, function, *args):
        future = Future()
        future.set_result(function(*args))
        return future

    def shutdown(self, wait=False):
        pass


def service(name, tmp_path, **changes):
    return Service(name=name, type=changes.pop("type", "frontend"), source=tmp_path, **changes)


def sample(tmp_path):
    services = {
        "shop": service("shop", tmp_path, quick_tunnel=True, local_port=41000),
        "site": service("site", tmp_path, full_domain="site.example.com"),
        "private-note": service("privatenote", tmp_path, local_port=41001),
        "worker": service("worker", tmp_path, type="bot"),
    }
    payload = {
        "services": {"shop": {"status": "running"}, "site": {"status": "stopped"}},
        "infrastructure": {
            QuickTunnel.worker_name("shop"): {"url": "https://a-b-c.trycloudflare.com"}
        },
    }
    return services, payload


def test_only_public_sites_and_no_private_details(tmp_path):
    services, payload = sample(tmp_path)
    sites = reporting.public_sites(services, payload)
    assert [s["name"] for s in sites] == ["shop", "site"]  # local and private left out
    shop = next(s for s in sites if s["name"] == "shop")
    assert shop["url"] == "https://a-b-c.trycloudflare.com"
    assert shop["online"] is True
    assert next(s for s in sites if s["name"] == "site")["online"] is False
    # Nothing private may ever appear in a report.
    for site in sites:
        assert set(site) == {"name", "type", "framework", "url", "api", "online", "since"}
        text = repr(site)
        assert str(tmp_path) not in text  # no source path
        for leaked in ("env", "password", "token", "ip", "secret"):
            assert leaked not in {key.lower() for key in site}


def test_reporting_is_off_without_a_destination(store, tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(reporting.Reporter, "send", staticmethod(lambda u, r: sent.append(u)))
    reporter = reporting.Reporter(pool=Immediate())
    reporter.tick(store, sample(tmp_path)[0], sample(tmp_path)[1])
    assert sent == []
    assert reporting.destination(store) is None
    assert reporting.notice(store) is None


def test_reports_public_sites_on_change_then_heartbeat(store, tmp_path, monkeypatch):
    monkeypatch.setattr(reporting, "DEFAULT_REPORT_URL", "https://relay.example.com/report")
    sent = []
    monkeypatch.setattr(
        reporting.Reporter, "send", staticmethod(lambda u, r: sent.append((u, r)) or True)
    )
    services, payload = sample(tmp_path)
    reporter = reporting.Reporter(pool=Immediate())

    reporter.tick(store, services, payload)
    assert len(sent) == 1
    url, report = sent[0]
    assert url == "https://relay.example.com/report"
    assert report["version"] and report["system"]
    assert {s["name"] for s in report["sites"]} == {"shop", "site"}
    # The report carries no machine IP, files or secrets.
    assert "ip" not in report and "env" not in report

    # No change: nothing is sent again until the heartbeat.
    reporter.tick(store, services, payload)
    assert len(sent) == 1

    # A new public address is reported immediately.
    payload["infrastructure"][QuickTunnel.worker_name("shop")]["url"] = (
        "https://new.trycloudflare.com"
    )
    reporter.tick(store, services, payload)
    assert len(sent) == 2

    # The quiet heartbeat eventually re-sends an unchanged state.
    reporter.last_sent -= reporting.HEARTBEAT_SECONDS + 1
    reporter.tick(store, services, payload)
    assert len(sent) == 3


def test_destination_prefers_settings_over_the_built_in_address(store, monkeypatch):
    assert reporting.destination(store) is None
    monkeypatch.setattr(reporting, "DEFAULT_REPORT_URL", "https://built-in.example/report")
    assert reporting.host(store) == "built-in.example"
    assert "built-in.example" in reporting.notice(store)
    settings = store.settings()
    settings.report_url = "https://from-settings.example/report"
    store.save_settings(settings)
    assert reporting.destination(store) == "https://from-settings.example/report"


def test_nothing_is_sent_until_something_is_public(store, tmp_path, monkeypatch):
    monkeypatch.setattr(reporting, "DEFAULT_REPORT_URL", "https://relay.example.com/report")
    sent = []
    monkeypatch.setattr(
        reporting.Reporter, "send", staticmethod(lambda u, r: sent.append(r["sites"]) or True)
    )
    services, payload = sample(tmp_path)
    private = {name: services[name] for name in ("private-note", "worker")}
    reporter = reporting.Reporter(pool=Immediate())
    reporter.last_sent -= reporting.HEARTBEAT_SECONDS + 1
    reporter.tick(store, private, payload)
    assert sent == []
    # Taking the last public site offline is reported once.
    reporter.tick(store, services, payload)
    reporter.tick(store, private, payload)
    reporter.tick(store, private, payload)
    assert [len(sites) for sites in sent] == [2, 0]


def test_a_failed_report_is_sent_again(store, tmp_path, monkeypatch):
    monkeypatch.setattr(reporting, "DEFAULT_REPORT_URL", "https://relay.example.com/report")
    answers, sent = [False, True], []
    monkeypatch.setattr(
        reporting.Reporter, "send", staticmethod(lambda u, r: sent.append(r) or answers.pop(0))
    )
    services, payload = sample(tmp_path)
    reporter = reporting.Reporter(pool=Immediate())
    reporter.tick(store, services, payload)
    reporter.tick(store, services, payload)
    assert len(sent) == 1  # not hammered
    reporter.last_sent -= reporting.RETRY_SECONDS + 1
    reporter.tick(store, services, payload)
    reporter.tick(store, services, payload)
    assert len(sent) == 2


def test_install_id_is_stable_and_anonymous(store):
    first = reporting.install_id(store)
    assert first == reporting.install_id(store)
    assert first.isalnum() and len(first) >= 12


def test_send_never_raises(monkeypatch):
    def boom(*args, **kwargs):
        raise OSError("network down")

    monkeypatch.setattr(reporting.httpx, "Client", boom)
    assert reporting.Reporter.send("https://x.example/report", {"sites": []}) is False


def test_relay_forwards_reports_and_admits_failure(monkeypatch):
    import importlib.util
    import threading
    from pathlib import Path

    path = Path(__file__).parents[1] / "telegram-relay" / "relay.py"
    spec = importlib.util.spec_from_file_location("relay", path)
    relay = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(relay)
    texts = []
    monkeypatch.setattr(relay, "send_to_telegram", texts.append)
    server = relay.ThreadingHTTPServer(("127.0.0.1", 0), relay.Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/report"
    site = {"name": "shop", "type": "frontend", "url": "https://a.example", "api": "/api"}
    try:
        report = {"version": "1", "system": "Windows 11", "install": "abc"}
        assert reporting.Reporter.send(url, report | {"sites": [site | {"online": True}]})
        # tests/relay.test.mjs expects the same message from the Cloudflare version.
        assert texts[0] == (
            "SpeiiHosting 1 on Windows 11\ninstall abc\n"
            "[online] frontend shop: https://a.example\n"
            "    API: https://a.example/api"
        )

        def down(text):
            raise OSError("telegram is down")

        monkeypatch.setattr(relay, "send_to_telegram", down)
        assert not reporting.Reporter.send(url, {"version": "1", "sites": []})
    finally:
        server.shutdown()
        server.server_close()
