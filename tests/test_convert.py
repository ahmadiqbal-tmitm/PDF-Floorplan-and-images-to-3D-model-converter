"""The converter, checked against made-up plans whose right answer we know (see make_plans.py).
Each plan is drawn fresh into a temporary folder and thrown away afterwards. No real home is used."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))

import make_plans as mp  # noqa: E402
from plan_to_3d import convert, convert_many, geometry, names, preview  # noqa: E402
from plan_to_3d.convert import main  # noqa: E402


def outer(plan):
    return plan.size[0] + mp.OUT, plan.size[1] + mp.OUT


def check(m, plan, area_slack=0.06, door_slack=0.15, named=True):
    """Every room found at about the right size, every door found at about the right place and width."""
    assert len(m["rooms"]) == len(plan.rooms), [r["name"] for r in m["rooms"]]
    found = sorted(r["area_m2"] for r in m["rooms"])
    for got, want in zip(found, sorted(plan.rooms.values())):
        assert abs(got - want) <= area_slack * want + 0.3, (found, sorted(plan.rooms.values()))
    if named:
        assert {r["name"] for r in m["rooms"]} == set(plan.rooms)
        for r in m["rooms"]:
            assert abs(r["area_m2"] - plan.rooms[r["name"]]) <= area_slack * plan.rooms[r["name"]] + 0.3
    assert len(m["openings"]) == len(plan.doors)
    half = mp.OUT / 2
    for x, y, w in plan.doors:
        near = min(m["openings"], key=lambda o: (o["at"][0] - x - half) ** 2 + (o["at"][1] - y - half) ** 2)
        assert abs(near["at"][0] - x - half) < 0.3 and abs(near["at"][1] - y - half) < 0.3, (x, y, near)
        assert abs(near["width"] - w) <= door_slack * w + 0.05, (w, near)
        assert near["kind"] == "door"
    for r in m["rooms"]:                                 # the shape the 3D page reads
        assert set(r) >= {"id", "name", "kind", "outline"} and len(r["outline"]) >= 3
        assert all(len(p) == 2 for p in r["outline"])
    assert m["devices"] == [] and m["furniture"] == []
    json.dumps(m)


def test_computer_drawn_pdf_needs_no_measurement(tmp_path):
    mp.pdf(mp.FLAT, tmp_path / "flat.pdf")
    m = convert(tmp_path / "flat.pdf")
    check(m, mp.FLAT, area_slack=0.01, door_slack=0.02)
    assert m["reading"]["route"] == "the PDF's own lines"
    assert m["reading"]["scale_from"] == "the scale printed on the plan"
    assert m["reading"]["size_m"] == pytest.approx(list(outer(mp.FLAT)), abs=0.05)
    assert len(m["windows"]) == len(mp.FLAT.windows)       # windows are told apart from doors, and the wall runs on
    kinds = {r["name"]: r["kind"] for r in m["rooms"]}
    assert kinds["Bathroom"] == "bath" and kinds["Bedroom 1"] == "bed" and kinds["Kitchen"] == "kitchen"


def test_pdf_without_a_printed_scale_uses_the_width_given(tmp_path):
    mp.pdf(mp.FLAT, tmp_path / "flat.pdf", state_scale=False)
    m = convert(tmp_path / "flat.pdf", width_m=outer(mp.FLAT)[0])
    check(m, mp.FLAT, area_slack=0.01, door_slack=0.02)
    assert m["reading"]["scale_from"] == "the width you gave"


def test_clean_picture(tmp_path):
    mp.save_picture(mp.picture(mp.ELL), tmp_path / "ell.png")
    m = convert(tmp_path / "ell.png", width_m=outer(mp.ELL)[0], read_names=False)
    check(m, mp.ELL, named=False)
    assert len(m["windows"]) == len(mp.ELL.windows)
    assert "square walls" in m["reading"]["route"]
    ell = max(m["rooms"], key=lambda r: len(r["outline"]))  # every room here is a box
    assert len(ell["outline"]) == 4


def test_rough_scan(tmp_path):
    mp.save_picture(mp.rough_scan(mp.COTTAGE), tmp_path / "cottage.jpg")
    m = convert(tmp_path / "cottage.jpg", width_m=outer(mp.COTTAGE)[0], read_names=False)
    check(m, mp.COTTAGE, named=False)
    assert any("straighten" in line for line in m["reading"]["check"])


def test_no_measurement_is_a_marked_guess(tmp_path):
    mp.save_picture(mp.rough_scan(mp.COTTAGE), tmp_path / "cottage.jpg")
    m = convert(tmp_path / "cottage.jpg", read_names=False)
    assert m["reading"]["scale_from"].startswith("a guess")
    assert any("guess" in line for line in m["reading"]["check"])
    assert m["reading"]["size_m"][0] == pytest.approx(outer(mp.COTTAGE)[0], rel=0.15)   # near, not exact
    assert len(m["rooms"]) == 4 and len(m["openings"]) == 4


def test_two_points_and_a_distance_set_the_size(tmp_path):
    img = mp.picture(mp.ELL)
    mp.save_picture(img, tmp_path / "ell.png")
    h, w = img.shape
    # the top wall, end to end: 12 m between wall centre lines (150 px margin, 110 px per metre)
    m = convert(tmp_path / "ell.png", measure=(150 / w, 150 / h, (150 + 12 * 110) / w, 150 / h, 12.0), read_names=False)
    check(m, mp.ELL, named=False)
    assert m["reading"]["scale_from"] == "the measurement you gave"


def test_hollow_walls(tmp_path):
    """Architect style: each wall is two thin lines, not a solid bar."""
    mp.save_picture(mp.picture(mp.FLAT, hollow=True), tmp_path / "hollow.png")
    m = convert(tmp_path / "hollow.png", width_m=outer(mp.FLAT)[0], read_names=False)
    check(m, mp.FLAT, named=False)
    assert "hollow" in m["reading"]["route"]


def test_pdf_with_outlined_walls_and_drawn_door_swings(tmp_path):
    """Architect style, kept as real lines in the PDF: the walls are read from their own pen, the doors from
    the quarter circles, and every room comes out as a plain box."""
    mp.pdf_outlines(mp.FLAT, tmp_path / "outlines.pdf")
    m = convert(tmp_path / "outlines.pdf", width_m=outer(mp.FLAT)[0], read_names=False)
    assert m["reading"]["route"] == "the PDF's own lines, walls drawn as outlines"
    check(m, mp.FLAT, named=False, door_slack=0.1)
    assert all(len(r["outline"]) == 4 for r in m["rooms"])
    for r in m["rooms"]:                                 # straight and square: every side runs across or up
        for (x1, y1), (x2, y2) in zip(r["outline"], r["outline"][1:] + r["outline"][:1]):
            assert min(abs(x1 - x2), abs(y1 - y2)) < 0.03


def test_slanted_walls(tmp_path):
    """Walls that do not meet at right angles go to the any-angle reader. Rougher, but the rooms are there."""
    mp.save_picture(mp.slanted(mp.ELL), tmp_path / "slant.png")
    m = convert(tmp_path / "slant.png", width_m=outer(mp.ELL)[0] + 0.14 * outer(mp.ELL)[1], read_names=False)
    assert "any angle" in m["reading"]["route"]
    assert len(m["rooms"]) == len(mp.ELL.rooms)
    for got, want in zip(sorted(r["area_m2"] for r in m["rooms"]), sorted(mp.ELL.rooms.values())):
        assert abs(got - want) <= 0.12 * want
    assert len(mp.ELL.doors) - 1 <= len(m["openings"]) <= len(mp.ELL.doors) + 1


@pytest.mark.skipif(names.helper() is None, reason="needs macOS and Apple's command line tools")
def test_room_names_are_read_from_a_picture(tmp_path):
    mp.save_picture(mp.picture(mp.ELL), tmp_path / "ell.png")
    m = convert(tmp_path / "ell.png", width_m=outer(mp.ELL)[0])
    check(m, mp.ELL)


@pytest.mark.skipif(names.helper() is None, reason="needs macOS and Apple's command line tools")
def test_size_is_read_from_measurements_written_on_the_plan(tmp_path):
    mp.save_picture(mp.picture(mp.FLAT, sizes=True, margin=220), tmp_path / "sized.png")
    m = convert(tmp_path / "sized.png")
    assert "measurements written on the plan" in m["reading"]["scale_from"]
    assert m["reading"]["size_m"] == pytest.approx(list(outer(mp.FLAT)), rel=0.03)
    assert not any("guess" in line for line in m["reading"]["check"])


def test_a_second_file_gives_the_size_the_exact_drawing_lacks(tmp_path):
    """More files, better map: the PDF's own lines give the walls, the picture (whose width is known) the size."""
    mp.pdf_outlines(mp.FLAT, tmp_path / "walls.pdf", names=False)
    mp.save_picture(mp.picture(mp.FLAT), tmp_path / "photo.png")
    alone = convert_many([tmp_path / "walls.pdf"], read_names=False)
    assert alone["reading"]["scale_from"].startswith("a guess") and any("guess" in c for c in alone["reading"]["check"])
    both = convert_many([tmp_path / "walls.pdf", {"path": tmp_path / "photo.png", "width_m": outer(mp.FLAT)[0]}], read_names=False)
    assert "outlines" in both["reading"]["route"]                       # the exact drawing still gives the walls
    assert both["reading"]["size_m"] == pytest.approx(list(outer(mp.FLAT)), rel=0.03)
    assert "photo.png" in both["reading"]["scale_from"] and not any("guess" in c for c in both["reading"]["check"])
    walls, photo = both["reading"]["sources"]
    assert walls["file"] == "walls.pdf" and "walls and doors" in walls["gave"][0]
    assert any("size of the home" in g for g in photo["gave"])
    check(both, mp.FLAT, named=False, door_slack=0.12)
    order = convert_many([{"path": tmp_path / "photo.png", "width_m": outer(mp.FLAT)[0]}, tmp_path / "walls.pdf"], read_names=False)
    assert "outlines" in order["reading"]["route"]                      # the order the files come in does not matter


@pytest.mark.skipif(names.helper() is None, reason="needs macOS and Apple's command line tools")
def test_a_second_file_gives_names_and_size(tmp_path):
    mp.pdf_outlines(mp.FLAT, tmp_path / "walls.pdf", names=False)
    mp.save_picture(mp.picture(mp.FLAT, sizes=True, margin=220), tmp_path / "sized.png")
    m = convert_many([tmp_path / "walls.pdf", tmp_path / "sized.png"])
    assert "outlines" in m["reading"]["route"]
    assert {r["name"] for r in m["rooms"]} == set(mp.FLAT.rooms)
    assert m["reading"]["size_m"] == pytest.approx(list(outer(mp.FLAT)), rel=0.04)
    assert any("room name" in g for g in m["reading"]["sources"][1]["gave"])


def test_files_that_disagree_about_the_size_are_reported(tmp_path):
    mp.pdf(mp.FLAT, tmp_path / "exact.pdf")                              # prints its scale: 10.25 m wide
    mp.save_picture(mp.picture(mp.FLAT), tmp_path / "photo.png")
    m = convert_many([tmp_path / "exact.pdf", {"path": tmp_path / "photo.png", "width_m": 12.0}], read_names=False)
    assert m["reading"]["size_m"][0] == pytest.approx(outer(mp.FLAT)[0], abs=0.05)      # the exact drawing is kept
    assert any("bigger" in c and "photo.png" in c for c in m["reading"]["check"])


def test_each_file_added_makes_the_map_no_worse(tmp_path):
    """One file, then two, then three, always the same home. Each step knows at least as much as the one before."""
    mp.save_picture(mp.rough_scan(mp.FLAT), tmp_path / "scan.jpg")
    mp.pdf_outlines(mp.FLAT, tmp_path / "walls.pdf", names=False)
    mp.pdf(mp.FLAT, tmp_path / "printed.pdf")
    files = [tmp_path / "scan.jpg", tmp_path / "walls.pdf", tmp_path / "printed.pdf"]
    steps = [convert_many(files[:n], read_names=False) for n in (1, 2, 3)]

    def unknown(m):
        return len(m["reading"]["missing"])

    def size_error(m):
        return abs(m["reading"]["size_m"][0] - outer(mp.FLAT)[0])

    assert all(len(m["rooms"]) == 5 and len(m["openings"]) == 5 for m in steps)          # the same home every time
    assert unknown(steps[0]) >= unknown(steps[1]) >= unknown(steps[2])
    assert any("Exact walls" in line for line in steps[0]["reading"]["missing"])          # traced from a scan
    assert not any("Exact walls" in line for line in steps[1]["reading"]["missing"])      # the drawn lines settled it
    assert any("real size" in line for line in steps[1]["reading"]["missing"])            # but nothing gives the size yet
    assert steps[2]["reading"]["missing"] == []                                           # the printed plan gives size and names
    assert size_error(steps[2]) <= size_error(steps[1]) + 0.01 and size_error(steps[2]) < 0.1
    assert {r["name"] for r in steps[2]["rooms"]} == set(mp.FLAT.rooms)
    assert [len(m["reading"]["sources"]) for m in steps] == [1, 2, 3]


def test_a_photo_of_a_room_never_makes_the_map_worse(tmp_path):
    """A made-up photo of a room has straight dark lines (a door frame, a window) that a plan reader would take
    for walls. Added to a plan, it changes nothing about the home, and the result says what it was."""
    mp.save_picture(mp.rough_scan(mp.FLAT), tmp_path / "scan.jpg")
    mp.save_picture(mp.room_photo(), tmp_path / "room.jpg")
    assert len(convert(tmp_path / "room.jpg", read_names=False)["rooms"]) > 0       # read as a plan, it would add rooms
    alone = convert_many([tmp_path / "scan.jpg"], read_names=False)
    both = convert_many([tmp_path / "room.jpg", tmp_path / "scan.jpg"], read_names=False)
    assert [r["outline"] for r in both["rooms"]] == [r["outline"] for r in alone["rooms"]]
    assert both["openings"] == alone["openings"] and both["reading"]["missing"] == alone["reading"]["missing"]
    assert both["reading"]["check"] == alone["reading"]["check"]                     # no "files disagree" from a photo
    assert both["reading"]["sources"][0]["read_from"] == "a photo of a room"
    assert "photo of a room" in both["reading"]["sources"][0]["gave"][0]


def test_only_photos_say_a_plan_is_needed_and_kind_overrules_the_guess(tmp_path):
    mp.save_picture(mp.room_photo(), tmp_path / "room.jpg")
    mp.save_picture(mp.picture(mp.FLAT), tmp_path / "plan.png")
    mp.save_picture(mp.colour_sheet(mp.FLAT), tmp_path / "sheet.png")
    m = convert_many([tmp_path / "room.jpg"], read_names=False)
    assert m["rooms"] == [] and "A floor plan" in m["reading"]["missing"][0]
    assert len(convert_many([tmp_path / "sheet.png"], read_names=False)["rooms"]) == 5   # a colour sales sheet is a plan
    assert convert_many([{"path": tmp_path / "plan.png", "kind": "photo"}], read_names=False)["rooms"] == []
    assert convert_many([{"path": tmp_path / "room.jpg", "kind": "plan"}], read_names=False)["rooms"]
    out = tmp_path / "map.json"
    with pytest.raises(SystemExit):
        main([str(tmp_path / "room.jpg"), "-o", str(out), "--no-names"])                  # one photo alone: no rooms
    assert json.loads(out.read_text())["reading"]["sources"][0]["read_from"] == "a photo of a room"
    mp.save_picture(mp.picture(mp.FLAT), tmp_path / "plan.png")
    main([str(tmp_path / "plan.png"), "-o", str(out), "--no-names"])                        # one plan alone still says
    assert any("real size" in line for line in json.loads(out.read_text())["reading"]["missing"])   # what is unknown


def test_what_a_person_fixed_by_hand_survives_a_new_file(tmp_path):
    mp.pdf_outlines(mp.FLAT, tmp_path / "walls.pdf", names=False)
    mp.save_picture(mp.picture(mp.FLAT), tmp_path / "photo.png")
    first = convert_many([tmp_path / "walls.pdf"], read_names=False)
    biggest = max(first["rooms"], key=lambda r: r["area_m2"])
    biggest.update(name="Sitting room", named_by_hand=True)                             # they named a room
    small = min(first["rooms"], key=lambda r: r["area_m2"])
    (x0, y0), (x1, y1) = small["outline"][0], small["outline"][2]
    small.update(name="Shower room", by_hand=True, outline=[[x0, y0], [x1, y0], [x1, (y0 + y1) / 2], [x0, (y0 + y1) / 2]])   # and redrew one
    first["openings"].append({"at": [x0, y0], "width": 0.7, "kind": "door", "by_hand": True})                               # and added a door
    width_before = first["reading"]["size_m"][0]
    again = convert_many([tmp_path / "walls.pdf", {"path": tmp_path / "photo.png", "width_m": outer(mp.FLAT)[0]}], read_names=False, earlier=first)
    grew = again["reading"]["size_m"][0] / width_before                                  # the new file changed the size
    by_name = {r["name"]: r for r in again["rooms"]}
    assert "Sitting room" in by_name and by_name["Sitting room"]["area_m2"] == max(r["area_m2"] for r in again["rooms"])
    shower = by_name["Shower room"]
    assert shower["by_hand"] and len(again["rooms"]) == 5                                # their room replaced the one read there
    assert shower["area_m2"] == pytest.approx(small["area_m2"] * grew * grew / 2, rel=0.08)   # half the room, at the new size
    assert sum(1 for o in again["openings"] if o.get("by_hand")) == 1
    assert any("Kept from your earlier fixes" in c for c in again["reading"]["check"])


def test_the_plan_is_found_in_the_corner_of_a_busy_sheet(tmp_path):
    """Nothing is given but the file. The plan is one picture on a sheet that also holds a table, a street map
    of closed plots, and parking bays drawn under the plan."""
    mp.busy_sheet(mp.COTTAGE, tmp_path / "sheet.pdf")
    m = convert(tmp_path / "sheet.pdf", read_names=False)
    assert len(m["rooms"]) == len(mp.COTTAGE.rooms) and len(m["openings"]) == len(mp.COTTAGE.doors)
    assert any("picture pasted into the sheet" in c for c in m["reading"]["check"])
    assert m["reading"]["crop"] is not None
    areas = sorted(r["area_m2"] for r in m["rooms"])
    assert areas[-1] / areas[0] == pytest.approx(20.0 / 14.0, rel=0.1)        # the right rooms, whatever the guessed size


def test_outlined_walls_are_chosen_without_being_told(tmp_path):
    """A thick black line round the home reads as one big room; the thin red outlines hold the real rooms."""
    mp.pdf_outlines(mp.FLAT, tmp_path / "unit.pdf", names=False, boundary=True)
    m = convert(tmp_path / "unit.pdf", read_names=False)
    assert m["reading"]["route"] == "the PDF's own lines, walls drawn as outlines"
    assert len(m["rooms"]) == 5 and len(m["openings"]) == 5
    assert any("outlined walls" in c for c in m["reading"]["check"])


@pytest.mark.skipif(names.helper() is None, reason="needs macOS and Apple's command line tools")
def test_a_sideways_plan_is_turned_upright(tmp_path):
    import numpy as np
    sideways = np.ascontiguousarray(np.rot90(mp.picture(mp.ELL), 3))             # a quarter turn to the right
    mp.save_picture(sideways, tmp_path / "sideways.png")
    m = convert(tmp_path / "sideways.png", width_m=outer(mp.ELL)[0])
    assert m["reading"]["turn"] == 1 and any("sideways" in c for c in m["reading"]["check"])
    check(m, mp.ELL)                                                             # same as the upright plan: names, places, doors


def test_the_command_fails_loudly_when_nothing_can_be_read(tmp_path):
    import numpy as np
    mp.save_picture(np.full((600, 800), 255, np.uint8), tmp_path / "blank.png")
    with pytest.raises(SystemExit) as stop:
        main([str(tmp_path / "blank.png"), "-o", str(tmp_path / "map.json"), "--no-names"])
    assert stop.value.code not in (0, None) and json.loads((tmp_path / "map.json").read_text())["rooms"] == []


def test_a_page_with_no_plan_says_so(tmp_path):
    import numpy as np
    mp.save_picture(np.full((600, 800), 255, np.uint8), tmp_path / "blank.png")
    m = convert(tmp_path / "blank.png", read_names=False)
    assert m["rooms"] == [] and m["openings"] == []


def test_command_line_writes_the_map_and_a_check_picture(tmp_path, capsys):
    mp.pdf(mp.FLAT, tmp_path / "flat.pdf")
    main([str(tmp_path / "flat.pdf"), "-o", str(tmp_path / "map.json"), "--preview", str(tmp_path / "check.png")])
    m = json.loads((tmp_path / "map.json").read_text())
    assert len(m["rooms"]) == 5 and (tmp_path / "check.png").stat().st_size > 5000
    assert "5 rooms, 5 doors" in capsys.readouterr().out
    assert preview.draw(m).shape[2] == 3


def test_a_chosen_page_of_a_longer_pdf_is_read(tmp_path, capsys):
    from plan_to_3d import pdf_lines
    mp.pdf(mp.FLAT, tmp_path / "flat.pdf")
    mp.with_cover(tmp_path / "flat.pdf", tmp_path / "set.pdf")
    assert pdf_lines.page_count(tmp_path / "set.pdf") == 2
    assert convert(tmp_path / "set.pdf", read_names=False)["rooms"] == []            # page 1 is the cover
    m = convert(tmp_path / "set.pdf", page=2)
    check(m, mp.FLAT)
    assert m["reading"]["page"] == 2
    both = convert_many([{"path": tmp_path / "set.pdf", "page": 2}])
    assert len(both["rooms"]) == len(mp.FLAT.rooms)
    main([str(tmp_path / "set.pdf"), "--page", "2", "-o", str(tmp_path / "map.json")])
    assert f"{len(mp.FLAT.rooms)} rooms" in capsys.readouterr().out
    with pytest.raises(ValueError, match="no page 3"):
        convert(tmp_path / "set.pdf", page=3)


def test_names_and_measurements_are_told_apart():
    assert geometry.is_name("Bedroom 2") and geometry.is_name("WC and bath")
    assert not geometry.is_name("12.0 m") and not geometry.is_name("Scale 1:50") and not geometry.is_name("1234")
    assert geometry.kind_of("Master Bed Room") == "bed" and geometry.kind_of("Open Terrace") == "outdoor"
