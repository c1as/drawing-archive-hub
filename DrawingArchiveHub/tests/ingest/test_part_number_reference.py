"""图号参考库（CSV 格式白名单）单测。"""
from mod_ingest import PartNumberReference, get_reference, normalize_part_number


def test_loads_real_csv():
    ref = get_reference()
    assert ref.loaded
    st = ref.stats()
    assert st["raw_rows"] > 5000
    assert st["exact_values"] > 5000
    assert st["skeleton_families"] > 0
    assert st["prefix_families"] > 0


def test_exact_hits_across_families():
    ref = get_reference()
    for value in (
        "TD14348R01", "3TD01412R01", "KNTD04067G02", "490383M01",
        "251-79151-0-2", "JHMX122-01-30-02", "S60Q-P0311-V002",
        "BF328506", "CNQ-731783D", "T403718R12", "1216380",
    ):
        r = ref.match(value)
        assert r.hit, value
        assert r.mode in ("exact", "skeleton", "prefix"), value


def test_skeleton_hit_for_new_same_format():
    ref = get_reference()
    r = ref.match("TD99999R99")  # 不在精确集，但同 TDxxxxxRxx 骨架
    assert r.hit and r.mode == "skeleton"


def test_rejects_non_reference():
    ref = get_reference()
    for value in ("HT-2380-0451", "ABCD", "123", "图纸", ""):
        assert not ref.match(value).hit, value


def test_normalize_ocr_noise():
    assert normalize_part_number("td14348r01") == "TD14348R01"
    assert normalize_part_number("TD90320R167_CRC") == "TD90320R167"
    assert normalize_part_number("TD03729R18 (") == "TD03729R18"
    assert normalize_part_number("不锈钢合页柱（外购）") == ""
    assert get_reference().match("TD90320R167_CRC").hit


def test_missing_csv_is_empty_not_fake(tmp_path):
    ref = PartNumberReference(str(tmp_path / "none.csv"))
    assert not ref.loaded
    assert not ref.match("TD14348R01").hit
    assert ref.match("TD14348R01").mode == "no_reference"
