"""The check against what makecatalogs itself wrote, official and fork.
`tests/fixtures/makecatalogs` holds the pkginfo and the catalogs."""

import plistlib
import shutil
from pathlib import Path
from typing import Any

import pytest

from munki_web_studio import catalogs
from munki_web_studio.codec import load

FIXTURES = Path(__file__).parents[1] / "fixtures" / "makecatalogs"
COUNTS = {"all": 3, "production": 1, "testing": 3}


def sources() -> list[dict[str, Any]]:
    return [load(p.read_bytes()).data for p in sorted((FIXTURES / "repo" / "pkgsinfo").iterdir())]


@pytest.mark.parametrize("build", ["official", "fork"])
def test_real_catalogs_pass_the_check(build: str) -> None:
    assert catalogs.check_output(FIXTURES / build, sources()) == COUNTS


@pytest.mark.parametrize(
    "change,reason",
    [
        ({"_scratch": "out"}, "does not match"),
        ({"notes": "Never published."}, "does not match"),
        ({"trailing_": None}, "does not match"),
        ({"name": None}, "does not match"),
    ],
)
def test_a_changed_entry_is_refused(tmp_path: Path, change: dict[str, Any], reason: str) -> None:
    out = Path(shutil.copytree(FIXTURES / "official", tmp_path / "out"))
    items = plistlib.loads((out / "all").read_bytes())
    item = next(i for i in items if i["name"] == "Underscore")
    for key, value in change.items():
        if value is None:
            del item[key]
        else:
            item[key] = value
    (out / "all").write_bytes(plistlib.dumps(items))
    with pytest.raises(catalogs.CatalogError, match=reason):
        catalogs.check_output(out, sources())


def test_a_pkginfo_with_no_name_is_not_expected(tmp_path: Path) -> None:
    out = Path(shutil.copytree(FIXTURES / "official", tmp_path / "out"))
    items = plistlib.loads((out / "all").read_bytes())
    nameless = plistlib.loads((FIXTURES / "repo/pkgsinfo/Nameless-1.0.plist").read_bytes())
    (out / "all").write_bytes(plistlib.dumps([*items, nameless]))
    with pytest.raises(catalogs.CatalogError, match="does not match"):
        catalogs.check_output(out, sources())
