from datetime import datetime, timedelta
from urllib.parse import quote

from conftest import xhr_get


# ── Catalogue file ───────────────────────────────────────────────────────────

def test_catalogue_reads_utf8_and_survives_any_character(app_module, tmp_path, monkeypatch):
    """The Stock System saves parts.csv as UTF-8. A curly quote (”) used to crash the portal at startup."""
    csv_file = tmp_path / "parts.csv"
    csv_file.write_bytes(
        "Product Code,Description,Category,Make,Manufacturer,image\r\n"
        "X-1,Gland 20mm ”BSP” Ø NH₄ �,Pumps,,,\r\n".encode("utf-8")
    )
    monkeypatch.setattr(app_module, "PARTS_CSV_PATH", str(csv_file))
    parts = app_module.load_parts_catalogue()
    assert parts[0]["description"] == "Gland 20mm ”BSP” Ø NH₄ �"


def test_catalogue_file_path_does_not_depend_on_working_directory(app_module):
    import os
    assert os.path.isabs(app_module.PARTS_CSV_PATH)


def test_portal_parts_admin_save_round_trips_unicode(app_module, tmp_path, monkeypatch):
    csv_file = tmp_path / "parts.csv"
    monkeypatch.setattr(app_module, "PARTS_CSV_PATH", str(csv_file))
    part = {"part_number": "X-2", "description": "Probe “2″” – µS", "category": "pH",
            "make": "", "manufacturer": "", "image": "", "colour": "Green", "installs": True}
    app_module.save_parts_catalogue([part])
    loaded = app_module.load_parts_catalogue()
    assert loaded[0]["description"] == part["description"]
    assert loaded[0]["colour"] == "Green" and loaded[0]["installs"] is True


# ── Catalogue pages ──────────────────────────────────────────────────────────

def test_catalogue_cards_sit_inside_a_container(client):
    html = client.get("/catalogue?role=service").get_data(as_text=True)
    grid = html.index('id="partsGrid"')
    assert html.rfind('class="container', 0, grid) > html.index("</header>")


def test_catalogue_only_shows_images_that_exist(client, app_module):
    html = client.get("/catalogue?role=service").get_data(as_text=True)
    available = app_module.available_images()
    with_file = next(p for p in app_module.parts_db if p["image"] in available)
    without_file = next(p for p in app_module.parts_db if p["image"] not in available)
    assert f"images/{quote(with_file['image'])}" in html or f"images/{with_file['image']}" in html
    assert f"images/{without_file['image']}" not in html


def test_add_to_basket_button_is_safe_for_odd_part_numbers(client):
    html = client.get("/catalogue?role=service").get_data(as_text=True)
    assert "onclick=\"addToBasket('" not in html
    assert 'data-part="' in html


def test_installs_catalogue_shows_consumables(client, app_module, monkeypatch):
    extra = {"part_number": "TEST-CONS-1", "description": "Gloves", "category": "Consumables", "make": "",
             "manufacturer": "", "image": "TESTCONS1.png", "colour": "", "installs": False}
    monkeypatch.setattr(app_module, "parts_db", app_module.parts_db + [extra])
    assert "TEST-CONS-1" in client.get("/catalogue?role=installs").get_data(as_text=True)
    assert "TEST-CONS-1" not in client.get("/stocktake/parts_search?q=TEST-CONS").get_data(as_text=True)


# ── Baskets ──────────────────────────────────────────────────────────────────

def test_parts_and_reagents_baskets_are_kept_separate(client, app_module, first_part, first_reagent):
    xhr_get(client, f"/add_to_basket/{first_part['part_number']}")
    xhr_get(client, f"/add_to_basket/{first_reagent['part_number']}")

    parts_html = client.get("/parts_basket").get_data(as_text=True)
    reagents_html = client.get("/reagents_basket").get_data(as_text=True)
    assert first_part["part_number"] in parts_html and first_reagent["part_number"] not in parts_html
    assert first_reagent["part_number"] in reagents_html and first_part["part_number"] not in reagents_html

    resp = client.post("/submit_basket", data={"email_user": "tom.ward", "source": "catalogue"})
    assert resp.status_code == 200
    with app_module.app.app_context():
        orders = app_module.PartsOrder.query.all()
        assert len(orders) == 1
        assert [i.part_number for i in orders[0].items] == [first_part["part_number"]]
        assert app_module.ReagentOrder.query.count() == 0

    # The reagent is still waiting in the reagents basket.
    assert first_reagent["part_number"] in client.get("/reagents_basket").get_data(as_text=True)


def test_submitting_an_empty_basket_shows_a_message(client):
    resp = client.post("/submit_basket", data={"email_user": "tom.ward", "source": "catalogue"}, follow_redirects=True)
    assert "add parts before submitting" in resp.get_data(as_text=True).lower()


def test_order_confirmation_shows_the_real_outcome(client, first_part):
    xhr_get(client, f"/add_to_basket/{first_part['part_number']}")
    html = client.post("/submit_basket", data={"email_user": "tom.ward", "source": "catalogue"}).get_data(as_text=True)
    assert "submitted to the stock system" in html
    assert "receive a copy via email" not in html


def test_order_email_is_sent_with_a_copy_to_the_engineer(client, app_module, first_part):
    app_module.app.config["MAIL_PASSWORD"] = "x"
    xhr_get(client, f"/add_to_basket/{first_part['part_number']}")
    with app_module.mail.record_messages() as outbox:
        client.post("/submit_basket", data={"first_name": "Tom", "last_name": "Ward", "email_user": "tom.ward",
                                            "source": "catalogue", "comments": "Urgent"})
    assert len(outbox) == 1
    assert outbox[0].recipients == ["StockRequests@servitech.co.uk"]
    assert outbox[0].cc == ["tom.ward@servitech.co.uk"]
    assert first_part["part_number"] in outbox[0].body and "Urgent" in outbox[0].body


def test_names_that_cannot_form_an_email_are_rejected(client, app_module, first_part):
    xhr_get(client, f"/add_to_basket/{first_part['part_number']}")
    resp = client.post("/submit_basket", data={"email_user": "mary ann.smith", "source": "catalogue"},
                       follow_redirects=True)
    assert "check your name" in resp.get_data(as_text=True).lower()
    with app_module.app.app_context():
        assert app_module.PartsOrder.query.count() == 0


def test_clearing_the_quantity_box_keeps_the_item(client, first_part):
    pn = first_part["part_number"]
    xhr_get(client, f"/add_to_basket/{pn}")
    xhr_get(client, f"/add_to_basket/{pn}")
    client.post(f"/update_quantity/{pn}", data={"quantity": ""}, headers={"Referer": "http://localhost/parts_basket"})
    with client.session_transaction() as s:
        assert s["basket"][pn]["quantity"] == 2
    client.post(f"/update_quantity/{pn}", data={"quantity": "0"}, headers={"Referer": "http://localhost/parts_basket"})
    with client.session_transaction() as s:
        assert pn not in s["basket"]


def test_installs_engineer_gets_a_clear_refusal_for_service_only_parts(client, first_part):
    client.get("/catalogue?role=installs")
    resp = xhr_get(client, f"/add_to_basket/{first_part['part_number']}")
    assert resp.status_code == 403
    assert "installs" in resp.get_json()["error"].lower()


# ── Reagent reorder ──────────────────────────────────────────────────────────

def test_reorder_routes_do_not_crash_on_missing_fields(client):
    for url in ("/reorder_to_basket", "/reorder_submit"):
        resp = client.post(url, data={})
        assert resp.status_code in (302, 303)
        resp = client.post(url, data={"email": "tom.ward@servitech.co.uk", "order_index": "x"})
        assert resp.status_code in (302, 303)


def test_reorder_to_basket_adds_items_to_the_reagents_basket(client, app_module, first_reagent):
    with app_module.app.app_context():
        order = app_module.ReagentOrder(email="tom.ward@servitech.co.uk", date=datetime.utcnow())
        order.items.append(app_module.ReagentOrderItem(part_number=first_reagent["part_number"],
                                                       description=first_reagent["description"], quantity=3))
        app_module.db.session.add(order)
        app_module.db.session.commit()
    client.post("/reorder_to_basket", data={"email": "tom.ward@servitech.co.uk", "order_index": "0"})
    html = client.get("/reagents_basket").get_data(as_text=True)
    assert first_reagent["part_number"] in html


# ── My Orders ────────────────────────────────────────────────────────────────

def _make_order(app_module, email="tom.ward@servitech.co.uk"):
    with app_module.app.app_context():
        order = app_module.PartsOrder(email=email, date=datetime.utcnow())
        order.items.append(app_module.PartsOrderItem(part_number="2KE/ABL/001", description="Hose", quantity=2,
                                                     quantity_sent=0))
        app_module.db.session.add(order)
        note = app_module.DispatchNote(engineer_email=email, date=datetime.utcnow() - timedelta(days=1))
        note.items.append(app_module.DispatchItem(part_number="22130", description="Compressor", quantity_sent=1))
        app_module.db.session.add(note)
        app_module.db.session.commit()


def test_my_orders_lookup_ignores_capitals_and_accepts_a_short_name(client, app_module):
    _make_order(app_module)
    for typed in ("Tom.Ward@Servitech.co.uk", "tom.ward", " TOM.WARD "):
        html = client.get(f"/my-orders?email={quote(typed)}").get_data(as_text=True)
        assert "2KE/ABL/001" in html, typed
        assert "22130" in html, typed


def test_my_orders_rejects_non_servitech_addresses(client):
    html = client.get("/my-orders?email=someone@example.com").get_data(as_text=True)
    assert "use your servitech email" in html.lower()


# ── Stock take ───────────────────────────────────────────────────────────────

def test_renamed_stock_take_survives_a_restart(client, app_module):
    with app_module.app.app_context():
        app_module.migrate_active_stocktake_run_to_april_2026()  # first start-up after deploying
    with client.session_transaction() as s:
        s["stocktake_leader_authed"] = True
    client.get("/stocktake/tom.ward@servitech.co.uk")
    client.post("/stocktake-leader/update-run-name", data={"run_name": "December 2026 Stocktake"})

    with app_module.app.app_context():
        app_module.migrate_active_stocktake_run_to_april_2026()  # what every restart/redeploy runs
        run = app_module.get_or_create_active_stocktake_run()
        assert run.name == "December 2026 Stocktake"
        assert app_module.StocktakeRun.query.count() == 1
        assert app_module.Stocktake.query.filter_by(run_id=run.id).count() == 1


def test_stocktake_urls_require_a_servitech_email(client, app_module):
    resp = client.get("/stocktake/not-an-email")
    assert resp.status_code in (302, 303)
    with app_module.app.app_context():
        assert app_module.Stocktake.query.count() == 0


def test_stocktake_badge_counts_lines(client, first_part):
    eng = "tom.ward@servitech.co.uk"
    client.get(f"/stocktake/{eng}")
    client.post(f"/stocktake/{eng}/set/{first_part['part_number']}", data={"quantity": "5"},
                headers={"X-Requested-With": "XMLHttpRequest"})
    data = client.get(f"/stocktake/{eng}/counts").get_json()
    assert data["items_count"] == 1 and data["total_qty"] == 5
    html = client.get(f"/stocktake/{eng}").get_data(as_text=True)
    assert 'id="mineCountBadge">1<' in html


def test_stocktake_full_flow_submit_and_lock(client, app_module, first_part):
    eng = "tom.ward@servitech.co.uk"
    client.post("/stocktake", data={"email_user": eng}, follow_redirects=True)
    client.post(f"/stocktake/{eng}/set/{first_part['part_number']}", data={"quantity": "3"},
                headers={"X-Requested-With": "XMLHttpRequest"})
    client.post(f"/stocktake/{eng}/add-unfound", data={"part_code": "VAN-1", "description": "Gland", "quantity": "2"})
    resp = client.post(f"/stocktake/{eng}/submit", data={"ack": "yes", "confirm_text": "submit"})
    assert resp.status_code == 200
    resp = client.post(f"/stocktake/{eng}/set/{first_part['part_number']}", data={"quantity": "9"},
                       headers={"X-Requested-With": "XMLHttpRequest"})
    assert resp.status_code == 400
    # Starting again shows the locked review page with the reason.
    html = client.post("/stocktake", data={"email_user": eng}, follow_redirects=True).get_data(as_text=True)
    assert "already submitted" in html.lower()


def test_leader_dashboard_lists_submitted_stocktakes_first(client, app_module):
    with app_module.app.app_context():
        run = app_module.get_or_create_active_stocktake_run()
        now = datetime.utcnow()
        app_module.db.session.add_all([
            app_module.Stocktake(run_id=run.id, engineer_email="a.pending@servitech.co.uk", status="draft"),
            app_module.Stocktake(run_id=run.id, engineer_email="b.older@servitech.co.uk", status="submitted",
                                 submitted_at=now - timedelta(hours=5)),
            app_module.Stocktake(run_id=run.id, engineer_email="c.newer@servitech.co.uk", status="submitted",
                                 submitted_at=now - timedelta(hours=1)),
        ])
        app_module.db.session.commit()
    with client.session_transaction() as s:
        s["stocktake_leader_authed"] = True
    html = client.get("/stocktake-leader/dashboard").get_data(as_text=True)
    assert html.index("c.newer@") < html.index("b.older@") < html.index("a.pending@")


def test_leader_password_comes_from_the_environment(client, monkeypatch):
    monkeypatch.setenv("STOCKTAKE_LEADER_PASSWORD", "correct-horse")
    assert client.post("/stocktake-leader", data={"password": "123"}).headers["Location"].endswith("/stocktake-leader")
    resp = client.post("/stocktake-leader", data={"password": "correct-horse"})
    assert resp.headers["Location"].endswith("/stocktake-leader/dashboard")


def test_leader_password_default_still_works_when_not_configured(client):
    resp = client.post("/stocktake-leader", data={"password": "123"})
    assert resp.headers["Location"].endswith("/stocktake-leader/dashboard")


def test_stocktake_exports_open_cleanly_in_excel(client, app_module, first_part):
    eng = "tom.ward@servitech.co.uk"
    client.post("/stocktake", data={"email_user": eng}, follow_redirects=True)
    client.post(f"/stocktake/{eng}/set/{first_part['part_number']}", data={"quantity": "3"},
                headers={"X-Requested-With": "XMLHttpRequest"})
    client.post(f"/stocktake/{eng}/submit", data={"ack": "yes", "confirm_text": "SUBMIT"})
    with client.session_transaction() as s:
        s["stocktake_leader_authed"] = True
    for url in ("/stocktake-leader/export/master.csv", "/stocktake-leader/export/all.csv",
                "/stocktake-leader/export/engineer/1.csv"):
        resp = client.get(url)
        assert resp.status_code == 200
        assert resp.data.startswith(b"\xef\xbb\xbf"), url
        assert first_part["part_number"].encode() in resp.data


# ── Every page renders ───────────────────────────────────────────────────────

def test_every_page_renders(client):
    eng = "tom.ward@servitech.co.uk"
    client.post("/stocktake", data={"email_user": eng})
    with client.session_transaction() as s:
        s["stocktake_leader_authed"] = True
        s["parts_admin_authed"] = True
    for url in ["/", "/catalogue?role=service", "/catalogue?role=installs", "/reagents", "/parts_basket",
                "/reagents_basket", "/reorder", "/my-orders", f"/my-orders?email={eng}", "/stocktake",
                f"/stocktake/{eng}", f"/stocktake/{eng}/review", "/stocktake/parts_search?q=pump",
                "/stocktake-leader", "/stocktake-leader/dashboard", "/stocktake-leader/engineer/1",
                "/stocktake-leader/engineer/1/edit", "/parts-admin"]:
        resp = client.get(url)
        assert resp.status_code == 200, url


# ── Extra checks for fixed bugs ──────────────────────────────────────────────

def test_remove_link_works_for_part_codes_with_spaces_and_symbols(client, app_module, monkeypatch):
    odd = [
        {"part_number": "TEST PART 9", "description": "Spaced", "category": "Pumps", "make": "", "manufacturer": "",
         "image": "", "has_image": False, "colour": "", "installs": False},
        {"part_number": "2SI/LA!/999", "description": "Bang", "category": "Pumps", "make": "", "manufacturer": "",
         "image": "", "has_image": False, "colour": "", "installs": False},
    ]
    monkeypatch.setattr(app_module, "parts_db", app_module.parts_db + odd)
    import re
    from html import unescape
    for part in odd:
        assert xhr_get(client, "/add_to_basket/" + quote(part["part_number"])).status_code == 200
        html = client.get("/parts_basket").get_data(as_text=True)
        links = [unescape(h) for h in re.findall(r'href="([^"]*remove_from_basket[^"]*)"', html)]
        assert links, "no remove link"
        for link in links:
            client.get(link)
        with client.session_transaction() as s:
            assert part["part_number"] not in s.get("basket", {}), part["part_number"]


def test_unknown_part_gives_a_clear_error(client):
    resp = xhr_get(client, "/add_to_basket/NOT-A-REAL-PART")
    assert resp.status_code == 404
    assert resp.get_json()["ok"] is False


def test_basket_refuses_silly_quantities_without_losing_the_item(client, first_part):
    pn = first_part["part_number"]
    xhr_get(client, f"/add_to_basket/{pn}")
    resp = client.post(f"/update_quantity/{pn}", data={"quantity": "1000000"}, follow_redirects=True)
    assert "cannot be ordered here" in resp.get_data(as_text=True)
    with client.session_transaction() as s:
        assert s["basket"][pn]["quantity"] == 1


def test_installs_refusal_message_is_shown_on_the_page(client, first_part):
    client.get("/catalogue?role=installs")
    resp = client.get(f"/add_to_basket/{first_part['part_number']}",
                      headers={"Referer": "http://localhost/catalogue?role=installs"}, follow_redirects=True)
    assert "not available in the installs parts catalogue" in resp.get_data(as_text=True)


def test_blank_stocktake_quantity_does_not_delete_the_line(client, first_part):
    eng = "tom.ward@servitech.co.uk"
    client.get(f"/stocktake/{eng}")
    url = f"/stocktake/{eng}/set/{first_part['part_number']}"
    client.post(url, data={"quantity": "4"}, headers={"X-Requested-With": "XMLHttpRequest"})
    resp = client.post(url, data={"quantity": ""}, headers={"X-Requested-With": "XMLHttpRequest"})
    assert resp.status_code == 400
    assert client.get(f"/stocktake/{eng}/counts").get_json()["total_qty"] == 4


def test_stocktake_quantities_are_capped(client, first_part):
    eng = "tom.ward@servitech.co.uk"
    client.get(f"/stocktake/{eng}")
    resp = client.post(f"/stocktake/{eng}/set/{first_part['part_number']}", data={"quantity": "99999999999"},
                       headers={"X-Requested-With": "XMLHttpRequest"})
    assert resp.status_code == 400


def test_leader_quantity_save_after_logout_returns_a_clear_error(client, first_part):
    resp = client.post(f"/stocktake-leader/engineer/1/set/{first_part['part_number']}", data={"quantity": "2"},
                       headers={"X-Requested-With": "XMLHttpRequest"})
    assert resp.status_code == 401
    assert "log in" in resp.get_json()["error"]


def test_review_page_always_shows_messages(client, app_module, first_part):
    eng = "tom.ward@servitech.co.uk"
    client.post("/stocktake", data={"email_user": eng}, follow_redirects=True)
    client.post(f"/stocktake/{eng}/set/{first_part['part_number']}", data={"quantity": "1"},
                headers={"X-Requested-With": "XMLHttpRequest"})
    client.post(f"/stocktake/{eng}/submit", data={"ack": "yes", "confirm_text": "SUBMIT"})
    html = client.post("/stocktake", data={"email_user": eng}, follow_redirects=True).get_data(as_text=True)
    assert "Your latest submission is locked" in html


def test_locked_stocktake_cards_still_show_quantities(client, first_part):
    eng = "tom.ward@servitech.co.uk"
    client.post("/stocktake", data={"email_user": eng}, follow_redirects=True)
    client.post(f"/stocktake/{eng}/set/{first_part['part_number']}", data={"quantity": "6"},
                headers={"X-Requested-With": "XMLHttpRequest"})
    client.post(f"/stocktake/{eng}/submit", data={"ack": "yes", "confirm_text": "SUBMIT"})
    html = client.get(f"/stocktake/{eng}").get_data(as_text=True)
    assert 'class="form-control text-center st-qty" value="6" disabled' in html


def test_catalogue_shows_how_many_items_are_in_the_basket(client, first_part, first_reagent):
    xhr_get(client, f"/add_to_basket/{first_part['part_number']}")
    xhr_get(client, f"/add_to_basket/{first_reagent['part_number']}")
    html = client.get("/catalogue?role=service").get_data(as_text=True)
    assert 'id="basketCount" >1<' in html or 'id="basketCount">1<' in html


def test_test_email_page_is_not_public(client):
    assert client.get("/test-email").status_code == 404


def test_every_worker_picks_up_catalogue_edits(client, app_module, tmp_path, monkeypatch):
    csv_file = tmp_path / "parts.csv"
    csv_file.write_text("Product Code,Description,Category,Make,Manufacturer,image\nW-1,Old name,Pumps,,,\n",
                        encoding="utf-8")
    monkeypatch.setattr(app_module, "PARTS_CSV_PATH", str(csv_file))
    app_module.refresh_parts_catalogue()
    assert "Old name" in client.get("/catalogue?role=service").get_data(as_text=True)
    # Another worker (or process) rewrites the file; this worker has not reloaded yet.
    import os, time
    csv_file.write_text("Product Code,Description,Category,Make,Manufacturer,image\nW-1,New name,Pumps,,,\n",
                        encoding="utf-8")
    later = time.time() + 5
    os.utime(csv_file, (later, later))
    try:
        html = client.get("/catalogue?role=service").get_data(as_text=True)
        assert "New name" in html and "Old name" not in html
    finally:
        monkeypatch.undo()
        app_module.refresh_parts_catalogue()  # back to the real catalogue for later tests
