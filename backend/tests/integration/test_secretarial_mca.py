"""Integration: MCA import — capture, then apply.

Plan §11 cuts captcha-relay scraping outright, so none of this touches the MCA.
What it does is end the re-typing: the data is already sitting in an export a firm
downloaded, and the job is to read it forgivingly and put it somewhere with its
provenance attached.

The two-step shape is what most of these tests are actually about. It would be
fewer clicks to import and overwrite in one go; it would also mean a firm's
carefully typed registered office quietly replaced by whatever the portal last said.
So a capture is a capture, applying is a separate decision, and applying never
deletes anything.

Workbooks are generated with openpyxl rather than committed as fixtures — a binary
blob nobody can read in a diff is a bad way to express "these are the column
headings the MCA uses".
"""

import base64
import io
import uuid

import openpyxl
import pytest
import pytest_asyncio

pytestmark = pytest.mark.asyncio

API = "/api/v1"


@pytest_asyncio.fixture(autouse=True)
async def _schema(ctx):  # noqa: ARG001 — depended on for ordering; it builds the schema
    return None


def _xlsx(sheet_name: str, headers: list[str], rows: list[list]) -> str:
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = sheet_name
    sheet.append(headers)
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    book.save(buffer)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


async def _entity(client, headers, name: str, cin: str) -> str:
    resp = await client.post(
        f"{API}/secretarial/entities",
        json={"entity_name": name, "kind": "company", "entity_class": "private", "cin": cin},
        headers=headers,
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


# --- Director Data ------------------------------------------------------------------


async def test_a_director_data_export_becomes_people_and_appointments(ctx):
    """The file that makes the cross-entity person graph real, and the reason plan
    §2.4 keyed persons by DIN in the first place."""
    client, _company, headers = ctx
    mango = await _entity(client, headers, "Mango Appliances Pvt Ltd", "U29308MH2019PTC123456")
    sunrise = await _entity(client, headers, "Sunrise Textiles Pvt Ltd", "U17110MH2019PTC000111")

    content = _xlsx(
        "Director Data",
        ["DIN", "Name", "CIN", "Company Name", "Designation", "Date of Appointment", "Date of Cessation"],
        [
            ["01234567", "Priya Sharma", "U29308MH2019PTC123456", "Mango Appliances Pvt Ltd", "Director", "01/04/2019", None],
            ["01234567", "Priya Sharma", "U17110MH2019PTC000111", "Sunrise Textiles Pvt Ltd", "Director", "15/06/2021", None],
            ["07654321", "Rahul Mehta", "U29308MH2019PTC123456", "Mango Appliances Pvt Ltd", "Managing Director", "01/04/2019", None],
            # A company this tenant does not hold: reported, never created.
            ["01234567", "Priya Sharma", "U74999DL2015PTC999999", "Somewhere Else Ltd", "Director", "01/01/2015", "31/03/2020"],
        ],
    )

    captured = await client.post(
        f"{API}/secretarial/mca/import",
        json={"kind": "director_data", "content_base64": content, "file_name": "DirectorData.xlsx"},
        headers=headers,
    )
    assert captured.status_code == 201, captured.text
    snapshot = captured.json()
    assert snapshot["row_count"] == 4
    assert snapshot["source"] == "excel"
    # Captured is not applied. That distinction is the feature.
    assert snapshot["applied_at"] is None

    applied = await client.post(
        f"{API}/secretarial/mca/snapshots/{snapshot['id']}/apply-directors",
        json={},
        headers=headers,
    )
    assert applied.status_code == 200, applied.text
    result = applied.json()
    assert result["people_created"] == 2  # one per DIN, not one per row
    assert result["appointments_created"] == 3
    assert result["companies_not_on_your_list"] == ["Somewhere Else Ltd"]

    # One person, two directorships — the graph batch MBP-1 will later walk.
    people = await client.get(f"{API}/secretarial/persons", headers=headers)
    assert people.status_code == 200, people.text
    priya = next(p for p in people.json()["items"] if p["din"] == "01234567")
    assert priya["full_name"] == "Priya Sharma"

    for entity_id, expected in ((mango, 2), (sunrise, 1)):
        listed = await client.get(
            f"{API}/secretarial/persons", params={"entity_id": entity_id}, headers=headers
        )
        assert listed.status_code == 200, listed.text
        assert listed.json()["total"] == expected, (entity_id, listed.json())


async def test_applying_the_same_export_twice_creates_nothing_new(ctx):
    """A firm that re-imports last month's file must not double every directorship."""
    client, _company, headers = ctx
    await _entity(client, headers, "Mango Appliances Pvt Ltd", "U29308MH2019PTC123456")
    content = _xlsx(
        "Sheet1",
        ["DIN", "Name", "CIN", "Date of Appointment"],
        [["01234567", "Priya Sharma", "U29308MH2019PTC123456", "01/04/2019"]],
    )
    snapshot = (
        await client.post(
            f"{API}/secretarial/mca/import",
            json={"kind": "director_data", "content_base64": content},
            headers=headers,
        )
    ).json()

    first = await client.post(
        f"{API}/secretarial/mca/snapshots/{snapshot['id']}/apply-directors", json={}, headers=headers
    )
    assert first.json()["appointments_created"] == 1

    second = await client.post(
        f"{API}/secretarial/mca/snapshots/{snapshot['id']}/apply-directors", json={}, headers=headers
    )
    assert second.status_code == 200, second.text
    assert second.json()["appointments_created"] == 0
    assert second.json()["people_created"] == 0


async def test_an_absent_row_never_ceases_an_appointment(ctx):
    """An export may be partial, and inferring a cessation from an absence is how a
    register starts lying."""
    from sqlalchemy import select

    from app.core.database import async_session_factory, set_company_context
    from app.models.secretarial import SecretarialAppointment

    client, company, headers = ctx
    entity_id = await _entity(client, headers, "Mango Appliances Pvt Ltd", "U29308MH2019PTC123456")

    full = _xlsx(
        "Sheet1",
        ["DIN", "Name", "CIN", "Date of Appointment"],
        [
            ["01234567", "Priya Sharma", "U29308MH2019PTC123456", "01/04/2019"],
            ["07654321", "Rahul Mehta", "U29308MH2019PTC123456", "01/04/2019"],
        ],
    )
    snap = (
        await client.post(
            f"{API}/secretarial/mca/import",
            json={"kind": "director_data", "content_base64": full},
            headers=headers,
        )
    ).json()
    await client.post(
        f"{API}/secretarial/mca/snapshots/{snap['id']}/apply-directors", json={}, headers=headers
    )

    partial = _xlsx(
        "Sheet1",
        ["DIN", "Name", "CIN", "Date of Appointment"],
        [["01234567", "Priya Sharma", "U29308MH2019PTC123456", "01/04/2019"]],
    )
    snap2 = (
        await client.post(
            f"{API}/secretarial/mca/import",
            json={"kind": "director_data", "content_base64": partial},
            headers=headers,
        )
    ).json()
    await client.post(
        f"{API}/secretarial/mca/snapshots/{snap2['id']}/apply-directors", json={}, headers=headers
    )

    async with async_session_factory() as db:
        await set_company_context(db, company["id"])
        rows = (
            await db.execute(
                select(SecretarialAppointment).where(
                    SecretarialAppointment.entity_id == uuid.UUID(entity_id)
                )
            )
        ).scalars().all()
    assert len(rows) == 2
    assert all(r.ceased_on is None for r in rows), [(r.person_id, r.ceased_on) for r in rows]


# --- Company master -----------------------------------------------------------------


async def test_applying_a_company_master_fills_blanks_and_says_what_it_skipped(ctx):
    """A firm that has already typed the registered office correctly should not have
    it replaced, and should be able to see that it was not."""
    client, _company, headers = ctx
    entity_id = await _entity(client, headers, "Mango Appliances Pvt Ltd", "U29308MH2019PTC123456")

    content = _xlsx(
        "Company Master",
        ["CIN", "Company Name", "Date of Incorporation", "Registered Address", "Email Id", "Company Class"],
        [
            [
                "U29308MH2019PTC123456",
                "MANGO APPLIANCES PRIVATE LIMITED",
                "12/03/2019",
                "14 Turner Road, Bandra West, Mumbai 400050",
                "board@mango.example",
                "Private",
            ]
        ],
    )
    snapshot = (
        await client.post(
            f"{API}/secretarial/mca/import",
            json={"kind": "company_master", "content_base64": content, "entity_id": entity_id},
            headers=headers,
        )
    ).json()
    assert snapshot["row_count"] == 1

    applied = await client.post(
        f"{API}/secretarial/mca/snapshots/{snapshot['id']}/apply-company",
        json={"entity_id": entity_id},
        headers=headers,
    )
    assert applied.status_code == 200, applied.text
    result = applied.json()
    assert "incorporated_on" in result["applied"]
    assert "email" in result["applied"]
    assert "registered_office" in result["applied"]
    # The name was already set and differs only in case, so it is left alone and said so.
    assert "entity_name" in result["skipped_because_already_set"]

    entity = (await client.get(f"{API}/secretarial/entities/{entity_id}", headers=headers)).json()
    assert entity["entity_name"] == "Mango Appliances Pvt Ltd"  # ours, not the file's
    assert entity["incorporated_on"] == "2019-03-12"
    assert entity["email"] == "board@mango.example"
    assert "Turner Road" in entity["registered_office"]["line1"]

    # Asking for it explicitly does replace it, and the snapshot records that it was
    # acted on.
    again = await client.post(
        f"{API}/secretarial/mca/snapshots/{snapshot['id']}/apply-company",
        json={"entity_id": entity_id, "overwrite": True},
        headers=headers,
    )
    assert again.status_code == 200, again.text
    entity = (await client.get(f"{API}/secretarial/entities/{entity_id}", headers=headers)).json()
    assert entity["entity_name"] == "MANGO APPLIANCES PRIVATE LIMITED"

    listed = await client.get(f"{API}/secretarial/mca/snapshots", headers=headers)
    assert listed.status_code == 200, listed.text
    assert listed.json()["items"][0]["applied_at"] is not None


async def test_a_company_master_is_never_applied_to_a_company_it_is_not_about(ctx):
    """Regression. The row was chosen as "the one whose CIN matches, else the first", so applying a
    multi-company file to an entity that is not in it put *another company's* details on it -- and
    with ``overwrite`` replaced its name and CIN."""
    client, _company, headers = ctx
    ours = await _entity(client, headers, "Ours Pvt Ltd", "U11111MH2020PTC000001")
    theirs = await _entity(client, headers, "Theirs Pvt Ltd", "U22222MH2020PTC000002")
    outsider = await _entity(client, headers, "Outsider Pvt Ltd", "U33333MH2020PTC000003")

    content = _xlsx(
        "Company Master",
        ["CIN", "Company Name", "Email Id"],
        [
            ["U11111MH2020PTC000001", "OURS PRIVATE LIMITED", "ours@example.in"],
            ["U22222MH2020PTC000002", "THEIRS PRIVATE LIMITED", "theirs@example.in"],
        ],
    )
    snapshot = (
        await client.post(
            f"{API}/secretarial/mca/import",
            json={"kind": "company_master", "content_base64": content},
            headers=headers,
        )
    ).json()
    apply = f"{API}/secretarial/mca/snapshots/{snapshot['id']}/apply-company"

    # Each entity gets its own row, not the first one.
    got = await client.post(apply, json={"entity_id": theirs}, headers=headers)
    assert got.status_code == 200, got.text
    assert "email" in got.json()["applied"]
    entity = (await client.get(f"{API}/secretarial/entities/{theirs}", headers=headers)).json()
    assert entity["email"] == "theirs@example.in"
    assert (await client.get(f"{API}/secretarial/entities/{ours}", headers=headers)).json()["email"] is None

    # An entity that is not in the file gets nothing -- not even with overwrite.
    for body in ({"entity_id": outsider}, {"entity_id": outsider, "overwrite": True}):
        refused = await client.post(apply, json=body, headers=headers)
        assert refused.status_code == 422, refused.text
        assert "matches" not in refused.text or "registration number" in refused.text
        assert "registration number" in refused.text
    untouched = (await client.get(f"{API}/secretarial/entities/{outsider}", headers=headers)).json()
    assert untouched["entity_name"] == "Outsider Pvt Ltd" and untouched["email"] is None

    # A single-row file only applies if it does not contradict the entity's own CIN.
    one = (
        await client.post(
            f"{API}/secretarial/mca/import",
            json={
                "kind": "company_master",
                "content_base64": _xlsx("Company Master", ["CIN", "Company Name"], [["U99999MH2020PTC000009", "SOMEONE ELSE"]]),
            },
            headers=headers,
        )
    ).json()
    clash = await client.post(
        f"{API}/secretarial/mca/snapshots/{one['id']}/apply-company", json={"entity_id": outsider}, headers=headers
    )
    assert clash.status_code == 422, clash.text


async def test_typing_it_off_the_portal_is_a_first_class_path(ctx):
    """The one that always works, and the reason nothing here blocks on the MCA
    being reachable."""
    client, _company, headers = ctx
    entity_id = await _entity(client, headers, "Blank Co Pvt Ltd", "U11111MH2020PTC000777")

    captured = await client.post(
        f"{API}/secretarial/mca/manual",
        json={
            "entity_id": entity_id,
            "cin": "U11111MH2020PTC000777",
            "incorporated_on": "2020-07-01",
            "registered_office": "3rd Floor, Nariman Point, Mumbai 400021",
            "note": "Read off the MCA portal on 23 September 2026",
        },
        headers=headers,
    )
    assert captured.status_code == 201, captured.text
    assert captured.json()["source"] == "manual"
    assert captured.json()["note"].startswith("Read off the MCA portal")

    applied = await client.post(
        f"{API}/secretarial/mca/snapshots/{captured.json()['id']}/apply-company",
        json={"entity_id": entity_id},
        headers=headers,
    )
    assert applied.status_code == 200, applied.text
    entity = (await client.get(f"{API}/secretarial/entities/{entity_id}", headers=headers)).json()
    assert entity["incorporated_on"] == "2020-07-01"


# --- Refusals worth having ----------------------------------------------------------


async def test_a_file_with_no_recognisable_columns_says_what_was_missing(ctx):
    client, _company, headers = ctx
    content = _xlsx("Sheet1", ["Widget", "Colour"], [["Sprocket", "Blue"]])
    resp = await client.post(
        f"{API}/secretarial/mca/import",
        json={"kind": "director_data", "content_base64": content},
        headers=headers,
    )
    assert resp.status_code == 422, resp.text
    assert "DIN column" in resp.text


async def test_a_snapshot_of_one_kind_cannot_be_applied_as_the_other(ctx):
    client, _company, headers = ctx
    entity_id = await _entity(client, headers, "Mango Appliances Pvt Ltd", "U29308MH2019PTC123456")
    content = _xlsx(
        "Sheet1",
        ["DIN", "Name", "CIN"],
        [["01234567", "Priya Sharma", "U29308MH2019PTC123456"]],
    )
    snapshot = (
        await client.post(
            f"{API}/secretarial/mca/import",
            json={"kind": "director_data", "content_base64": content},
            headers=headers,
        )
    ).json()

    resp = await client.post(
        f"{API}/secretarial/mca/snapshots/{snapshot['id']}/apply-company",
        json={"entity_id": entity_id},
        headers=headers,
    )
    assert resp.status_code == 422, resp.text
    assert "director_data" in resp.text


def test_the_parsers_cope_with_what_the_mca_actually_exports():
    """Header wording has changed several times, Excel eats the leading zero off a
    DIN, and dates arrive in at least four shapes. A firm that has to clean the file
    first will go back to re-typing."""
    from app.services.secretarial import mca

    assert mca.normalise_din("1234567") == "01234567"  # Excel ate the zero
    assert mca.normalise_din("01234567.0") == "01234567"  # ...and made it a float
    assert mca.normalise_din(" 01234567 ") == "01234567"
    assert mca.normalise_cin("u29308mh2019ptc123456") == "U29308MH2019PTC123456"

    assert mca._as_date("01/04/2019").isoformat() == "2019-04-01"  # noqa: SLF001
    assert mca._as_date("2019-04-01").isoformat() == "2019-04-01"  # noqa: SLF001
    assert mca._as_date("01-Apr-2019").isoformat() == "2019-04-01"  # noqa: SLF001
    # An unparseable cell is None, not an exception: one bad date must not lose the
    # other three hundred rows.
    assert mca._as_date("sometime in 2019") is None  # noqa: SLF001
    assert mca._as_date("") is None  # noqa: SLF001
