"""Config codecs: untouched bytes stay identical; edits change only the value."""

from pathlib import Path

import numpy as np
import pytest

from bmi_setup.config_files import (KeyValueConfig, NamelistConfig, TopmodelConfig,
                                    format_number, open_config)

CFE = """forcing_file=BMI
surface_partitioning_scheme=Schaake
soil_params.depth=2.0[m]
soil_params.satdk=4.698e-06[m s-1]
soil_params.b=6.0[]
refkdt=1.0992179
giuh_ordinates=0.63,0.37
# a comment line
"""

NOAH = """&timing                                             ! and input/output paths
  dt                 = 3600.0                       ! timestep [seconds]
  startdate          = "200710010000"               ! UTC time start (YYYYMMDDhhmm)
/

&parameters
  parameter_dir      = "./data/parameters//"        ! location of input parameter files
/

&structure
 isltyp           = 3               ! soil texture class
 nsoil            = 4               ! number of soil levels
/

&initial_values
 sh2o      =  0.3,  0.3,  0.3,  0.3                       ! initial soil liquid profile [m3/m3]
 zwt       =  -2.0                                        ! initial water table depth below surface [m]
/
"""

TOPMOD_RUN = """1
Taegu Pyungkwang River Catchment: Calibration Data
data/inputs.dat
data/subcat.dat
data/params.dat
topmod.out
hyd.out
"""
PARAMS = "Extracted study basin: Taegu Pyungkwang River\n" \
         "0.032  5.0  50.  3600.0  3600.0  0.05  0.0000328  0.002  0  1.0  0.02  0.1\n"


# ----------------------------------------------------------------- format_number
@pytest.mark.parametrize("value, text", [(2.0e-5, "2e-05"), (0.1, "0.1"), (3, "3"),
                                         (np.float32(0.4), repr(float(np.float32(0.4)))),
                                         (np.int64(7), "7")])
def test_format_number(value, text):
    assert format_number(value) == text
    assert float(text) == float(value)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), True, "1.0", None])
def test_format_number_rejects(bad):
    with pytest.raises((TypeError, ValueError)):
        format_number(bad)


# ----------------------------------------------------------------- KeyValueConfig
def test_keyvalue_roundtrip_is_byte_identical():
    assert KeyValueConfig(CFE).to_text() == CFE


def test_keyvalue_crlf_roundtrip_and_edit():
    text = CFE.replace("\n", "\r\n")
    cfg = KeyValueConfig(text)
    assert cfg.to_text() == text
    cfg.set("refkdt", 3.0)
    assert "refkdt=3.0\r\n" in cfg.to_text()
    cfg.set("new_key", 1, create=True)
    assert cfg.to_text().endswith("new_key=1\r\n")


def test_keyvalue_get_strips_unit_and_set_keeps_it():
    cfg = KeyValueConfig(CFE)
    assert cfg.get("soil_params.satdk") == "4.698e-06"
    assert cfg.unit("soil_params.satdk") == "m s-1"
    assert cfg.unit("soil_params.b") == ""
    assert cfg.unit("refkdt") is None
    cfg.set("soil_params.satdk", 2.0e-5)
    cfg.set("soil_params.b", 8)
    out = cfg.to_text()
    assert "soil_params.satdk=2e-05[m s-1]\n" in out
    assert "soil_params.b=8[]\n" in out
    changed = [a for a, b in zip(CFE.splitlines(), out.splitlines()) if a != b]
    assert changed == ["soil_params.satdk=4.698e-06[m s-1]", "soil_params.b=6.0[]"]


def test_keyvalue_lists_and_strings():
    cfg = KeyValueConfig(CFE)
    assert cfg.get("giuh_ordinates") == "0.63,0.37"
    cfg.set("giuh_ordinates", [0.5, 0.3, 0.2])
    cfg.set("surface_partitioning_scheme", "Xinanjiang")
    assert "giuh_ordinates=0.5,0.3,0.2\n" in cfg.to_text()
    assert "surface_partitioning_scheme=Xinanjiang\n" in cfg.to_text()


def test_keyvalue_missing_key():
    cfg = KeyValueConfig(CFE)
    with pytest.raises(KeyError):
        cfg.get("nope")
    with pytest.raises(KeyError, match="create=True"):
        cfg.set("nope", 1)
    cfg.set("nope", 1, create=True)
    assert cfg.to_text() == CFE + "nope=1\n"
    assert "nope" in cfg and cfg.keys()[-1] == "nope"


def test_keyvalue_append_to_file_without_final_newline():
    cfg = KeyValueConfig("a=1")
    cfg.set("b", 2, create=True)
    assert cfg.to_text() == "a=1\nb=2\n"


def test_keyvalue_rejects_line_breaks():
    with pytest.raises(ValueError):
        KeyValueConfig(CFE).set("refkdt", "1\nverbosity=3")


def test_keyvalue_file_roundtrip(tmp_path):
    src = tmp_path / "cfe.txt"
    src.write_bytes(CFE.encode())
    cfg = KeyValueConfig.read(src)
    cfg.set("refkdt", 2.5)
    dest = cfg.write(tmp_path / "out.txt")
    assert dest.read_text() == CFE.replace("refkdt=1.0992179", "refkdt=2.5")
    assert src.read_text() == CFE


# ----------------------------------------------------------------- NamelistConfig
def test_namelist_roundtrip_is_byte_identical():
    assert NamelistConfig(NOAH).to_text() == NOAH


def test_namelist_get():
    nml = NamelistConfig(NOAH)
    assert nml.get("isltyp") == "3"
    assert nml.get("structure.ISLTYP") == "3"
    assert nml.get("parameter_dir") == '"./data/parameters//"'
    assert nml.get("sh2o") == "0.3,  0.3,  0.3,  0.3"
    assert "timing.dt" in nml.keys() and "initial_values.zwt" in nml.keys()


def test_namelist_set_keeps_comment_column():
    nml = NamelistConfig(NOAH)
    nml.set("isltyp", 7)
    nml.set("dt", 1800.0)
    nml.set("parameter_dir", "/abs/tables/")
    out = nml.to_text().splitlines()
    before = NOAH.splitlines()
    assert ' isltyp           = 7               ! soil texture class' in out
    assert '  dt                 = 1800.0                       ! timestep [seconds]' in out
    assert '  parameter_dir      = "/abs/tables/"' in nml.to_text()
    assert sum(a != b for a, b in zip(out, before)) == 3


def test_namelist_long_value_and_lists():
    nml = NamelistConfig(NOAH)
    nml.set("sh2o", [0.25, 0.25, 0.25, 0.4])
    nml.set("parameter_dir", "/a/very/long/path/that/is/longer/than/the/old/one/")
    out = nml.to_text()
    assert " sh2o      =  0.25, 0.25, 0.25, 0.4" in out
    assert '"/a/very/long/path/that/is/longer/than/the/old/one/" ! location' in out


def test_namelist_comment_inside_quotes_is_not_a_comment():
    nml = NamelistConfig('&a\n  name = "x!y"   ! real comment\n/\n')
    assert nml.get("name") == '"x!y"'
    nml.set("name", "z")
    assert nml.to_text() == '&a\n  name = "z"     ! real comment\n/\n'


def test_namelist_ambiguous_and_missing_keys():
    nml = NamelistConfig("&a\n x = 1\n/\n&b\n x = 2\n/\n")
    with pytest.raises(KeyError, match="several groups"):
        nml.get("x")
    assert nml.get("b.x") == "2"
    with pytest.raises(KeyError):
        nml.get("y")
    with pytest.raises(KeyError):
        nml.set("c.x", 1)


def test_namelist_ignores_lines_outside_groups():
    nml = NamelistConfig("x = 1\n&a\n y = 2\n/\nz = 3\n")
    assert nml.keys() == ["a.y"]


def test_namelist_terminator_on_value_line_is_kept():
    nml = NamelistConfig("&a\n  nsoil = 4 /\n&b\n  nsoil = 9\n/\n")
    assert nml.keys() == ["a.nsoil", "b.nsoil"]
    nml.set("a.nsoil", 5)
    assert nml.to_text() == "&a\n  nsoil = 5 /\n&b\n  nsoil = 9\n/\n"
    nml.set("a.nsoil", 12345)
    assert nml.to_text().splitlines()[1] == "  nsoil = 12345 /"
    one_line = NamelistConfig("&a x = 1, y = 2 /\n")
    assert one_line.keys() == ["a.x", "a.y"] and one_line.get("y") == "2"


def test_namelist_several_assignments_on_one_line():
    nml = NamelistConfig("&a\n  x = 1, y = 'p/q', z = T  ! c\n/\n")
    assert [nml.get(k) for k in ("x", "y", "z")] == ["1", "'p/q'", "T"]
    nml.set("x", 10)
    nml.set("y", "r")
    assert nml.to_text() == "&a\n  x = 10, y = \"r\", z = T  ! c\n/\n"


def test_namelist_multiline_values():
    text = "&a\n  zsoil = 0.1, 0.3,   ! layers\n          0.6, 1.0\n  nsoil = 4\n/\n"
    nml = NamelistConfig(text)
    assert nml.keys() == ["a.zsoil", "a.nsoil"]
    assert nml.get("zsoil") == "0.1, 0.3, 0.6, 1.0"
    nml.set("zsoil", [0.2, 0.4, 0.8, 1.6])
    assert nml.to_text() == ("&a\n  zsoil = 0.2, 0.4, 0.8, 1.6 ! layers\n"
                             "  nsoil = 4\n/\n")
    # A continuation line that also ends the group keeps the "/".
    nml = NamelistConfig("&a\n  v = 1,\n      2 /\n")
    nml.set("v", [3, 4])
    assert nml.to_text() == "&a\n  v = 3, 4\n      /\n"
    assert nml.keys() == ["a.v"]


def test_namelist_array_element_line_is_not_a_continuation():
    text = "&g\n  nsoil = 4   ! layers\n  zsoil(1) = -0.1\n  isltyp = 3\n/\n"
    nml = NamelistConfig(text)
    assert nml.keys() == ["g.nsoil", "g.isltyp"]
    assert nml.get("nsoil") == "4"
    nml.set("nsoil", 3)
    assert nml.to_text() == text.replace("nsoil = 4", "nsoil = 3")


def test_namelist_array_element_on_the_same_line():
    nml = NamelistConfig("&g\n  nsoil = 4, zsoil(2) = -0.3, isltyp = 3 /\n")
    assert nml.keys() == ["g.nsoil", "g.isltyp"]
    assert nml.get("nsoil") == "4" and nml.get("isltyp") == "3"
    nml.set("isltyp", 5)
    assert nml.to_text() == "&g\n  nsoil = 4, zsoil(2) = -0.3, isltyp = 5 /\n"


def test_namelist_element_assigned_variable_cannot_be_read_or_set():
    text = "&g\n  zsoil = 0.1, 0.3\n  zsoil(2) = 0.4,\n     0.6\n  nsoil = 2\n/\n"
    nml = NamelistConfig(text)
    assert nml.keys() == ["g.nsoil"]                     # every key listed can be read
    assert [nml.get(k) for k in nml.keys()] == ["2"]     # 0.6 continues zsoil(2), not zsoil
    with pytest.raises(KeyError, match="element by element"):
        nml.get("zsoil")
    with pytest.raises(KeyError, match="element by element"):
        nml.set("zsoil", [1, 2])
    with pytest.raises(KeyError, match="array-element"):
        nml.get("zsoil(2)")
    assert "zsoil" not in nml
    nml.set("nsoil", 3)
    assert nml.to_text() == text.replace("nsoil = 2", "nsoil = 3")


# ----------------------------------------------------------------- TopmodelConfig
@pytest.fixture
def topmodel_dir(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "topmod.run").write_text(TOPMOD_RUN)
    (tmp_path / "data" / "params.dat").write_text(PARAMS)
    return tmp_path


def test_topmodel_read(topmodel_dir):
    cfg = TopmodelConfig.read(topmodel_dir / "topmod.run", topmodel_dir)
    assert cfg.stand_alone is True
    assert cfg.params_file == "data/params.dat"
    assert cfg.inputs_file == "data/inputs.dat"
    assert cfg.get("szm") == "0.032"
    assert cfg.get("Q0") == "0.0000328"
    assert cfg.get("dth") == "0.1"
    assert cfg.run_text() == TOPMOD_RUN and cfg.params_text() == PARAMS


def test_topmodel_set_keeps_columns(topmodel_dir):
    cfg = TopmodelConfig.read(topmodel_dir / "topmod.run", topmodel_dir)
    cfg.set("td", 75.0)
    cfg.set("szm", 0.048)
    cfg.set("infex", 1)
    line = cfg.params_text().splitlines()[1]
    assert line.split() == ["0.048", "5.0", "75.0", "3600.0", "3600.0", "0.05", "0.0000328",
                            "0.002", "1", "1.0", "0.02", "0.1"]
    assert cfg.params_text().splitlines()[0] == PARAMS.splitlines()[0]
    # Same-width edits leave the spacing alone.
    cfg2 = TopmodelConfig(TOPMOD_RUN, PARAMS)
    cfg2.set("t0", 6.0)
    assert cfg2.params_text() == PARAMS.replace("  5.0  ", "  6.0  ")


def test_topmodel_unknown_column_and_bad_value():
    cfg = TopmodelConfig(TOPMOD_RUN, PARAMS)
    with pytest.raises(KeyError):
        cfg.get("nope")
    with pytest.raises(ValueError):
        cfg.set("szm", "1 2")


def test_topmodel_requires_full_files(tmp_path):
    with pytest.raises(ValueError):
        TopmodelConfig("1\ntitle\n", PARAMS)
    with pytest.raises(ValueError, match="12"):
        TopmodelConfig(TOPMOD_RUN, "title\n0.032 5.0\n")
    short = tmp_path / "short.run"
    short.write_text("1\ntitle\n")
    with pytest.raises(ValueError, match="at least 7 lines"):
        TopmodelConfig.read(short)


def test_topmodel_workdir_defaults_to_run_directory(topmodel_dir, monkeypatch):
    monkeypatch.chdir("/")
    cfg = TopmodelConfig.read(topmodel_dir / "topmod.run")
    assert cfg.get("szm") == "0.032" and cfg.workdir == topmodel_dir.resolve()
    assert open_config("TopmodelConfig", topmodel_dir / "topmod.run").get("szm") == "0.032"


def test_topmodel_write_in_place(topmodel_dir):
    cfg = TopmodelConfig.read(topmodel_dir / "topmod.run", topmodel_dir)
    cfg.set("szm", 0.04)
    cfg.write()
    assert (topmodel_dir / "data" / "params.dat").read_text().split()[6] == "0.04"
    assert (topmodel_dir / "topmod.run").read_text() == TOPMOD_RUN


def test_topmodel_write_elsewhere_repoints_run(topmodel_dir, tmp_path):
    cfg = TopmodelConfig.read(topmodel_dir / "topmod.run", topmodel_dir)
    cfg.set("t0", 7.5)
    cfg.stand_alone = False
    out = topmodel_dir / "case1"
    out.mkdir()
    cfg.write(out / "run.run", params_path=out / "params.dat")
    run = (out / "run.run").read_text().splitlines()
    assert run[0] == "0" and run[4] == "case1/params.dat"
    assert (topmodel_dir / "case1" / "params.dat").read_text().splitlines()[1].split()[1] == "7.5"
    # A params file outside the working directory is referenced absolutely.
    other = tmp_path.parent / (tmp_path.name + "_other")
    other.mkdir()
    cfg.write(out / "run2.run", params_path=other / "p.dat")
    assert Path((out / "run2.run").read_text().splitlines()[4]).is_absolute()
    with pytest.raises(ValueError):
        cfg.set_path("params_file", "has space/p.dat")


def test_open_config_dispatch(topmodel_dir, tmp_path):
    (tmp_path / "c.txt").write_text(CFE)
    assert isinstance(open_config("KeyValueConfig", tmp_path / "c.txt"), KeyValueConfig)
    tm = open_config("TopmodelConfig", topmodel_dir / "topmod.run", topmodel_dir)
    assert tm.get("szm") == "0.032"


# ----------------------------------------------------------------- LabeledLinesConfig
from bmi_setup.config_files import LabeledLinesConfig, PointerConfig  # noqa: E402

UEB_PARAM = Path(__file__).parent / "data" / "ueb_param.dat"
UEB_KEYS = ["irad", "ireadalb", "tr", "ts", "ems", "cg", "z", "zo", "rho", "rhog", "lc", "ks",
            "de", "avo", "anir0", "lans", "lang", "wlf", "rd1", "dnews", "emc", "alpha", "alphal",
            "g", "uc", "as", "Bs", "lambda", "rimax", "wcoeff", "a", "c", "Zw"]


def test_labeled_lines_round_trip_identical(tmp_path):
    raw = UEB_PARAM.read_bytes()
    assert b"\r\n" in raw and not raw.endswith(b"\n")           # CRLF, no final newline
    cfg = LabeledLinesConfig.read(UEB_PARAM, header_lines=1)
    assert cfg.keys() == UEB_KEYS
    assert cfg.get("irad") == "1" and cfg.get("as") == "0.25" and cfg.get("Zw") == "2"
    assert "lambda" in cfg and "Model" not in cfg
    assert cfg.write_copy(tmp_path / "param.dat", tmp_path) == tmp_path / "param.dat"
    assert (tmp_path / "param.dat").read_bytes() == raw


def test_labeled_lines_set_keyword_key():
    cfg = LabeledLinesConfig.read(UEB_PARAM, header_lines=1)
    before = cfg.to_text().splitlines(keepends=True)
    cfg.set("lambda", 0.1)
    after = cfg.to_text().splitlines(keepends=True)
    changed = [i for i, (a, b) in enumerate(zip(before, after)) if a != b]
    assert len(before) == len(after) and len(changed) == 1
    assert cfg.get("lambda") == "0.1"
    assert after[changed[0]] == before[changed[0]].replace("0.857143", "0.1")


def test_labeled_lines_set_changes_one_line():
    text = "title\nalpha: first\n  1.5   trailing words\r\nbeta\n2\n"
    cfg = LabeledLinesConfig(text, header_lines=1)
    assert cfg.keys() == ["alpha", "beta"]                         # no ":" -> first token
    cfg.set("alpha", 300)
    assert cfg.to_text() == "title\nalpha: first\n  300   trailing words\r\nbeta\n2\n"
    with pytest.raises(KeyError):
        cfg.set("gamma", 1)
    with pytest.raises(ValueError):
        cfg.set("beta", "1 2")


def test_labeled_lines_odd_pairs_rejected():
    with pytest.raises(ValueError, match="pairs"):
        LabeledLinesConfig("title\na: x\n1\nb: y\n", header_lines=1)
    with pytest.raises(ValueError, match="twice"):
        LabeledLinesConfig("title\na: x\n1\na: y\n2\n", header_lines=1)
    with pytest.raises(ValueError, match="no value"):
        LabeledLinesConfig("title\na: x\n   \nb: y\n2\n", header_lines=1)


# ----------------------------------------------------------------- PointerConfig
CONTROL = "UEB driver\r\n./ueb/param.dat\r\n./ueb/site.dat\r\n2009 10 01 0.0\r\n"


@pytest.fixture
def ueb_dir(tmp_path):
    run = tmp_path / "run"
    (run / "ueb").mkdir(parents=True)
    (run / "ueb" / "control.dat").write_bytes(CONTROL.encode())
    (run / "ueb" / "param.dat").write_bytes(UEB_PARAM.read_bytes())
    return run


def test_pointer_follows_line_2(ueb_dir):
    cfg = PointerConfig.read(ueb_dir / "ueb" / "control.dat", LabeledLinesConfig, ueb_dir,
                             line=2, header_lines=1)
    assert cfg.inner_path == ueb_dir / "ueb" / "param.dat"
    assert cfg.keys() == UEB_KEYS and cfg.get("rho") == "337"
    cfg.set("rho", 300)
    assert cfg.get("rho") == "300"
    with pytest.raises(ValueError, match="line 9"):
        PointerConfig.read(ueb_dir / "ueb" / "control.dat", LabeledLinesConfig, ueb_dir, line=9)
    with pytest.raises(ValueError, match="line or key"):
        PointerConfig.read(ueb_dir / "ueb" / "control.dat", LabeledLinesConfig, ueb_dir)


def test_pointer_by_key(tmp_path):
    (tmp_path / "params.txt").write_text("depth=1.0\n")
    (tmp_path / "main.cfg").write_text("verbose=1\nparams_file=params.txt\n")
    cfg = PointerConfig.read(tmp_path / "main.cfg", KeyValueConfig, tmp_path, key="params_file")
    assert cfg.get("depth") == "1.0"
    cfg.set("depth", 2.5)
    out = tmp_path / "out"
    out.mkdir()
    cfg.write_copy(out / "main.cfg", tmp_path)
    assert (out / "main.cfg").read_text() == f"verbose=1\nparams_file={out / 'params.txt'}\n"
    assert (out / "params.txt").read_text() == "depth=2.5\n"


def test_pointer_write_copy_points_at_new_file(ueb_dir, tmp_path):
    cfg = PointerConfig.read(ueb_dir / "ueb" / "control.dat", LabeledLinesConfig, ueb_dir,
                             line=2, header_lines=1)
    cfg.set("lambda", 0.1)
    dest = tmp_path / "copies" / "cat-1" / "control.dat"
    dest.parent.mkdir(parents=True)
    assert cfg.write_copy(dest, ueb_dir) == dest
    lines = dest.read_bytes().decode().split("\r\n")
    assert lines[1] == str(dest.parent / "param.dat")              # absolute, same line ending
    assert dest.read_bytes().decode() == CONTROL.replace("./ueb/param.dat", lines[1])
    edited = LabeledLinesConfig.read(dest.parent / "param.dat", header_lines=1)
    assert edited.get("lambda") == "0.1" and edited.get("rho") == "337"
    # the input files are untouched
    assert (ueb_dir / "ueb" / "control.dat").read_bytes() == CONTROL.encode()
    assert (ueb_dir / "ueb" / "param.dat").read_bytes() == UEB_PARAM.read_bytes()


def test_pointer_rejects_whitespace_and_long_path(ueb_dir, tmp_path):
    cfg = PointerConfig.read(ueb_dir / "ueb" / "control.dat", LabeledLinesConfig, ueb_dir,
                             line=2, header_lines=1)
    spaced = tmp_path / "My Runs"
    spaced.mkdir()
    with pytest.raises(ValueError, match="whitespace"):
        cfg.write_copy(spaced / "control.dat", ueb_dir)
    deep = tmp_path / ("d" * 120) / ("e" * 120)
    deep.mkdir(parents=True)
    with pytest.raises(ValueError, match="255"):
        cfg.write_copy(deep / "control.dat", ueb_dir)
    assert not (spaced / "control.dat").exists() and not (deep / "control.dat").exists()


# ----------------------------------------------------------------- write_copy, open_config
def test_write_copy_all_codecs(tmp_path, topmodel_dir):
    (tmp_path / "cfe.txt").write_text(CFE)
    kv = KeyValueConfig.read(tmp_path / "cfe.txt")
    kv.set("refkdt", 2.0)
    (tmp_path / "out").mkdir()
    assert kv.write_copy(tmp_path / "out" / "cfe.txt", tmp_path) == tmp_path / "out" / "cfe.txt"
    assert KeyValueConfig.read(tmp_path / "out" / "cfe.txt").get("refkdt") == "2.0"

    (tmp_path / "noah.input").write_text(NOAH)
    nml = NamelistConfig.read(tmp_path / "noah.input")
    assert nml.write_copy(tmp_path / "out" / "noah.input", tmp_path) == \
        tmp_path / "out" / "noah.input"
    assert (tmp_path / "out" / "noah.input").read_text() == NOAH

    top = TopmodelConfig.read(topmodel_dir / "topmod.run", topmodel_dir)
    top.set("szm", 0.05)
    dest = topmodel_dir / "case" / "topmod.run"
    dest.parent.mkdir()
    assert top.write_copy(dest, topmodel_dir) == dest
    assert (dest.parent / "params.dat").read_text().split()[6] == "0.05"
    assert TopmodelConfig.read(dest, topmodel_dir).params_file == "case/params.dat"


def test_open_config_accepts_class_and_format_names(tmp_path, topmodel_dir):
    (tmp_path / "cfe.txt").write_text(CFE)
    for codec in ("KeyValueConfig", "key_value", KeyValueConfig):
        assert open_config(codec, tmp_path / "cfe.txt").get("refkdt") == "1.0992179"
    (tmp_path / "noah.input").write_text(NOAH)
    assert isinstance(open_config("namelist", tmp_path / "noah.input"), NamelistConfig)
    cfg = open_config("labeled_lines", UEB_PARAM, header_lines=1)
    assert isinstance(cfg, LabeledLinesConfig) and cfg.get("irad") == "1"
    assert open_config(LabeledLinesConfig, UEB_PARAM, header_lines=1).get("Zw") == "2"
    assert open_config(TopmodelConfig, topmodel_dir / "topmod.run", topmodel_dir).get("szm") \
        == "0.032"
    with pytest.raises(KeyError, match="nope"):
        open_config("nope", tmp_path / "cfe.txt")
