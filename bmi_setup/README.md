# bmi_setup

Set up and parameterize BMI models through their `pymt_*` Python wrappers.

`bmi_setup` is framework-neutral: it opens a model safely, says which
parameters it has, and edits the model's own config file. Running the model
inside a framework (for example, writing ngen's realization file and running
`ngen`) is the framework side's job. For ngen, that is `tools/ngen-bmi` in the
ngen repository.

```python
from bmi_setup import open_model, load_catalog, KeyValueConfig

with open_model("cfe", "cat-11223_bmi_config_cfe_pass.txt") as m:
    m.get("satdk")               # array([4.698e-06]); dtype and length from the library
    m.set("satdk", 2.0e-5)       # checked, converted safely, errors name model and variable
    m.parameters()               # catalog entries plus live values
    m.update()

with open_model("noah", "cat-11223.input", workdir="/path/to/ngen") as m:
    m.set("SMCMAX", 0.40)        # one value broadcast to every soil layer

cat = load_catalog("cfe")
cat["satdk"].config_key          # 'soil_params.satdk'
cat["satdk"].safe_to_set         # True: proven identical to a config edit

cfg = KeyValueConfig.read("cat-11223_bmi_config_cfe_pass.txt")
cfg.set("soil_params.satdk", 2.0e-5)    # keeps the "[m s-1]" unit and every other byte
cfg.write("edited.txt")
```

Needs Python 3.9+, `numpy<2`, and the wrapper for each model you open (built
from this repository; see each model's `QUICKSTART.md`). Install with
`pip install -e bmi_setup` from the repository root.

## Models

| Key | Wrapper | Config codec | Catalog |
|---|---|---|---|
| `cfe` | `pymt_cfe.CFE` | `KeyValueConfig` | yes |
| `noah` | `pymt_noah_owp.NOAH_OWP` | `NamelistConfig` | yes |
| `pet` | `pymt_pet.PET` | `KeyValueConfig` | yes (config only) |
| `topmodel` | `pymt_topmodel.TOPMODEL` | `TopmodelConfig` | yes |
| `smp` | `pymt_smp.SMP` | `KeyValueConfig` | yes |
| `sft` | `pymt_sft.SFT` | `KeyValueConfig` | yes |
| `lasam` | `pymt_lasam.LASAM` | `KeyValueConfig` | yes |
| `sac_sma`, `snow17`, `ueb` | `pymt_<key>` | — | no |

Keys match the model keys in ngen's `tools/bmi-wrappers/wrappers.json`. Models
without a catalog can still be opened with `open_model`; they have no parameter
metadata. `Model` also accepts a wrapper class instead of a key.

## What `Model` / `open_model` guarantee

- **`finalize` always runs.** It runs when the `with` block exits (including on
  error), and also when a `Model` is garbage-collected while still initialized.
  The Fortran wrappers hold model handles in a fixed table of 2048 slots that
  only `finalize` frees. Without the safety net, the 2049th dropped instance
  makes every later instance fail. C wrappers otherwise free the model
  struct without finalizing. `Model` creates the wrapper only when it is first
  needed, so a `Model` that is never initialized (or whose config file is
  missing) takes no slot. A native `initialize` that fails keeps its slot,
  because finalizing an uninitialized Fortran model is unsafe.
- **Working directory.** `initialize` runs with the current directory set to
  `workdir`, and the previous directory is then restored. With `workdir` given,
  a relative config path is relative to it. Without it, a relative config path
  is relative to the current directory, `workdir` is the config's directory,
  and the model gets the absolute config path. Models resolve relative paths
  in their config at `initialize`. `chdir` is process-wide, so don't initialize
  models from several threads at once; use processes for parallel runs.
- **Native chatter** printed during `initialize`/`finalize` goes to stderr.
- **`set`**:
  - A scalar is broadcast to the variable's length.
  - A sequence must match that length exactly, or `ValueError` is raised before
    any native call.
  - Values are converted only when it is safe (int→float, float64→float32); for
    example, float→int raises `TypeError`.
- **Catalog check.** When the model has a catalog, `initialize` checks every
  BMI parameter's name, dtype and length against the library and raises
  `CatalogMismatch` (after finalizing) if any differ. Pass
  `check_catalog=False` to skip it.

CFE's native `get_value` copies only element 0 of multi-element variables
(`common/README.md`). `Model.get` therefore copies multi-element variables
from `get_value_ptr` when the wrapper supports it, and falls back to
`get_value` otherwise (Noah-OWP's pointer always fails, but its `get_value` is
complete).

## Parameter catalogs (`bmi_setup/catalogs/*.json`)

### Why catalogs exist

`Model.set` changes parameters through the wrapper's BMI `set_value`. The
catalogs don't replace that. They record three things BMI can't tell you:

1. **Which variables are parameters.** BMI has `get_input_var_names` and
   `get_output_var_names` (forcings and outputs) but no way to list
   parameters. CFE, Noah-OWP and TOPMODEL accept names like `b`, `satdk` or
   `szm` in `get_value`/`set_value` without listing them, so the only way to
   find them is the model's BMI source. `tools/probe_parameters.py` pulls
   candidate names from that source and keeps only those the library accepts.
   The catalog stores the result, so users don't need the source.
2. **Whether setting it after `initialize` matches editing the config.** By
   the time `set_value` runs, the model may already have computed other values
   from the original setting, and those keep the old number. A successful
   `set_value` therefore doesn't guarantee the same results. Example: CFE's
   `Set_value` for `max_gw_storage` doesn't rescale the groundwater storage it
   already set up, so outputs differ. The `set_value` field (below) records
   what `tools/check_equivalence.py` measured.
3. **Where config-only parameters live.** Some parameters have no BMI variable
   (all of PET's; some CFE config keys; Noah values in `SOILPARM.TBL`), so they
   can only be changed in the config. BMI names also often differ from config
   keys: CFE's BMI `b` is `soil_params.b` in its config. `config_key` and
   `source` tell the config codecs where to write the value.

`dtype` and `length` come from the library (`get_var_type`,
`get_var_nbytes`). They're stored so `bmi_setup` can detect a library that has
changed since its catalog was made.

There's one catalog per model because each model exposes different names and
behaves differently after `initialize`. ngen's `model_params` has the same
limitation: it calls `set_value` after `initialize` and assumes the result
matches a config edit, which isn't true for CFE's `max_gw_storage`.

BMI's `initialize` takes only a config file, and BMI has no call that makes a
model recompute what it derives from a parameter, so a config edit is the one
way to change a parameter that is right for every model. Tools built on the
catalogs should therefore edit the config whenever there is a `config_key`,
and use `set_value` after `initialize` only for parameters that have none.
ngen's `ngen_bmi` does this. For it, items 1 and 3 above decide every
parameter with a config key, `Model.get` reads back the edited value as a
check, and item 2 (the `set_value` status) matters only for BMI-only
parameters such as Noah-OWP's.

### Catalog fields

Each entry is keyed by its BMI name, or by its config key for config-only
parameters.

| Field | Meaning |
|---|---|
| `dtype`, `length` | as the library reports them. `length` may name a config key when it depends on the config: usually a key whose value is the count (Noah: `"nsoil"`), or the parameter's own `config_key`, meaning as many values as that key already holds (SMP's per-layer `smcmax`). `null` means a config-only list of any length |
| `units` | from the library or the config file, where known; filled in by review when the library reports none (`"1"` if dimensionless) |
| `config_key` | the key in the model's own config (for its codec) that sets the same value, or `null` |
| `config_default` | optional: the value the model uses when `config_key` is absent. Give it only when the model reads the key with a default, so that a tool may append the key to a config that leaves it out |
| `source` | where the value is read from when it is not the config (Noah: `SOILPARM.TBL:MAXSMC`) |
| `set_value` | see below |
| `note` | free text for reviewers |

`set_value` says how setting the parameter through BMI after `initialize`
compares with putting the same value in the config. This is what ngen's
`model_params` does. A tool that edits the config whenever there is a
`config_key` (as `ngen_bmi` does) needs the status only for parameters
without one.

| Value | Meaning |
|---|---|
| `equivalent` | every output at every step bit-identical over a 720-step test run |
| `unexercised` | changing it in the config changed nothing in the test run (and neither did setting it through BMI), so equivalence is unproven |
| `untested` | BMI-settable but not compared yet |
| `differs` | outputs differ: change it in the config instead |
| `none` | no BMI variable; change it in the config |

Current results:

- **CFE**
  - **Equivalent (13):** `b`, `satdk`, `satpsi`, `maxsmc`, `wltsmc`, `alpha_fc`,
    `Cgw`, `expon`, `refkdt`, `Kinf_nash_surface`, `retention_depth_nash_surface`,
    `a_Xinanjiang_inflection_point_parameter`, `x_Xinanjiang_shape_parameter`.
  - **Unexercised:** `Klf`, `Kn`, `slope`, `b_Xinanjiang_shape_parameter`.
  - **Differs:** `max_gw_storage`. CFE's `Set_value` does not rescale the
    current groundwater storage.
- **Noah-OWP**
  - **Equivalent** to a `SOILPARM.TBL` edit: `BEXP`, `SMCMAX`.
  - **Unexercised:** `DKSAT`, `REFKDT`.
  - **Untested:** the other 14, whose table sources are not mapped yet.
- **PET**
  - No BMI parameters. Physical and site parameters are changed in the config.
- **TOPMODEL**
  - **Equivalent:** `t0`, `szm`, `td`, `srmax`, `sr0`, `chv`, `rv`.
  - **Unexercised:** `xk0`, because TOPMODEL truncates the rate passed to
    `expinf`.
  - **Requires a TOPMODEL library with the `Get_var_nbytes` parameter fix.**
    Without it, stand-alone configs report one value per time step for each
    parameter, so the catalog check fails, as intended.
- **SMP** and **SFT**
  - **Untested:** `smcmax`, `b`, `satpsi`. They have config keys, so config
    editors such as `ngen_bmi` change them in the config, and no equivalence
    run is needed.
  - SFT's `soil_params.quartz` and `bottom_boundary_temp` are config-only.
    `bottom_boundary_temp` has a `config_default` (275.15 K), so it is appended
    to a config that leaves it out.
- **LASAM**
  - **Untested:** 11 model-wide scalars (`field_capacity`, `ponded_depth_max`,
    the two nonlinear reservoirs, `spf_factor`, the two interflow parameters).
    All have config keys, so they are edited in the config. LASAM ignores
    SetValue unless the config has `calib_params=true`, and then does not
    recompute derived values, so the config route is the only safe one.
  - NGIAB's CASAM template leaves out every one but `field_capacity_psi` and
    `ponded_depth_max`; the others have a `config_default` and are appended.
    The reservoir parameters and the interflow pair must be set as groups
    (see the catalog `note`), or LASAM fails to initialize.
  - `wilting_point_psi` and `initial_psi` are config-only. The per-layer soil
    parameters are left out.

### Updating a catalog

```sh
# 1. draft from the live library (reviewed fields kept with --merge)
python bmi_setup/tools/probe_parameters.py cfe --config <cfg> --source <bmi_cfe.c> --merge --out draft.json
# 2. review, then copy the reviewed entries into bmi_setup/catalogs/cfe.json
# 3. classify every parameter with a config route (config edit vs set after initialize)
python bmi_setup/tools/check_equivalence.py cfe [--update]
```

The comparison cases are in `tests/integration/cases.py`. Each case uses ×1.5
of the current value unless listed in `OVERRIDES`, plus the config switches that
make a parameter matter at all (`BASE_EDITS`, e.g. the Xinanjiang scheme).

Update a catalog when the model's library changes (for example, a submodule
bump), when a `config_key` turns out to be wrong, or when a parameter is
missing. Users never edit catalogs: they set parameters through `Model`.

### Reviewing a draft

Keep the model's BMI source (for CFE, `bmi_cfe.c`: `Get_value_ptr`, `Set_value`
and the config parser) open while you review. The draft is not a drop-in file:
it has no header fields (`codec`, `library`), and its `_draft` and
`_config_only_candidates` keys don't belong in the catalog.

1. **Read the probe's stderr.**
   - `! <name>: dtype|length|units changed A -> B`: the library changed. Take
     the new value unless the old one was a reviewed config-dependent `length`
     (kept automatically).
   - `! <name>: in the catalog but no longer found in the library`: the
     variable was removed or renamed. Find the new name in the source, or delete
     the entry.
   - `+ <name>: new in the library`: a new parameter; review it like any entry
     below.
2. **Check every `config_key`.**
   - `null` with `several config keys match by value` in `note`: pick the key
     the parser actually assigns to the variable `Get_value_ptr` returns for
     this name.
   - `null` with no note: the value matched no config key. Find the key in the
     parser, or leave `null` if the parameter is reachable only through BMI.
   - A key from a value match can be a coincidence (two parameters with the
     same value). Confirm it in the parser.
   - If the parser accepts several spellings, use the one in current example
     configs, not a deprecated alias. The catalog stores only one, and an edit
     to a config that uses another spelling fails with `KeyError`.
   - Check the parser does no unit conversion between the config and the
     variable. If it does, a config edit and `set_value` are not the same
     value.
3. **Move config-only parameters in.** `_config_only_candidates` lists numeric
   config keys no BMI variable matched. Add the real parameters to `parameters`
   under their config key, with `"set_value": "none"`, `config_key`, `units`
   and, for lists, `length` (`null` if any length). Skip switches, paths and
   time settings.
4. **Fill units.** For each `units: null`, record the unit from the model's
   docs or source, or `"1"` if dimensionless, so `null` means only "not
   reviewed". `--merge` keeps units the library doesn't report. If the docs and
   the code disagree, record what the code uses and say so in `note`.
5. **Write notes for what the comparison can't see.** For example, if
   `Set_value` resets state as a side effect (CFE re-runs
   `init_soil_reservoir` for the soil parameters), or has a special case (CFE
   rescales groundwater storage only for `storage_max_m`).
6. **Leave `set_value` alone.** New BMI entries arrive as `untested`. Copy the
   reviewed entries into the catalog, then run `check_equivalence.py <model>
   --update`. Rerun it for any entry whose `config_key` changed. If a status
   comes out `unexercised` because the test config never uses the parameter,
   add a `BASE_EDITS` or `OVERRIDES` entry in `tests/integration/cases.py` and
   rerun.
7. **Check and commit.** Run the unit tests (they load every catalog) and, where
   the wrappers are installed, the integration tests. Review `git diff` on the
   catalog before committing, and update "Current results" above if any status
   changed.

## Config codecs

The codecs share one interface: `read`, `keys`, `get`, `set`, `to_text`,
`write` and `write_copy(dest, root)`, which writes an edited copy for a run.

| Codec | Format name | Format |
|---|---|---|
| `KeyValueConfig` | `key_value` | `key=value` lines (CFE, PET, SMP, SFT, LASAM) |
| `NamelistConfig` | `namelist` | Fortran namelist (Noah-OWP) |
| `TopmodelConfig` | | the `.run` file plus `params.dat`; `write_copy` writes `params.dat` next to the copy |
| `LabeledLinesConfig` | `labeled_lines` | `header_lines` lines to skip, then label line / value line pairs (UEB `param.dat`) |

- They change only the value of the keys you set. Comments, ordering, spacing,
  CFE and SFT unit suffixes, untouched lines and `\r\n` line endings are written back
  byte-for-byte.
- Numbers are written with `repr`, which reads back as exactly the same double
  in C and Fortran.
- `LabeledLinesConfig`: the key is the label text before the first `:` (or the
  label's first token); the value is the first token of the next line, and `set`
  replaces only that token.
- `PointerConfig` handles an init config that only names the parameter file
  (UEB: line 2 of `control.dat` names `param.dat`):
  `PointerConfig.read(path, LabeledLinesConfig, workdir, line=2, header_lines=1)`
  (or `key="params_file"` for a `key=value` entry). `keys`/`get`/`set` act on the
  parameter file; `write_copy(dest, root)` writes it next to `dest` and points the
  copied main file at it by absolute path. Paths with whitespace, and pointer lines
  of 255 characters or more, are refused, because such models read them with `%s`.
- `open_config(codec, path, workdir=None, **kw)` takes a codec class, a class name
  or a format name.
- Noah's parameter tables (`*.TBL`) are not covered.

## Tests

```sh
# unit tests: no models needed
python -m pytest bmi_setup/tests --ignore=bmi_setup/tests/integration

# integration tests against the real wrappers (same env vars as common/tests/test_native_models.py)
export PYMT_CFE_CONFIG=.../cat-11223_bmi_config_cfe_pass.txt
export PYMT_PET_CONFIG=.../cat-11223_pet_config.txt
export PYMT_NOAH_OWP_CONFIG=data/gauge_01073000/NOAH/cat-11223.input PYMT_NOAH_OWP_WORKDIR=/path/to/ngen
export PYMT_TOPMODEL_CONFIG=data/topmod.run PYMT_TOPMODEL_WORKDIR=/path/to/topmodel
export PYMT_SMP_CONFIG=/path/to/ngen/extern/SoilMoistureProfiles/SoilMoistureProfiles/configs/config_conceptual.txt
export PYMT_SFT_CONFIG=/path/to/ngen/extern/SoilFreezeThaw/SoilFreezeThaw/configs/laramie_config.txt
# soil_params_file must exist: point an NGIAB CASAM config at LGAR-C/data/vG_default_params.dat
export PYMT_LASAM_CONFIG=/path/to/cat-XXXX.input
export PYMT_LASAM_WORKDIR=/path/to/ngen/extern/lgar-c/LGAR-C
export BMI_SETUP_FORCING_CSV=/path/to/ngen/data/forcing/cat-27_2015-12-01\ 00_00_00_2015-12-30\ 23_00_00.csv
python -m pytest bmi_setup/tests/integration -m wrappers -v
```

The integration suite does three things:
- checks every catalog against its library;
- reruns the config-vs-BMI comparison for every parameter whose status is
  `equivalent`, `unexercised` or `differs`, and fails if a status changes;
- checks the Noah lifecycle: repeatable runs, independent interleaved
  instances, and 2,100 instances dropped without `finalize`.

Models whose config variable is unset are skipped.
