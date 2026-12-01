import json

import pytest

from app.architecture.catalog import BaselineCatalog


class Package:
    def __init__(self, region, **fields):
        self.region = region
        self.fields = fields

    def model_dump_json(self, include=None):
        return json.dumps({k: v for k, v in self.fields.items() if k in include})


@pytest.fixture
def catalog(tmp_path):
    rates = tmp_path / "examples" / "baseline-agent"
    rates.mkdir(parents=True)
    (rates / "rates.us-east-1.json").write_text("{}")
    return BaselineCatalog(tmp_path)


def test_supported_regions_come_from_catalog_rates(catalog):
    assert catalog.supported_regions() == ["us-east-1"]


def test_rejects_region_outside_baseline(catalog):
    with pytest.raises(ValueError, match="us-east-2"):
        catalog.validate_regions(Package("us-east-2"))


@pytest.mark.parametrize("title", ["KMS Virginia y Ohio", "tabla en us-east-2"])
def test_rejects_other_regions_named_in_topology(catalog, title):
    with pytest.raises(ValueError, match="us-east-2"):
        catalog.validate_regions(Package("us-east-1", topology={"title": title}))


def test_open_questions_may_cite_other_regions(catalog):
    catalog.validate_regions(
        Package(
            "us-east-1",
            topology={"title": "KMS Virginia"},
            open_questions=["El cliente pidió réplica en Ohio"],
        )
    )
